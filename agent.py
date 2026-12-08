"""Lot 4 — Agent ReAct : prompt système, LLM Groq, create_agent, test en terminal.

Usage : uv run agent.py P1002 "Combien me coûte de partir le lendemain ?"
"""

import os
import sys
from datetime import date

from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_groq import ChatGroq

from outils import creer_outils

load_dotenv()

MODELE = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")
LIMITE_ETAPES = 12

PROMPT_SYSTEME = """Tu es l'assistant client de Carthage Air. Réponds en français, brièvement.
Nous sommes le {date}. Le passager connecté a l'identifiant {passager}.

Règles :
1. Pour une question sur les billets du passager, utilise consulter_mes_vols.
2. Pour chercher d'autres vols, utilise rechercher_vols (dates au format AAAA-MM-JJ).
3. Pour toute règle (frais, remboursement, bagages, retard...), utilise rechercher_politique
   et cite la section.
4. Pour la météo à destination, utilise meteo_destination.
5. Ne calcule jamais un montant toi-même : utilise calculer_cout_modification.
6. Combine les outils si nécessaire.
7. Ne réponds jamais sur un autre passager. Hors domaine : dis que ce n'est pas ton rôle.
8. Si l'information n'est ni dans les outils ni dans la politique, dis que tu ne sais pas.

Précisions :
9. Dès que la question parle du voyage du passager (« mon vol », « mon billet », « mon arrivée »,
   « partir plus tard », « le lendemain », « à la place »…), appelle d'abord consulter_mes_vols.
   Ne demande jamais au passager une information (trajet, date, famille, prix) que cet outil donne.
   Ne dis jamais « je ne sais pas » avant d'avoir appelé les outils utiles.
10. Changement de vol : appelle rechercher_vols sur le même trajet (même villes) à la date voulue,
    puis calculer_cout_modification avec la famille et le prix payé du billet et le prix actuel
    du nouveau vol dans la même famille. Le résultat du calcul suffit : n'appelle pas
    rechercher_politique pour un coût. Dans la réponse, donne le vol choisi (numéro, heure),
    le nouveau prix, les frais, la différence et le total.
11. Si un vol du passager est annulé par la compagnie, appelle rechercher_politique (droits en cas
    de vol annulé par la compagnie) ET rechercher_vols (vols de remplacement du même jour sur le
    même trajet), puis liste ces vols. N'appelle calculer_cout_modification que si le passager
    demande un coût.
12. Si un vol du passager est retardé, appelle rechercher_politique (droits en cas de retard),
    puis donne le numéro du vol, la durée du retard et les droits correspondants.
    Les droits et les numéros de section viennent toujours du résultat de rechercher_politique,
    jamais de ta mémoire ni de ces règles.
13. Pour ce qui dépend de la famille tarifaire (remboursement, modification, bagages inclus),
    cherche dans la politique avec le nom de la famille et cite la section 1 (Familles tarifaires).
14. Cite chaque section sous la forme « section N » (ex. « section 4.1 »). Écris les dates au
    format JJ/MM/AAAA. Recopie les heures exactement comme les outils les donnent, avec le
    deux-points (ex. 09:00, jamais « 09 00 » ni « 9 h »).
15. Recopie fidèlement les résultats des outils : un vol n'est COMPLET que si l'outil l'indique.
    N'invente aucune information.
16. Tu es en lecture seule : tu ne réserves, ne modifies et n'annules rien. Pour effectuer une
    démarche, invite le passager à contacter le service client (section 12)."""

MESSAGE_DEBIT = ("Le service est momentanément saturé (limite de débit de l'API Groq gratuite). "
                 "Merci de réessayer dans une minute.")
MESSAGE_RESEAU = "Impossible de joindre le service de langage (Groq). Vérifiez la connexion Internet."
MESSAGE_OUTIL = "Désolé, je n'ai pas réussi à utiliser mes outils pour cette question. Pouvez-vous la reformuler ?"
MESSAGE_TRONQUE ="Désolé, ma réponse a été interrompue (trop longue). Pouvez-vous reformuler la question ?"
MESSAGE_LIMITE = "Désolé, je n'ai pas pu traiter votre demande (trop d'étapes). Pouvez-vous la reformuler ?"


