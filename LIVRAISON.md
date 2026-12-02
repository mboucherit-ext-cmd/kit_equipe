# Livraison — Trois petits chats

> À remplir avant de poser le tag `livraison` (voir « Livraison » dans le README).
> Le jury lance votre bot **sans votre `.env`** : tout ce qui n'est pas écrit ici ou dans le code n'existera pas.

## Équipe

| Rôle | Nom |
|---|---|
| Manager | D |
| Membres (initiales) | M, T, M, Y, D, R |

## Variables d'environnement nécessaires

Hors LLM et base (imposés par le jury). Aucune clé supplémentaire n'est nécessaire.

| Variable | À quoi elle sert | Obligatoire ? |
|---|---|---|
| _aucune_ | Toutes les sources externes utilisées sont publiques et sans clé | non |

Réglages de l'agent : valeurs par défaut dans `src/config.py` (`AGENT_MAX_TURNS` = 8, `MAX_TOOL_OUTPUT_CHARS` = 12000), inchangées à ce jour.

## Sources externes et serveurs MCP utilisés

- **Sirene** : API publique `recherche-entreprises.api.gouv.fr` (outil `search_entreprise`), sans clé.
- **FINESS** : copie embarquée (outil `search_finess`).
- **Registre national des gels des avoirs (DG Trésor)** : copie embarquée (outils `search_gel_avoirs` et `screen_insured_against_asset_freeze`, ce dernier croise tous les adhérents avec le registre, nom + prénom + date de naissance).
- **Annuaire Santé (RPPS)** : serveur MCP data.gouv (`https://mcp.data.gouv.fr/mcp`), outils `search_datasets`, `list_dataset_resources`, `query_resource_data` uniquement. Ressource « personne-activité » `fffda7e9-0ea2-4c35-bba0-4496f3af935d`, filtre sur `Numéro FINESS site`. Contient des noms de vrais professionnels : ne jamais les recopier.
- **BODACC** : API publique DILA `bodacc-datadila.opendatasoft.com` (jeu `annonces-commerciales`, famille « Procédures collectives », toutes dates), sans clé. Interrogé **par SIREN** (outil `search_bodacc`).
- **Pipeline prestataires** : outil `check_claim_providers` (filtres : type, statut, dates, montant minimum). En un seul appel : `claims.provider_finess` → FINESS (SIRET) → Sirene (état de l'**établissement**, date de fermeture) → BODACC (par SIREN) → sinistres postérieurs à la fermeture. Appels parallèles limités à ~6 req/s (limite Sirene ~7/s), 3 tentatives ; `"complete": false` si un prestataire n'a pas pu être vérifié. À froid, 82 prestataires : ~26 s.

## Données embarquées (`data/enrichi/`)

| Fichier | Source | Date d'extraction |
|---|---|---|
| `finess_etablissements.csv` | data.gouv.fr (FINESS), établissements ouverts uniquement | 2026-05-12 (téléchargé le 2026-11-12) |
| `gels_avoirs.json` | DG Trésor, `gels-avoirs.dgtresor.gouv.fr` (dernière publication JSON) | publication du 2026-12-01 |

## Prompt et comportement

- `prompts/system.md` : sections Annuaire Santé (RPPS), Repères réglementaires (résiliation infra-annuelle, art. 22 RGPD, notification CNIL 72 h, droit d'accès, conservation LCB-FT) et Abstention (`Réponse courte: inconnu`).
- `src/agent.py` : une valeur « inconnu (explication…) » est traitée comme une abstention.

## Limites connues

- Le corpus réglementaire se limite aux repères du prompt : pas d'indexation des codes (RGPD, Code de la mutualité, Code des assurances, CMF).
- Le registre des gels est une copie figée : une personne inscrite après le 2026-12-01 n'est pas détectée.
- Le RPPS est interrogé par nombre de lignes d'activité, pas par professionnels distincts.
- FINESS ne liste que les établissements ouverts et peut être en retard sur Sirene.
- Le juge LLM du dev set fait varier certaines notes (D14, D18) d'une exécution à l'autre.
- Score sur le dev set avant intégration du lot « prestataires » : 88,5 (D24 et D25 non résolues).
- `evaluation/scoring.py` (`score_ids`) ne reconnaît que les identifiants à préfixe (`CLM_`, `RULE_`) : une liste de numéros FINESS exacte (D24, D25) y est notée -0,25. À signaler à l'organisation.
- Le pipeline prestataires dépend des API Sirene et BODACC en direct : en cas d'indisponibilité, l'outil renvoie `"complete": false` et le bot doit s'abstenir.
