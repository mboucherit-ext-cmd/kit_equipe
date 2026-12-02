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


@lru_cache(maxsize=1)
def _persons_index() -> dict[tuple[str, str], list[dict]]:
    """(nom, prénom) normalisés -> entrées « Personne physique » du registre (nom officiel, prénoms, alias)."""
    index: dict[tuple[str, str], list[dict]] = {}
    for e in _registre()[1]:
        if e["nature"] != "Personne physique":
            continue
        last = _norm(e["nom"])
        firsts = {w for p in e["prenoms"] for w in _norm(p).split()}
        for a in e["alias"]:  # alias latins : « Prénom NOM » dans n'importe quel ordre
            words = _norm(a).split()
            if len(words) >= 2 and all(w.isascii() for w in words):
                for i, w in enumerate(words):
                    index.setdefault((w, words[0] if i else words[-1]), []).append(e)
        for f in firsts:
            index.setdefault((last, f), []).append(e)
    return index


def _birth_status(insured_birth: str, naissances: list[str]) -> str:
    """'date' si la date complète concorde, 'annee' si seule l'année concorde, 'non' sinon, 'inconnue'."""
    if not naissances:
        return "inconnue"
    try:
        y, m, d = insured_birth[:10].split("-")
    except ValueError:
        return "inconnue"
    status = "non"
    for n in naissances:
        parts = n.split("/")
        if parts[-1] != y:
            continue
        status = "annee" if status == "non" else status
        if len(parts) == 3 and parts[0].zfill(2) == d and parts[1].zfill(2) == m:
            return "date"
    return status


@tool
def screen_insured_against_asset_freeze(require_birth_match: bool = False, limit: int = 25) -> dict:
    """
    Screen ALL insured persons of the internal database (table insured_persons) against
    the embedded national asset-freeze register (DG Trésor), in one call. Use it for
    questions such as "how many insureds appear in the asset-freeze register?" or
    "which insureds are sanctioned?". A hit means the insured's last name and first name
    (accent/case-insensitive, any first name of the register entry, Latin aliases included)
    match a natural-person entry. Each hit carries a birth-date check:
    'date' (full date of birth identical), 'annee' (only the year identical),
    'non' (different birth date: probably a homonym) or 'inconnue' (register has no birth date).

    Parameters
    ----------
    require_birth_match : bool, optional
        If true, only count hits whose birth date is confirmed ('date', or 'annee'
        when the register only gives a year). Default false (name match only).
    limit : int, optional
        Maximum number of hits listed (default 25, max 200).

    Returns
    -------
    dict
        publication_date, insured_screened, hit counts (name_matches, birth_confirmed,
        probable_homonyms) and the listed hits (insured_id, register id, birth check).
    """
    from ..memory import MEMORY

    if not GELS_FILE.exists():
        return {"error": "Registre des gels absent : data/enrichi/gels_avoirs.json"}
    persons = MEMORY.get("insured_persons")
    index = _persons_index()
    hits = []
    for r in persons[["insured_id", "first_name", "last_name", "birth_date"]].itertuples(index=False):
        first = _norm(r.first_name or "").split()
        last = _norm(r.last_name or "")
        if not first or not last:
            continue
        seen = set()
        for f in first:
            for e in index.get((last, f), []):
                if e["id"] in seen:
                    continue
                seen.add(e["id"])
                hits.append({
                    "insured_id": r.insured_id,
                    "register_id": e["id"],
                    "register_name": f"{e['nom']} {' '.join(e['prenoms'])}".strip(),
                    "birth_check": _birth_status(str(r.birth_date or ""), e["naissance"]),
                    "fondement_juridique": e["fondement_juridique"][:1],
                })
    add_source("data/enrichi/gels_avoirs.json (registre national des gels des avoirs, DG Trésor)")
    confirmed = [h for h in hits if h["birth_check"] in ("date", "annee")]
    kept = confirmed if require_birth_match else hits
    limit = max(1, min(int(limit), 200))
    return {
        "publication_date": _registre()[0],
        "insured_screened": int(len(persons)),
        "name_matches": len({h["insured_id"] for h in hits}),
        "birth_confirmed": len({h["insured_id"] for h in confirmed}),
        "probable_homonyms": len({h["insured_id"] for h in hits} - {h["insured_id"] for h in confirmed}),
        "insured_ids": sorted({h["insured_id"] for h in kept}),
        "hits": kept[:limit],
    }
