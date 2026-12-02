"""Interface Streamlit du chatbot. Lancement : uv run streamlit run app.py"""

import html
import json
from collections import Counter

import streamlit as st

from src import registry
from src.agent import get_agent
from src.config import DB_PATH, HTTP_CACHE_MODE, LLM_MODEL
from src.mcp_bridge import MCP_STATUS
from team_bot import answer

st.set_page_config(page_title="Chatbot conformité", page_icon="🛡️", layout="wide")

st.markdown(
    """
    <style>
      /* Palette Groupe VYV : violets du logo (#82368C → #482683), gris #808080 */
      .block-container { max-width: 980px; padding-top: 4.5rem; }
      .hero { display: flex; align-items: center; gap: 1rem; margin-bottom: 1.5rem;
              padding: 1.1rem 1.3rem; border-radius: 1rem; color: #fff;
              background: linear-gradient(120deg, #82368C 0%, #622C87 55%, #482683 100%);
              box-shadow: 0 6px 20px rgba(79, 39, 132, .18); }
      .hero-icon { font-size: 1.6rem; width: 3rem; height: 3rem; display: grid; place-items: center;
                   border-radius: .8rem; background: rgba(255, 255, 255, .16); flex-shrink: 0; }
      .hero h1 { font-size: 1.5rem; margin: 0; padding: 0; line-height: 1.2; color: #fff; }
      .hero p { margin: .2rem 0 0; color: rgba(255, 255, 255, .85); font-size: .92rem; }
      .short-answer { display: inline-flex; align-items: center; gap: .55rem; margin: .4rem 0 .5rem;
                      padding: .38rem .85rem; border-radius: 999px; font-size: .9rem;
                      background: #f1e9f6; border: 1px solid #d8c3e6; color: #4F2784; }
      .short-answer.unknown { background: #f3f3f3; border-color: #dadada; color: #6b6b6b; }
      .short-answer .label { font-size: .72rem; text-transform: uppercase; letter-spacing: .06em;
                             font-weight: 600; opacity: .8; }
      .short-answer code { background: transparent; color: inherit; font-weight: 600; padding: 0; }
      .side-title { font-size: .72rem; text-transform: uppercase; letter-spacing: .07em;
                    color: #808080; font-weight: 600; margin: 1.1rem 0 .35rem; }
      .side-row { display: flex; justify-content: space-between; gap: .5rem; font-size: .86rem;
                  padding: .22rem 0; border-bottom: 1px dashed #e2d8ea; }
      .side-row span:last-child { color: #4F2784; font-weight: 600; text-align: right;
                                  overflow-wrap: anywhere; }
      .tool-name { font-family: ui-monospace, Consolas, monospace; font-weight: 600; font-size: .88rem;
                   color: #622C87; }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_resource(show_spinner="Chargement des données et des outils…")
def boot():
    return get_agent()


boot()


def side_row(label: str, value) -> None:
    st.markdown(
        f'<div class="side-row"><span>{html.escape(str(label))}</span>'
        f"<span>{html.escape(str(value))}</span></div>",
        unsafe_allow_html=True,
    )


with st.sidebar:
    st.markdown("### ⚙️ Configuration")
    side_row("Modèle", LLM_MODEL)
    side_row("Base", DB_PATH.name)
    side_row("Cache HTTP", HTTP_CACHE_MODE)

    st.markdown(f'<div class="side-title">Outils · {len(registry.TOOLS)}</div>', unsafe_allow_html=True)
    for source, n in sorted(Counter(t.source for t in registry.TOOLS.values()).items()):
        side_row(source.replace("src.tools.", ""), n)

    if MCP_STATUS:
        st.markdown('<div class="side-title">Serveurs MCP</div>', unsafe_allow_html=True)
        for server, status in MCP_STATUS.items():
            side_row(server, status)

    for module, err in registry.LOAD_ERRORS.items():
        st.error(f"{module} ignoré : {err}")

    st.write("")
    if st.button("Nouvelle conversation", icon="🗨️", use_container_width=True):
        st.session_state.messages = []
        st.rerun()

st.markdown(
    """
    <div class="hero">
      <div class="hero-icon">🛡️</div>
      <div>
        <h1>Chatbot conformité</h1>
        <p>Données internes, sources OpenData et réglementation : posez votre question.</p>
      </div>
    </div>
    """,
    unsafe_allow_html=True,
)
st.session_state.setdefault("messages", [])


def render_details(details: dict) -> None:
    # Abstention : l'agent renvoie value=None, on affiche « inconnu ».
    value = details.get("value")
    css = "short-answer" if value else "short-answer unknown"
    st.markdown(
        f'<div class="{css}"><span class="label">Réponse courte</span>'
        f"<code>{html.escape(str(value or 'inconnu'))}</code></div>",
        unsafe_allow_html=True,
    )
    usage = details.get("usage", {})
    tokens = usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0)
    with st.expander(
        f"🔧 {len(details.get('tool_calls', []))} outil(s) · 📚 {len(details.get('sources', []))} source(s) · "
        f"⏱️ {details.get('latency_s', 0)} s · 🪙 {tokens} tokens"
    ):
        for call in details.get("tool_calls", []):
            with st.container(border=True):
                st.markdown(f'<span class="tool-name">{html.escape(call["name"])}</span>', unsafe_allow_html=True)
                st.code(json.dumps(call["arguments"], ensure_ascii=False, indent=2), language="json")
                st.caption(call["output_preview"])
        if details.get("sources"):
            st.markdown("**Sources**")
            for s in details["sources"]:
                st.markdown(f"- {s}")


for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])
        if message.get("details"):
            render_details(message["details"])

if question := st.chat_input("Posez une question de conformité…"):
    history = [{"role": m["role"], "content": m["content"]} for m in st.session_state.messages]
    st.session_state.messages.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(question)
    with st.chat_message("assistant"):
        with st.spinner("Analyse en cours…"):
            result = answer(question, history=history)
        st.markdown(result["answer"])
        render_details(result)
    st.session_state.messages.append({"role": "assistant", "content": result["answer"], "details": result})
