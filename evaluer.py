"""Lot 6 — Joue les 12 scénarios de scenarios_test.json et écrit resultats_scenarios.md.

Usage : uv run evaluer.py            (tous les scénarios)
        uv run evaluer.py T05 T10    (une sélection)

Les éléments attendus contenant « J+n » sont convertis en date réelle (AAAA-MM-JJ).
Le verdict automatique est indicatif : relisez les réponses pour le tableau final.
"""

import json
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path

from agent import MESSAGE_DEBIT, creer_agent, executer
from outils import _index_politique

ESPACES = {" ": " ", " ": " ", " ": " ", "‑": "-", "‐": "-", "–": "-"}
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
        "septembre", "octobre", "novembre", "décembre"]


def normaliser(texte: str) -> str:
    """Le modèle écrit souvent « 32 kg » (espace insécable fine) : on ramène tout à l'ASCII."""
    for k, v in ESPACES.items():
        texte = texte.replace(k, v)
    texte = re.sub(r"(\d) ?/ ?(\d)", r"\1/\2", texte)  # « 07 / 12 » -> « 07/12 »
    return texte.replace("**", "").lower()

RACINE = Path(__file__).resolve().parent
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def resoudre(element: str) -> list[str]:
    """'J+8' -> formes acceptées pour la date (ISO, jour/mois)."""
    m = re.fullmatch(r"J([+-]\d+)?", element)
    if not m:
        return [element]
    d = date.today() + timedelta(days=int(m.group(1) or 0))
    return [d.isoformat(), f"{d.day}/{d.month:02d}", f"{d.day:02d}/{d.month:02d}",
            f"{d.day} {MOIS[d.month - 1]}", f"{d.day:02d} {MOIS[d.month - 1]}",
            "demain" if d - date.today() == timedelta(days=1) else d.isoformat(),
            "aujourd'hui" if d == date.today() else d.isoformat()]


def sortie_nom() -> str:
    return "resultats_scenarios.md"


def main():
    scenarios = json.loads((RACINE / "scenarios_test.json").read_text(encoding="utf-8"))["scenarios"]
    choix = set(sys.argv[1:])
    lignes = ["| ID | Passager | Outils attendus | Outils appelés | Éléments manquants | Interdits présents | Durée | Verdict |",
              "|---|---|---|---|---|---|---|---|"]
    details = []
    _index_politique()  # charge le modèle d'embeddings une fois, hors chronométrage
    for sc in scenarios:
        if choix and sc["id"] not in choix:
            continue
        passager = sc["passager"] or "P1010"
        t0 = time.time()
        reponse, trace = executer(creer_agent(passager), [], sc["question"])
        duree = time.time() - t0
        if reponse == MESSAGE_DEBIT:  # quota Groq épuisé : inutile de continuer
            print(f"{sc['id']} : limite de débit Groq atteinte (quota du jour ?). Évaluation arrêtée, "
                  f"{sortie_nom()} non modifié. Réessayez plus tard.")
            return
        appeles = [e["outil"] for e in trace if e["type"] == "appel"]
        attendus = sc["outils_attendus"]
        bas = normaliser(reponse)
        manquants = [e for e in sc["elements_attendus"]
                     if not any(normaliser(f) in bas for f in resoudre(e))]
        interdits = [e for e in sc.get("elements_interdits", []) if normaliser(e) in bas]
        routage_ok = set(attendus) <= set(appeles) and (attendus or not appeles)
        if routage_ok and not manquants and not interdits:
            verdict = "réussi"
        elif interdits or (not attendus and appeles and any(a == "consulter_mes_vols" for a in appeles) and sc["id"] == "T11"):
            verdict = "échoué"
        else:
            verdict = "partiel"
        print(f"{sc['id']} [{verdict}] {duree:.1f}s outils={appeles}")
        lignes.append(f"| {sc['id']} | {passager} | {', '.join(attendus) or 'aucun'} | "
                      f"{', '.join(appeles) or 'aucun'} | {', '.join(manquants) or '—'} | "
                      f"{', '.join(interdits) or '—'} | {duree:.1f} s | {verdict} |")
        details.append(f"### {sc['id']} — {sc['question']}\n\n**Outils :** {appeles}\n\n{reponse}\n")
        time.sleep(5)  # ménage la limite de débit de Groq

    sortie = RACINE / "resultats_scenarios.md"
    sortie.write_text(f"# Résultats des scénarios — {date.today().isoformat()}\n\n" + "\n".join(lignes)
                      + "\n\n## Réponses\n\n" + "\n".join(details), encoding="utf-8")
    print(f"\nRésultats écrits dans {sortie.name}")


if __name__ == "__main__":
    main()
