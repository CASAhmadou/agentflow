# AgentFlow — Partie 1 : outils et moteur

Plateforme visuelle de création d'agents IA (M2GL — Ingénierie logicielle AI-native 2).
Cette partie contient le **back-end** : les deux outils, le format JSON du workflow, le
compilateur JSON → LangGraph, l'exécution en flux et l'API FastAPI. Le canevas React Flow
(Partie 2) viendra dans `frontend/`.

## Installation (Windows, PowerShell)

```powershell
cd agentflow\backend
uv sync                      # crée .venv et installe tout (dont pytest)
copy .env.example .env       # puis colle ta clé Gemini dans GOOGLE_API_KEY
```

Clé Gemini gratuite : https://aistudio.google.com/apikey. Pour Groq ou Ollama :
`uv sync --extra groq` ou `uv sync --extra ollama`, puis change `provider` et `model` dans le bloc Agent.

## Lancer

| Quoi | Commande |
|---|---|
| Tests (sans réseau, modèle simulé) | `uv run pytest -q` |
| Démo du scénario imposé, dans le terminal | `uv run python scenario.py` |
| Autre workflow ou autre demande | `uv run python scenario.py workflows/wf-notes.json "Ta demande"` |
| Remettre le dossier de travail à zéro | `uv run python reinitialiser.py` |
| Vérifier les moyennes calculées par l'agent | `uv run python verifier.py workspace/data/resultats.xlsx` |
| API (doc interactive sur http://localhost:8000/docs) | `uv run uvicorn app.api:app --reload` |

Pendant la démo, l'agent s'arrête avant chaque écriture : réponds `o` pour approuver, `n` pour refuser.

## Structure

```
backend/
├── app/
│   ├── schemas.py        contrat JSON (nodes/edges React Flow), un modèle Pydantic par bloc
│   ├── securite.py       bac à sable (chemin_sur), liste blanche, journal des appels
│   ├── outils/excel.py   Tool01 : 5 fonctions openpyxl (fabrique_excel)
│   ├── outils/fichiers.py Tool02 : 6 fonctions fichiers (fabrique_fs)
│   ├── modele.py         création du LLM (Gemini, Groq, Ollama) + modèle simulé
│   ├── compilateur.py    validation par bloc + JSON -> StateGraph (interrupt, ToolNode)
│   ├── moteur.py         exécution en flux -> événements node_start, tool_call, ...
│   ├── db.py             SQLAlchemy + SQLite : workflows et exécutions
│   └── api.py            FastAPI : routes, SSE, décisions, historique
├── workflows/wf-notes.json   scénario imposé, écrit à la main
├── workspace/data/           dossier de travail (notes_M2GL.xlsx)
├── tests/                    44 tests : outils, bac à sable, compilateur, bout en bout, API
├── scenario.py  reinitialiser.py  verifier.py
```

## Le graphe compilé

```
START → modele ─(appels d'outils ?)─ non → END
          ↑            │ oui
          │        validation ── interrupt() si une fonction d'écriture vise un bloc
          │            │           avec human_review ; refus → message au modèle
          └─ outils ←──┘ approuvé
```

Le checkpointer SQLite garde l'état : la reprise après validation et la mémoire reposent sur
le `thread_id`. Mémoire `on` : l'API réutilise le `thread_id` envoyé ; `off` : un fil neuf par exécution.

## API

| Méthode | Route | Rôle |
|---|---|---|
| POST | `/workflows` | Créer un workflow |
| GET | `/workflows` | Lister les workflows |
| GET, PUT | `/workflows/{id}` | Charger, enregistrer |
| POST | `/workflows/{id}/validate` | Erreurs par bloc |
| POST | `/workflows/{id}/runs` | Démarrer (`{"message": "...", "thread_id": null}`) → `run_id` |
| GET | `/runs/{run_id}/events` | Flux SSE : `node_start`, `tool_call`, `tool_result`, `interrupt`, `decision`, `message`, `error`, `end` |
| POST | `/runs/{run_id}/decision` | `{"approuve": true, "commentaire": ""}` |
| GET | `/runs/{run_id}` | État et événements d'une exécution |
| GET | `/workflows/{id}/runs` | Historique |

## Sécurité des outils

- Tout chemin est résolu puis vérifié sous la racine du bloc ; `../`, chemins absolus et liens
  symboliques sortants sont refusés (testés).
- Liste blanche d'extensions ; lecture limitée à 20 Ko et 500 lignes ; liste limitée à 200 entrées.
- Les fonctions d'écriture n'existent que si `allow_write` (et `fs_supprimer` que si `allow_delete`).
- Validation humaine par interruption LangGraph avant toute écriture si `human_review`.
- Les erreurs deviennent des messages lisibles (« Feuille inconnue : Maths2 ») ; aucune exception n'arrête l'agent.
- `data_only=True` en lecture, et l'outil le signale au modèle.
- Journal de chaque appel dans `journal_outils.jsonl` : workflow, exécution, fonction, arguments, durée, résultat.

## Choix techniques à expliquer en soutenance

- **Cellules en liste** : `excel_ecrire_cellules` reçoit `[{"ref": "G2", "valeur": "14.5"}]` au lieu
  de `{"G2": 14.5}`. Un objet à clés libres est mal accepté par les déclarations de fonctions de
  Gemini ; la liste typée passe partout. Les nombres envoyés en texte sont reconvertis.
- **Refus** : chaque appel refusé reçoit un `ToolMessage` « Action refusée par l'utilisateur », puis
  on retourne au modèle sans exécuter `ToolNode`.
- **Itérations** : `max_iterations` devient le `recursion_limit` du graphe (3 nœuds par tour).
- **Modèle simulé** : `provider: "simule"` rejoue des réponses écrites d'avance ; les tests tournent sans réseau.

## Limites connues

- Les calculs de moyennes sont faits par le modèle (comme prévu par le sujet) : un petit modèle
  peut se tromper. `verifier.py` permet de le contrôler en démo.
- Une décision vaut pour toutes les écritures d'un même tour du modèle.
