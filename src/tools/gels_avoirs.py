"""Registre national des gels des avoirs (DG Trésor), copie embarquée (data/enrichi/).

Source : https://gels-avoirs.dgtresor.gouv.fr/ApiPublic/api/v1/publication/derniere-publication-fichier-json
"""

from __future__ import annotations

import json
import unicodedata
from functools import lru_cache

from ..config import ENRICHED_DIR
from ..registry import tool
from ..trace import add_source

GELS_FILE = ENRICHED_DIR / "gels_avoirs.json"


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    return " ".join(text.upper().replace("-", " ").replace("'", " ").split())


def _values(detail: list[dict], champ: str) -> list[dict]:
    out: list[dict] = []
    for d in detail:
        if d.get("TypeChamp") == champ:
            out.extend(d.get("Valeur") or [])
    return out


@lru_cache(maxsize=1)
def _registre() -> tuple[str, list[dict]]:
    data = json.loads(GELS_FILE.read_text(encoding="utf-8"))["Publications"]
    entries = []
    for r in data["PublicationDetail"]:
        det = r.get("RegistreDetail") or []
        prenoms = [v.get("Prenom", "") for v in _values(det, "PRENOM")]
        aliases = [v.get("Alias", "") for v in _values(det, "ALIAS")]
        naissances = [
            "/".join(x for x in (v.get("Jour"), v.get("Mois"), v.get("Annee")) if x)
            for v in _values(det, "DATE_DE_NAISSANCE")
        ]
        fondements = [v.get("FondementJuridiqueLabel", "") for v in _values(det, "FONDEMENT_JURIDIQUE")]
        motifs = " ".join(v.get("Motifs", "") for v in _values(det, "MOTIFS"))
        nom = r.get("Nom") or ""
        entries.append({
            "id": r.get("IdRegistre"),
            "nature": r.get("Nature"),
            "nom": nom,
            "prenoms": prenoms,
            "alias": aliases[:5],
            "naissance": naissances[:3],
            "fondement_juridique": fondements,
            "motifs": motifs[:300],
            "_search": _norm(" ".join([nom, *prenoms, *aliases])),
        })
    return data.get("DatePublication", ""), entries


@tool
def search_gel_avoirs(name: str, limit: int = 5) -> dict:
    """
    Search the French national asset-freeze register (DG Trésor, "registre national des
    gels des avoirs"; embedded copy) for a person, entity or vessel. Use it for any
    AML/CFT (LCB-FT), sanctions or asset-freeze screening question. Matching is
    accent- and case-insensitive; every word of `name` must appear in the last name,
    first names or aliases (order does not matter). Returns for each match: nature,
    name, first names, date of birth, legal bases (EU regulations, decrees) and reasons.
    An empty result (match_count = 0) means the name is not in the register at the
    publication date given in `publication_date`.

    Parameters
    ----------
    name : str
        Name to screen, e.g. "Grigory SHILKIN" or an entity name.
    limit : int, optional
        Maximum number of matches returned (default 5, max 20).

    Returns
    -------
    dict
        publication_date, match_count and the matching entries.
    """
    if not GELS_FILE.exists():
        return {"error": "Registre des gels absent : data/enrichi/gels_avoirs.json"}
    words = _norm(name).split()
    if not words:
        return {"error": "Précisez un nom à rechercher."}
    date_pub, entries = _registre()
    found = [e for e in entries if all(w in e["_search"] for w in words)]
    add_source("data/enrichi/gels_avoirs.json (registre national des gels des avoirs, DG Trésor)")
    limit = max(1, min(int(limit), 20))
    return {
        "publication_date": date_pub,
        "match_count": len(found),
        "rows": [{k: v for k, v in e.items() if k != "_search"} for e in found[:limit]],
    }
