"""Contrôle en une fois des prestataires de santé des sinistres.

Chaîne : claims.provider_finess -> FINESS (SIRET) -> Sirene (état de l'établissement,
date de fermeture) -> BODACC (procédures collectives, par SIREN).
Tout est recalculé à chaque appel à partir de la base chargée en mémoire.
"""

from __future__ import annotations

import contextvars
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from ..memory import MEMORY
from ..registry import tool
from ..trace import add_source
from .bodacc import bodacc_collective
from .entreprises import search_entreprise
from .finess import FINESS_FILE, _finess

MAX_WORKERS = 4
SIRENE_MIN_INTERVAL = 0.16  # ~6 requêtes/s : l'API Sirene limite à ~7/s
RETRIES = 3
MAX_LISTED = 60  # nombre max d'éléments listés par catégorie (compacité)

_rate_lock = threading.Lock()
_last_call = [0.0]


def _throttle() -> None:
    with _rate_lock:
        wait = _last_call[0] + SIRENE_MIN_INTERVAL - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_call[0] = time.monotonic()


def _with_retry(fn, *args, throttle: bool = False) -> dict:
    result: dict = {}
    for attempt in range(RETRIES):
        if throttle:
            _throttle()
        result = fn(*args)
        if not (isinstance(result, dict) and "error" in result):
            return result
        time.sleep(1 + attempt)
    return result


def _sirene_status(siret: str) -> dict:
    """État Sirene de l'établissement (SIRET) et de l'unité légale."""
    res = _with_retry(search_entreprise, siret, 1, throttle=True)
    if "error" in res:
        return {"error": res["error"]}
    for item in res.get("results", []):
        etab = item.get("etablissement_recherche")
        if etab:
            return {
                "trouve": True,
                "etat_etablissement": etab.get("etat_administratif"),  # A actif / F fermé
                "date_fermeture_etablissement": etab.get("date_fermeture"),
                "etat_unite_legale": item.get("etat_administratif"),  # A actif / C cessée
                "nom_sirene": item.get("nom_complet"),
            }
    return {"trouve": False}


def _parallel(fn, items: list[str]) -> dict[str, dict]:
    if not items:
        return {}
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        # copy_context : les sources consultées remontent bien dans la trace de la question
        futures = {i: pool.submit(contextvars.copy_context().run, fn, i) for i in items}
        return {i: f.result() for i, f in futures.items()}


def _clip(values: list) -> list:
    return values if len(values) <= MAX_LISTED else values[:MAX_LISTED] + [f"... (+{len(values) - MAX_LISTED})"]


