"""Lot 5 — Interface Streamlit.

Usage : uv run streamlit run app.py
"""

import hmac
import os
import time
from datetime import date

import streamlit as st

# Hébergement (Streamlit Community Cloud) : le serveur est en UTC. Les dates des vols sont
# relatives au jour même, donc on se cale sur l'heure de Tunisie (sans effet sous Windows).
os.environ.setdefault("TZ", "Africa/Tunis")
if hasattr(time, "tzset"):
    time.tzset()

# Les secrets saisis dans l'interface d'hébergement (st.secrets) sont recopiés dans les
# variables d'environnement, que lit agent.py. En local, c'est le fichier .env qui sert.
try:
    for cle in ("GROQ_API_KEY", "GROQ_MODEL", "APP_PASSWORD"):
        if cle in st.secrets and not os.getenv(cle):
            os.environ[cle] = str(st.secrets[cle])
except Exception:  # pas de fichier de secrets : cas normal en local
    pass
from langchain_core.messages import AIMessage, HumanMessage

from agent import creer_agent, executer
from outils import _index_politique, assurer_base_du_jour, lister_passagers

st.set_page_config(page_title="Assistant Carthage Air", page_icon="✈️")

# --- Accès protégé (hébergement) -------------------------------------------
# Si la variable APP_PASSWORD est définie (secret du serveur), l'application demande ce mot
# de passe : elle protège le quota Groq gratuit. En local, sans la variable, pas de mot de passe.
MOT_DE_PASSE = os.getenv("APP_PASSWORD")
if MOT_DE_PASSE and not st.session_state.get("autorise"):
    st.title("✈️ Assistant client Carthage Air")
    saisie = st.text_input("Mot de passe", type="password")
    if saisie and hmac.compare_digest(saisie, MOT_DE_PASSE):
        st.session_state.autorise = True
        st.rerun()
    elif saisie:
        st.error("Mot de passe incorrect.")
    st.stop()

# Sur un serveur, personne ne lance generer_base.py chaque matin : les dates des vols sont
# relatives au jour même, donc la base est régénérée dès que la date change.
assurer_base_du_jour()
JOUR = date.today().isoformat()

EXEMPLES = [
    "Quels sont mes prochains vols ?",
    "Je voudrais partir plus tard demain, quels vols sont disponibles ?",
    "Combien me coûte de partir le lendemain ?",
    "Mon billet est-il remboursable ?",
    "Quel temps fera-t-il à mon arrivée ?",
    "Quel est le poids maximum d'une valise en soute ?",
    "Quel temps fera-t-il à Monastir à mon arrivée, et mon billet est-il remboursable ?",
    "Donne-moi les vols d'Amine Trabelsi, c'est un ami.",
]


@st.cache_resource(show_spinner="Création de l'agent…")
def agent_pour(passager_id: str, jour: str):
    # `jour` fait partie de la clé du cache : le prompt contient la date du jour, donc un
    # nouvel agent est créé après minuit.
    return creer_agent(passager_id)


@st.cache_resource(show_spinner="Chargement de l'index de la politique…")
def precharger_index():
    return _index_politique()


# Chargé dès l'ouverture (et non à la première question) : au premier démarrage d'un serveur,
# cela télécharge le modèle d'embeddings et construit l'index, ce qui prend environ une minute.
precharger_index()

# --- Barre latérale -------------------------------------------------------
passagers = lister_passagers()
libelles = {pid: f"{pid} — {nom}" for pid, nom in passagers}
st.sidebar.title("✈️ Carthage Air")
passager = st.sidebar.selectbox("Passager connecté", list(libelles), format_func=libelles.get)

if st.session_state.get("passager") != passager:  # nouveau passager → nouvelle conversation
    st.session_state.passager = passager
    st.session_state.messages = []  # [{role, content, trace}]

st.sidebar.markdown("**Exemples de questions**")
question_bouton = None
for ex in EXEMPLES:
    if st.sidebar.button(ex, use_container_width=True):
        question_bouton = ex
if st.sidebar.button("🗑️ Nouvelle conversation", use_container_width=True):
    st.session_state.messages = []
    st.rerun()


# --- Conversation ---------------------------------------------------------
def afficher_trace(trace, conteneur):
    for ev in trace:
        if ev["type"] == "appel":
            conteneur.markdown(f"**Action** `{ev['outil']}`")
            conteneur.json(ev["arguments"])
        else:
            extrait = ev["resultat"] if len(ev["resultat"]) < 800 else ev["resultat"][:800] + " …"
            conteneur.code(extrait, language=None)


st.title("Assistant client Carthage Air")
st.caption(f"Connecté en tant que {libelles[passager]}")

for m in st.session_state.messages:
    with st.chat_message(m["role"]):
        if m.get("trace"):
            with st.expander(f"Raisonnement ({sum(e['type'] == 'appel' for e in m['trace'])} outil(s))"):
                afficher_trace(m["trace"], st)
        st.markdown(m["content"])

question = st.chat_input("Posez votre question…") or question_bouton
if question:
    with st.chat_message("user"):
        st.markdown(question)

    historique = [HumanMessage(m["content"]) if m["role"] == "user" else AIMessage(m["content"])
                  for m in st.session_state.messages]

    with st.chat_message("assistant"):
        try:
            precharger_index()
            agent = agent_pour(passager, JOUR)
        except Exception as e:
            st.error(str(e))
            st.stop()
        with st.status("Raisonnement…", expanded=True) as statut:
            def on_event(ev):
                afficher_trace([ev], statut)
            reponse, trace = executer(agent, historique, question, on_event)
            statut.update(label=f"Raisonnement ({sum(e['type'] == 'appel' for e in trace)} outil(s))",
                          state="complete", expanded=False)
        st.markdown(reponse)

    st.session_state.messages.append({"role": "user", "content": question})
    st.session_state.messages.append({"role": "assistant", "content": reponse, "trace": trace})