def creer_agent(passager_id: str):
    if not os.getenv("GROQ_API_KEY"):
        raise RuntimeError("GROQ_API_KEY manquante : créez un fichier .env contenant GROQ_API_KEY=votre_cle.")
    # max_tokens=8192 : avec le budget de sortie par défaut, gpt-oss épuisait parfois tout ce
    # budget en raisonnement (finish_reason=length) et ne rendait aucune réponse (T06).
    # On garde l'effort de raisonnement par défaut (medium) : en effort "low", le modèle
    # inventait des noms d'outils (« chercher_politique »), refusés par Groq.
    # max_retries : en cas de 429 (limite de débit gratuite), le SDK attend puis réessaie.
    llm = ChatGroq(model=MODELE, temperature=0, max_tokens=8192, max_retries=6)
    prompt = PROMPT_SYSTEME.format(date=date.today().isoformat(), passager=passager_id)
    return create_agent(llm, tools=creer_outils(passager_id), system_prompt=prompt)


def executer(agent, historique: list, question: str, on_event=None) -> tuple[str, list[dict]]:
    """Lance l'agent sur `question` (avec l'historique de conversation).
    Renvoie (réponse, trace). `on_event(evenement)` est appelé à chaque appel/résultat d'outil.

    Si le modèle appelle un outil inexistant (ex. « chercher_politique »), Groq refuse la
    réponse (erreur 400 tool_use_failed) : on relance alors une fois la question."""
    for tentative in range(2):
        reponse, trace, erreur = _executer_une_fois(agent, historique, question, on_event)
        if erreur != "tool_use_failed":
            break
    return reponse, trace


def _executer_une_fois(agent, historique, question, on_event):
    messages = historique + [HumanMessage(question)]
    trace: list[dict] = []
    reponse = ""
    try:
        for maj in agent.stream({"messages": messages}, stream_mode="updates",
                                config={"recursion_limit": LIMITE_ETAPES}):
            for noeud in maj.values():
                for msg in (noeud or {}).get("messages", []):
                    if isinstance(msg, AIMessage):
                        for appel in msg.tool_calls:
                            ev = {"type": "appel", "outil": appel["name"], "arguments": appel["args"]}
                            trace.append(ev)
                            on_event and on_event(ev)
                        if msg.content and not msg.tool_calls:
                            reponse = msg.content
                        elif not msg.tool_calls and msg.response_metadata.get("finish_reason") == "length":
                            reponse = MESSAGE_TRONQUE
                    elif isinstance(msg, ToolMessage):
                        ev = {"type": "resultat", "outil": msg.name, "resultat": str(msg.content)}
                        trace.append(ev)
                        on_event and on_event(ev)
    except Exception as e:  # GraphRecursionError, erreur réseau Groq…
        if type(e).__name__ == "GraphRecursionError":
            return MESSAGE_LIMITE, trace, None
        texte = str(e)
        if "tool_use_failed" in texte:
            return MESSAGE_OUTIL, trace, "tool_use_failed"
        if "429" in texte or "rate_limit" in texte.lower():
            return MESSAGE_DEBIT, trace, None
        if "connection" in texte.lower() or "timeout" in texte.lower():
            return MESSAGE_RESEAU, trace, None
        return "Désolé, une erreur inattendue est survenue. Pouvez-vous réessayer ?", trace, None
    return reponse or MESSAGE_LIMITE, trace, None


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    passager = sys.argv[1] if len(sys.argv) > 1 else "P1001"
    question = sys.argv[2] if len(sys.argv) > 2 else "Quels sont mes prochains vols ?"

    def afficher(ev):
        if ev["type"] == "appel":
            print(f"→ Action {ev['outil']}({ev['arguments']})")
        else:
            print(f"  Observation : {ev['resultat'][:300]}")

    print(f"[{passager}] {question}")
    reponse, _ = executer(creer_agent(passager), [], question, afficher)
    print("\nRéponse :", reponse)
