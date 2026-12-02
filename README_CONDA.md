# Installation avec conda (sans uv)

Ce guide remplace la partie « Démarrage » du `README.md` pour les postes où `uv`
ne peut pas être installé (proxy d'entreprise). Le reste du `README.md` (règles,
architecture, notation, livraison) s'applique tel quel.

On utilise l'environnement conda **`py310`** (Python 3.10) et `pip` pour
installer les paquets à partir de `requirements.txt`.

> `pyproject.toml` indique `requires-python >= 3.12`, mais le code du kit est
> compatible Python 3.10 (vérifié : `tests/smoke_test.py` passe entièrement).
> Pip choisit tout seul des versions compatibles 3.10 (ex. pandas 2.x).
> Ne modifiez pas `pyproject.toml` ni `uv.lock` : le jury utilise `uv`.

## Correspondance uv → conda

| uv | conda / pip |
|---|---|
| `curl … install.sh \| sh` | rien à faire (conda est déjà installé) |
| `uv sync` | `conda activate py310` puis `pip install -r requirements.txt` |
| `uv sync --group dev` | `pip install -r requirements-dev.txt` (ajoute jupyter) |
| `uv run <commande>` | `conda activate py310` puis `<commande>` |
| `uv add <paquet>` | `pip install <paquet>` **+** l'ajouter à `requirements.txt` **et** à `pyproject.toml` |

## Démarrage (10 min)

À lancer depuis **Anaconda Prompt** (ou un PowerShell où `conda init powershell`
a été fait), dans le dossier du projet :

```bat
conda env list                                   :: liste les environnements (py310 doit apparaître)
conda activate py310
python --version                                 :: Python 3.10.x

pip install -r requirements.txt                  :: équivalent de « uv sync »
:: pip install -r requirements-dev.txt           :: optionnel : jupyter

copy .env.example .env                           :: renseignez la clé LLM fournie
python tests/smoke_test.py                       :: vérifie le kit (sans clé)
streamlit run app.py                             :: interface de chat
python team_bot.py "Combien de contrats résiliés ont encore un prélèvement actif ?"
python -m evaluation.eval_local --no-judge       :: score sur le jeu de dev
```

### Sans activer l'environnement

Si `conda` n'est pas reconnu dans votre terminal, appelez directement le Python
de l'environnement (adaptez le chemin : `conda env list` l'affiche) :

```powershell
$py = "$env:USERPROFILE\Miniconda\envs\py310\python.exe"
& $py -m pip install -r requirements.txt
& $py tests/smoke_test.py
& $py -m streamlit run app.py
& $py team_bot.py "Combien de contrats résiliés ont encore un prélèvement actif ?"
& $py -m evaluation.eval_local --no-judge
```

(`python -m streamlit` évite le problème du dossier `Scripts` absent du PATH.)

## Si pip est bloqué par le proxy

```bat
pip install --proxy http://utilisateur:motdepasse@proxy.entreprise:port -r requirements.txt
```

ou de façon permanente : `pip config set global.proxy http://proxy.entreprise:port`.
En cas d'erreur de certificat SSL, mettez pip à jour
(`python -m pip install --upgrade pip`) : les versions récentes utilisent le
magasin de certificats Windows, qui contient celui du proxy.

## Erreur `CERTIFICATE_VERIFY_FAILED` (proxy d'entreprise)

Si le bot échoue avec `self-signed certificate in certificate chain`, le proxy
intercepte le HTTPS avec un certificat que Python ne connaît pas (mais Windows,
si). À faire **une seule fois**, `py310` activé :

```bat
pip install truststore
python -c "import sysconfig,pathlib; p=pathlib.Path(sysconfig.get_paths()['purelib'])/'sitecustomize.py'; p.write_text('try:\n    import truststore\n    truststore.inject_into_ssl()\nexcept Exception:\n    pass\n'); print(p)"
python -c "import ssl; print(ssl.SSLContext)"
```

La dernière commande doit afficher `<class 'truststore._api.SSLContext'>`.
Ce fichier vit dans l'environnement conda, pas dans le dépôt : rien ne change
pour le jury (et `src/llm.py`, protégé, n'est pas touché).

## Ajouter une dépendance

```bat
conda activate py310
pip install <paquet>
```

Puis ajoutez-la **aux deux endroits** :
- `requirements.txt` (pour vous et votre équipe sous conda) ;
- `pyproject.toml`, section `dependencies` (pour le jury, qui installe avec
  `uv sync`). Sans uv, vous ne pourrez pas régénérer `uv.lock` : demandez à
  un coéquipier qui a uv de lancer `uv lock` avant la livraison.

## Livraison

Identique au `README.md`, en remplaçant `uv run python` par `python` :

```bat
conda activate py310
python tests/smoke_test.py
git add -A && git commit -m "Livraison"
git tag livraison && git push origin main --tags
```