@tool
def check_claim_providers(
    claim_type: str | None = None,
    claim_status: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    min_amount_claimed: float | None = None,
    check_external: bool = True,
    list_all_providers: bool = False,
) -> dict:
    """
    Audit IN ONE CALL every healthcare provider (claims.provider_finess) of the
    claims matching the filters. Use it for ANY question crossing claims with
    provider status: FINESS numbers that do not exist, providers whose SIRET is
    closed in Sirene (and claims dated AFTER the closure), providers with
    insolvency proceedings in the BODACC. Never loop over search_finess /
    search_entreprise / search_bodacc yourself for these questions.

    Chain: provider_finess -> FINESS register (SIRET) -> Sirene (status of the
    ESTABLISHMENT identified by the SIRET, closing date) -> BODACC ("procédures
    collectives", queried by SIREN = first 9 digits of the SIRET, all dates).
    Claims without a provider (death, optical...) are excluded.

    Parameters
    ----------
    claim_type : str, optional
        Exact claims.claim_type value, in English, e.g. "Dental", "Hospitalization",
        "Psychology", "Long Illness", "Work Accident", "Disability Leave".
    claim_status : str, optional
        Exact claims.claim_status value: "Approved", "Rejected" or "Pending".
    date_from, date_to : str, optional
        Inclusive bounds on claims.claim_date, format YYYY-MM-DD.
    min_amount_claimed : float, optional
        Keep claims with amount_claimed >= this value.
    check_external : bool, optional
        False = FINESS check only (no Sirene / BODACC calls, faster).
    list_all_providers : bool, optional
        True = also return one line per provider (verbose; only if needed).

    Returns
    -------
    dict
        n_claims, n_providers and, each with FINESS numbers and claim counts:
        not_in_finess (FINESS absent from the register), sirene_closed
        (establishment closed in Sirene, with n_claims_after_closure and their
        claim ids), bodacc_collective (insolvency proceedings), plus
        n_claims_after_closure_total. "complete": false and "errors" list the
        providers that could not be checked: then the answer is incomplete.
    """
    claims = MEMORY.get("claims")
    df = claims[claims.provider_finess.notna() & (claims.provider_finess.astype(str).str.strip() != "")]

    filters = {}
    for col, value in (("claim_type", claim_type), ("claim_status", claim_status)):
        if value:
            allowed = sorted(claims[col].dropna().unique())
            if value not in allowed:
                return {"error": f"{col} inconnu : {value!r}. Valeurs possibles : {allowed}"}
            df = df[df[col] == value]
            filters[col] = value
    if date_from:
        df = df[df.claim_date >= date_from]
        filters["date_from"] = date_from
    if date_to:
        df = df[df.claim_date <= date_to]
        filters["date_to"] = date_to
    if min_amount_claimed is not None:
        df = df[df.amount_claimed >= float(min_amount_claimed)]
        filters["min_amount_claimed"] = min_amount_claimed

    df = df.assign(provider_finess=df.provider_finess.astype(str).str.strip())
    claims_by_finess = df.groupby("provider_finess").claim_id.count().to_dict()
    providers = sorted(claims_by_finess)
    out: dict = {"filters": filters, "n_claims": int(len(df)), "n_providers": len(providers)}
    if not providers:
        return out

    # --- FINESS ----------------------------------------------------------------------
    if not FINESS_FILE.exists():
        return {**out, "error": "Référentiel FINESS absent : lancez scripts/telecharger_finess.py"}
    ref = _finess()
    ref = ref[ref.nofinesset.isin(providers)].drop_duplicates("nofinesset").set_index("nofinesset")
    add_source("data/enrichi/finess_etablissements.csv (FINESS, data.gouv.fr)")

    missing = [f for f in providers if f not in ref.index]
    out["not_in_finess"] = {
        "n_providers": len(missing),
        "n_claims": int(sum(claims_by_finess[f] for f in missing)),
        "finess": _clip(missing),
        "n_claims_by_finess": {f: int(claims_by_finess[f]) for f in missing[:MAX_LISTED]},
    }
    known = [f for f in providers if f in ref.index]
    siret_of = {f: str(ref.at[f, "siret"]).strip() for f in known}
    no_siret = [f for f in known if len(siret_of[f]) != 14]
    if no_siret:
        out["in_finess_without_siret"] = _clip(no_siret)

    rows = {
        f: {"finess": f, "nom_finess": ref.at[f, "rs"], "categorie": ref.at[f, "libcategetab"],
            "siret": siret_of[f], "n_claims": int(claims_by_finess[f])}
        for f in known
    }
    if not check_external:
        if list_all_providers:
            out["providers"] = list(rows.values())
        return out

    # --- Sirene + BODACC (en parallèle, avec reprise sur erreur) ------------------------
    sirets = sorted({siret_of[f] for f in known if f not in no_siret})
    sirens = sorted({s[:9] for s in sirets})
    sirene = _parallel(_sirene_status, sirets)
    bodacc = _parallel(lambda s: _with_retry(bodacc_collective, s), sirens)

    errors = []
    closed, collective = [], []
    total_after = 0
    for f, row in rows.items():
        siret = row["siret"]
        if f in no_siret:
            continue
        s = sirene.get(siret, {})
        b = bodacc.get(siret[:9], {})
        if "error" in s:
            errors.append({"finess": f, "source": "Sirene", "error": s["error"]})
        if "error" in b:
            errors.append({"finess": f, "source": "BODACC", "error": b["error"]})

        row["sirene_trouve"] = s.get("trouve")
        row["etat_etablissement"] = s.get("etat_etablissement")
        row["date_fermeture_etablissement"] = s.get("date_fermeture_etablissement")
        row["etat_unite_legale"] = s.get("etat_unite_legale")
        row["bodacc_nb_procedures"] = b.get("nb_annonces")

        closing = s.get("date_fermeture_etablissement")
        if s.get("etat_etablissement") == "F":
            if closing:  # dates AAAA-MM-JJ : la comparaison de textes suit l'ordre chronologique
                after = df[(df.provider_finess == f) & df.claim_date.notna() & (df.claim_date > closing)]
            else:
                after = df.iloc[0:0]
            total_after += len(after)
            closed.append({
                "finess": f, "siret": siret, "nom": row["nom_finess"],
                "date_fermeture_etablissement": closing,
                "etat_unite_legale": s.get("etat_unite_legale"),
                "n_claims": row["n_claims"],
                "n_claims_after_closure": int(len(after)),
                "claim_ids_after_closure": _clip(sorted(after.claim_id)),
            })
        if b.get("nb_annonces"):
            last = (b.get("annonces") or [{}])[0]
            collective.append({
                "finess": f, "siren": siret[:9], "nom": row["nom_finess"],
                "n_claims": row["n_claims"], "nb_annonces": b["nb_annonces"],
                "derniere_nature": last.get("nature"), "derniere_date": last.get("date_jugement") or last.get("date_parution"),
            })

    not_found = [f for f, r in rows.items() if r.get("sirene_trouve") is False]
    out["sirene_closed"] = {"n_providers": len(closed), "providers": closed}
    out["n_claims_after_closure_total"] = total_after
    out["bodacc_collective"] = {"n_providers": len(collective), "providers": collective}
    if not_found:
        out["siret_not_found_in_sirene"] = _clip(not_found)
    if list_all_providers:
        out["providers"] = list(rows.values())
    out["complete"] = not errors
    if errors:
        out["errors"] = errors
        out["warning"] = "Certains prestataires n'ont pas pu être vérifiés : le résultat est INCOMPLET."
    return out
