# Assistant client Carthage Air

Agent ReAct (LangChain + Groq) qui répond aux questions d'un passager en combinant quatre
familles d'outils : **document** (RAG sur la politique), **base de données** (SQLite),
**API externe** (Open-Meteo) et **calcul** (Python). Lecture seule : aucune donnée n'est modifiée.

## Installation sur un nouvel ordinateur

Prérequis : une connexion Internet et une clé API Groq gratuite ([console.groq.com/keys](https://console.groq.com/keys)).
Python n'a pas besoin d'être installé : `uv` télécharge la bonne version.

### Méthode rapide

Windows : **double-cliquez sur `lancer.bat`**.

Au premier lancement, le script installe `uv`, crée `.env` et l'ouvre : collez-y votre clé
(`GROQ_API_KEY=...`), enregistrez, puis relancez. Il installe ensuite les dépendances, régénère la
base du jour, construit l'index (télécharge le modèle d'embeddings, ~470 Mo, une seule fois) et
ouvre l'interface sur http://localhost:8501.

### Méthode manuelle

```bash
# 1. installer uv : https://docs.astral.sh/uv/getting-started/installation/
uv sync                          # dépendances (.venv)
# 2. créer un fichier .env contenant : GROQ_API_KEY=votre_cle
uv run data/generer_base.py      # base avec les dates du jour (à refaire chaque jour)
uv run indexer.py                # index Chroma de la politique (une fois)
uv run streamlit run app.py      # interface web
```

Autres commandes :

```bash
uv run agent.py P1002 "Combien me coûte de partir le lendemain ?"   # test en terminal, avec la trace
uv run evaluer.py                                                    # joue les 12 scénarios
```

> Réseau d'entreprise ou d'université avec proxy HTTPS, ou antivirus qui inspecte HTTPS
> (Avast, Kaspersky…) : si `uv sync` échoue avec « invalid peer certificate », lancez
> `uv sync --system-certs`. L'application, elle, utilise `truststore` (magasin de certificats
> du système) : sans cela, chaque appel à Groq et à Open-Meteo échouait avec « Connection error ».
>
> Limites de l'offre gratuite Groq pour `gpt-oss-20b` : 8 000 tokens/minute et 200 000 tokens/jour.
> Une évaluation complète des 12 scénarios en consomme une bonne partie : évitez de l'enchaîner.

## Arborescence

```
assistant-carthage-air/
├── lancer.bat                     installation + lancement (double-clic)
├── app.py                         interface Streamlit
├── agent.py                       agent ReAct : prompt système, LLM, boucle
├── outils.py                      les 5 outils
├── indexer.py                     découpage de la politique + index Chroma
├── evaluer.py                     évaluation des 12 scénarios
├── data/
│   ├── generer_base.py            crée la base de test du jour
│   ├── carthage_air.sqlite        base de test (générée)
│   └── politique_carthage_air.md / .pdf   politique de la compagnie
├── scenarios_test.md / .json      les 12 scénarios et réponses attendues
├── rapport.md / Rapport_Carthage_Air.pdf   rapport de 3 pages
├── Diagrammes_Carthage_Air.pdf    architecture, graphe LangGraph et diagrammes UML
├── Fiche_projet_Carthage_Air.pdf  fiche de projet de 4 pages
└── pyproject.toml / uv.lock       dépendances
```

## Choix techniques

| Rôle | Choix |
|---|---|
| LLM | Groq `openai/gpt-oss-20b`, température 0, `max_tokens=8192`, 6 tentatives en cas de limite de débit 429 (modèle modifiable via `GROQ_MODEL`) |
| Agent | `langchain.agents.create_agent`, appel d'outils natif, `recursion_limit = 12` |
| RAG | `MarkdownHeaderTextSplitter` : un chunk par section `##`, ou par sous-section `###` (2.1, 4.2…) précédée du titre de sa section (18 chunks) ; embeddings locaux `paraphrase-multilingual-MiniLM-L12-v2` ; Chroma persistant ; **recherche hybride** : score sémantique (rang Chroma) + score lexical (mots sans accents tronqués à 5 lettres, comptés double dans le titre) ; 3 sections renvoyées avec leur titre |
| SQL | `sqlite3` ouvert en **lecture seule** (`mode=ro`), requêtes paramétrées `?` ; ville → aéroports par jointure (Paris = CDG + ORY) |
| API | Open-Meteo via `urllib`, délai 10 s, message clair si l'API ne répond pas ; coordonnées des 11 villes desservies codées en dur, géocodage Open-Meteo sinon |
| Calcul | `calculer_cout_modification` : frais Light 80 / Classic 40 / Flex-Business 0 DT + différence positive ; gratuit si vol annulé par la compagnie ; famille inconnue refusée |

**Sécurité (ENF-01).** Aucun outil ne reçoit l'identifiant du passager : `creer_outils(passager_id)`
fabrique les outils avec l'identifiant choisi dans l'interface, et l'agent est créé par passager.
Le LLM n'a donc aucun moyen technique de lire les billets d'un autre passager (T11).

**Interface.** Choix du passager (nouvelle conversation à chaque changement), boutons d'exemples,
historique dans `st.session_state` (contexte conversationnel, EF-10), trace de chaque outil
(arguments en `st.json`, extrait du résultat en `st.code`) dans un `st.status` qui se replie.
