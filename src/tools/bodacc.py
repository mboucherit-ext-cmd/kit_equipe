"""Outil BODACC : annonces de procédures collectives d'une entreprise (API publique, sans clé)."""

from __future__ import annotations

import json
import re

from ..cache import get_json
from ..registry import tool

BODACC_URL = (
    "https://bodacc-datadila.opendatasoft.com/api/explore/v2.1/"
    "catalog/datasets/annonces-commerciales/exports/json"
)


def bodacc_collective(siren: str) -> dict:
    """Annonces « Procédures collectives » publiées au BODACC pour un SIREN (toutes dates).

    Renvoie {"siren", "nb_annonces", "annonces": [...]} (plus récentes d'abord),
    ou {"siren", "error"} en cas d'échec réseau. Utilisé aussi par prestataires.py.
    """
    siren = re.sub(r"\D", "", str(siren))[:9]
    if len(siren) != 9:
        return {"siren": siren, "error": "SIREN invalide : 9 chiffres attendus (ou un SIRET de 14 chiffres)."}

    rows = get_json(BODACC_URL, {
        "where": f'registre like "{siren}" and familleavis="collective"',
        "select": "dateparution,tribunal,jugement",
        "order_by": "dateparution desc",
        "limit": -1,
    })
    if isinstance(rows, dict) and "error" in rows:
        return {"siren": siren, "error": rows["error"]}

    annonces = []
    for row in rows or []:
        try:
            jugement = json.loads(row.get("jugement") or "{}")
        except (TypeError, ValueError):
            jugement = {}
        annonces.append({
            "date_parution": row.get("dateparution"),
            "date_jugement": jugement.get("date"),
            "nature": jugement.get("nature") or jugement.get("famille"),
            "tribunal": row.get("tribunal"),
        })
    return {"siren": siren, "nb_annonces": len(annonces), "annonces": annonces}


@tool
def search_bodacc(siren: str, max_annonces: int = 5) -> dict:
    """
    Check whether a French company has insolvency proceedings ("procédures
    collectives": sauvegarde, redressement judiciaire, liquidation judiciaire,
    plan de cession, clôture...) published in the BODACC (official gazette of
    commercial announcements, all dates). Query BY SIREN only: the establishment
    name in FINESS often differs from the legal name used in the BODACC.

    Use it for a single company. To check ALL the healthcare providers of the
    claims at once, use check_claim_providers instead (it already includes BODACC).
    It does NOT return other announcement types (sales, registrations, accounts).

    Parameters
    ----------
    siren : str
        9-digit SIREN, or a 14-digit SIRET (its first 9 digits are used).
    max_annonces : int, optional
        Maximum number of announcements returned, most recent first (default 5).

    Returns
    -------
    dict
        siren, procedure_collective (bool), nb_annonces, and the most recent
        announcements (publication date, judgment date, nature, court).
    """
    result = bodacc_collective(siren)
    if "error" in result:
        return result
    return {
        "siren": result["siren"],
        "procedure_collective": result["nb_annonces"] > 0,
        "nb_annonces": result["nb_annonces"],
        "annonces_recentes": result["annonces"][: max(1, min(int(max_annonces), 20))],
    }
