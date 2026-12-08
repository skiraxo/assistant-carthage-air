"""Lots 2 et 3 — Les cinq outils en lecture seule de l'assistant Carthage Air.

Le passager connecté n'est JAMAIS un paramètre d'outil : `creer_outils(passager_id)`
fabrique les outils avec l'identifiant fixé par l'application (ENF-01).
"""

import json
from contextlib import closing
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

from langchain_core.tools import tool

try:  # utilise le magasin de certificats du système (antivirus qui inspecte HTTPS, proxy…)
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass

RACINE = Path(__file__).resolve().parent
CHEMIN_BASE = RACINE / "data" / "carthage_air.sqlite"

FRAIS_MODIFICATION = {"light": 80, "classic": 40, "flex": 0, "business": 0}

# Coordonnées des villes desservies (évite un appel de géocodage).
COORDONNEES = {
    "tunis": (36.8065, 10.1815), "djerba": (33.8076, 10.8451),
    "monastir": (35.7643, 10.8113), "sfax": (34.7406, 10.7603),
    "enfidha": (36.1333, 10.3833), "tozeur": (33.9197, 8.1335),
    "paris": (48.8566, 2.3522), "lyon": (45.7640, 4.8357),
    "marseille": (43.2965, 5.3698), "rome": (41.9028, 12.4964),
    "istanbul": (41.0082, 28.9784),
}


# ---------------------------------------------------------------------------
# Accès à la base (lecture seule, requêtes paramétrées)
# ---------------------------------------------------------------------------
def _requete(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    uri = f"{CHEMIN_BASE.as_uri()}?mode=ro"
    # closing() ferme vraiment la connexion (« with sqlite3.connect » ne fait que valider) :
    # sinon, sous Windows, le fichier reste verrouillé et ne peut pas être remplacé.
    with closing(sqlite3.connect(uri, uri=True)) as con:
        con.row_factory = sqlite3.Row
        return con.execute(sql, params).fetchall()


def assurer_base_du_jour() -> bool:
    """Régénère la base si elle manque ou date d'un autre jour (sur un serveur, personne ne
    lance generer_base.py chaque matin). Renvoie True si la base a été régénérée."""
    aujourd_hui = date.today().isoformat()
    try:
        if _requete("SELECT valeur FROM meta WHERE cle = 'date_generation'")[0][0] == aujourd_hui:
            return False
    except (sqlite3.Error, IndexError):
        pass  # base absente ou incomplète
    import importlib.util
    import os
    spec = importlib.util.spec_from_file_location("generer_base", RACINE / "data" / "generer_base.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    temporaire = CHEMIN_BASE.with_name("carthage_air.tmp.sqlite")
    module.generer(temporaire)  # écrit à côté puis remplace : jamais de base à moitié écrite
    os.replace(temporaire, CHEMIN_BASE)
    return True


@lru_cache(maxsize=1)
def _index_politique():
    from indexer import ouvrir_index  # import tardif : chargement du modèle
    return ouvrir_index()


# ---------------------------------------------------------------------------
# Fonctions métier (testables sans LLM)
# ---------------------------------------------------------------------------
MOTS_VIDES = {"le", "la", "les", "un", "une", "des", "du", "de", "d", "l", "et", "ou", "a", "au",
              "aux", "en", "est", "il", "elle", "je", "j", "me", "m", "mon", "ma", "mes", "ai",
              "on", "que", "qu", "quoi", "quel", "quelle", "quels", "pour", "par", "sur", "dans",
              "pas", "ne", "se", "ce", "cette", "droit", "chose", "puis", "faire", "vol", "vols",
              "billet", "billets", "dit", "etait", "avec", "sans", "plus", "tout"}


def _racines(texte: str) -> set[str]:
    """Mots sans accents, tronqués à 5 lettres (« annulé » et « annulation » -> « annul »)."""
    import re
    import unicodedata
    sans_accents = unicodedata.normalize("NFD", texte.lower()).encode("ascii", "ignore").decode()
    return {m[:5] for m in re.findall(r"[a-z0-9]+", sans_accents) if m not in MOTS_VIDES}


def rechercher_politique_impl(question: str, k: int = 3) -> str:
    """Recherche hybride : score sémantique (rang Chroma, à la manière de Reciprocal Rank
    Fusion) + score lexical (mots communs avec le titre, comptés double, et avec le texte).
    Le modèle d'embeddings seul ratait la section 4.2 pour « Mon vol est retardé, ai-je
    droit à quelque chose ? », et la 4.1 pour la requête « annulation »."""
    try:
        index = _index_politique()
        semantique = index.similarity_search(question, k=50)
    except Exception as e:
        return f"Erreur lors de la recherche dans la politique : {e}"
    q = _racines(question)

    def score_lexical(d):
        titre = _racines(d.metadata.get("titre", ""))
        return 2 * len(q & titre) + len(q & _racines(d.page_content))

    # Un rang de fusion ne distingue pas « mot dans le titre » de « mot cité une fois dans le
    # texte » : on ajoute donc le score lexical lui-même. 0,005 par point équivaut à peu près
    # à remonter de 5 à 10 places dans le classement sémantique.
    score = {id(d): 1 / (60 + rang) + 0.005 * score_lexical(d) for rang, d in enumerate(semantique)}
    docs = sorted(semantique, key=lambda d: score[id(d)], reverse=True)[:k]
    if not docs:
        return "Aucune section de la politique ne correspond à cette question."
    return "\n\n---\n\n".join(
        f"[Section {d.metadata.get('titre') or d.metadata.get('section', '?')}]\n{d.page_content}"
        for d in docs
    )


def consulter_mes_vols_impl(passager_id: str) -> str:
    try:
        lignes = _requete(
            """SELECT v.numero, v.date_depart, v.heure_depart, v.heure_arrivee,
                      o.ville AS ville_o, v.origine, d.ville AS ville_d, v.destination,
                      v.statut, v.retard_minutes, b.famille, b.siege, b.prix_paye
               FROM billets b
               JOIN vols v ON v.id = b.vol_id
               JOIN aeroports o ON o.code = v.origine
               JOIN aeroports d ON d.code = v.destination
               WHERE b.passager_id = ? AND b.statut = 'confirmé'
               ORDER BY v.date_depart, v.heure_depart""",
            (passager_id,),
        )
    except sqlite3.Error as e:
        return f"Erreur d'accès à la base : {e}"
    if not lignes:
        return "Aucun billet confirmé pour ce passager."
    sorties = []
    for r in lignes:
        statut = r["statut"]
        if statut == "retardé":
            statut += f" de {r['retard_minutes']} min"
        sorties.append(
            f"{r['numero']} {r['ville_o']} ({r['origine']}) -> {r['ville_d']} ({r['destination']}) "
            f"le {r['date_depart']} {r['heure_depart']}-{r['heure_arrivee']} | statut du vol : {statut} "
            f"| famille {r['famille']} | siège {r['siege']} | prix payé {r['prix_paye']:g} DT"
        )
        # Indication pour l'agent : sans elle, il oubliait souvent les vols de remplacement (T06).
        if r["statut"] == "annulé":
            sorties.append(
                f"  -> Vol annulé par la compagnie : consulter la politique sur les vols annulés et "
                f"proposer les vols de remplacement (rechercher_vols {r['ville_o']} -> {r['ville_d']} "
                f"le {r['date_depart']}).")
        elif r["statut"] == "retardé":
            sorties.append("  -> Vol retardé : consulter la politique sur les retards.")
    return "\n".join(sorties)


def rechercher_vols_impl(ville_depart: str, ville_arrivee: str, date_vol: str) -> str:
    try:
        datetime.strptime(date_vol, "%Y-%m-%d")
    except ValueError:
        return "Date invalide : utilisez le format AAAA-MM-JJ."
    try:
        lignes = _requete(
            """SELECT v.numero, v.heure_depart, v.heure_arrivee, v.origine, v.destination,
                      v.statut, v.retard_minutes, v.places_restantes,
                      v.prix_light, v.prix_classic, v.prix_flex, v.prix_business
               FROM vols v
               JOIN aeroports o ON o.code = v.origine
               JOIN aeroports d ON d.code = v.destination
               WHERE lower(o.ville) = lower(?) AND lower(d.ville) = lower(?)
                 AND v.date_depart = ?
               ORDER BY v.heure_depart""",
            (ville_depart.strip(), ville_arrivee.strip(), date_vol),
        )
    except sqlite3.Error as e:
        return f"Erreur d'accès à la base : {e}"
    if not lignes:
        return f"Aucun vol {ville_depart} -> {ville_arrivee} le {date_vol}."
    sorties = [f"Vols {ville_depart} -> {ville_arrivee} le {date_vol} :"]
    for r in lignes:
        statut = r["statut"]
        if statut == "retardé":
            statut += f" de {r['retard_minutes']} min"
        places = "COMPLET" if r["places_restantes"] == 0 else f"{r['places_restantes']} places"
        sorties.append(
            f"{r['numero']} {r['heure_depart']} ({r['origine']}) -> {r['heure_arrivee']} ({r['destination']}) "
            f"| {statut} | {places} | Light {r['prix_light']:g} / Classic {r['prix_classic']:g} / "
            f"Flex {r['prix_flex']:g} / Business {r['prix_business']:g} DT"
        )
    return "\n".join(sorties)


def meteo_destination_impl(ville: str, date_meteo: str) -> str:
    try:
        jour = datetime.strptime(date_meteo, "%Y-%m-%d").date()
    except ValueError:
        return "Date invalide : utilisez le format AAAA-MM-JJ."
    ecart = (jour - date.today()).days
    if ecart < 0 or ecart > 15:
        return "La météo n'est disponible que pour aujourd'hui et les 15 prochains jours."
    try:
        coords = COORDONNEES.get(ville.strip().lower())
        if coords is None:  # ville non desservie : géocodage Open-Meteo
            url = "https://geocoding-api.open-meteo.com/v1/search?" + urllib.parse.urlencode(
                {"name": ville, "count": 1, "language": "fr"})
            with urllib.request.urlopen(url, timeout=10) as rep:
                res = json.load(rep).get("results")
            if not res:
                return f"Ville inconnue : {ville}."
            coords = (res[0]["latitude"], res[0]["longitude"])
        url = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode({
            "latitude": coords[0], "longitude": coords[1],
            "daily": "temperature_2m_min,temperature_2m_max,precipitation_probability_max",
            "timezone": "auto", "start_date": date_meteo, "end_date": date_meteo,
        })
        with urllib.request.urlopen(url, timeout=10) as rep:
            d = json.load(rep)["daily"]
        tmin, tmax = d["temperature_2m_min"][0], d["temperature_2m_max"][0]
        pluie = d["precipitation_probability_max"][0]
        return (f"Météo prévue à {ville} le {date_meteo} : min {tmin} °C, max {tmax} °C, "
                f"risque de pluie {pluie if pluie is not None else '?'} %.")
    except (urllib.error.URLError, TimeoutError):
        return "Le service météo ne répond pas pour le moment (délai de 10 s dépassé ou pas d'accès Internet)."
    except Exception as e:
        return f"Impossible d'obtenir la météo : {e}"


def calculer_cout_modification_impl(famille: str, prix_paye: float, nouveau_prix: float,
                                    vol_annule_par_compagnie: bool = False) -> str:
    cle = famille.strip().lower()
    if cle not in FRAIS_MODIFICATION:
        return f"Famille tarifaire inconnue : « {famille} ». Familles valides : Light, Classic, Flex, Business."
    if vol_annule_par_compagnie:
        return ("Vol annulé par la compagnie : changement gratuit (section 4.1). "
                "Frais : 0 DT ; différence tarifaire : 0 DT ; total à payer : 0 DT.")
    frais = FRAIS_MODIFICATION[cle]
    difference = max(0.0, float(nouveau_prix) - float(prix_paye))
    total = frais + difference
    return (f"Frais de modification {famille.strip().capitalize()} : {frais:g} DT ; "
            f"différence tarifaire : {difference:g} DT ({float(nouveau_prix):g} - {float(prix_paye):g}, "
            f"0 si négative) ; total à payer : {total:g} DT. Sources : sections 1 et 2.3.")


# ---------------------------------------------------------------------------
# Outils LangChain
# ---------------------------------------------------------------------------
def creer_outils(passager_id: str) -> list:
    """Construit les 5 outils ; seul consulter_mes_vols dépend du passager, fixé ici."""

    @tool
    def rechercher_politique(question: str) -> str:
        """Cherche dans la politique de Carthage Air (conditions de transport) les 3 sections
        les plus pertinentes : familles tarifaires, modification, remboursement, annulation,
        retards, bagages, enregistrement, enfants, animaux, fidélité... Renvoie le texte avec
        le titre de chaque section, à citer dans la réponse."""
        return rechercher_politique_impl(question)

    @tool
    def consulter_mes_vols() -> str:
        """Liste les billets confirmés du passager connecté : numéro de vol, trajet, date,
        heures, statut du vol (prévu, retardé, annulé), retard, famille tarifaire, siège et
        prix payé. Ne prend aucun paramètre."""
        return consulter_mes_vols_impl(passager_id)

    @tool
    def rechercher_vols(ville_depart: str, ville_arrivee: str, date: str) -> str:
        """Recherche les vols entre deux villes (ex. 'Tunis', 'Paris') à une date au format
        AAAA-MM-JJ. Renvoie pour chaque vol : heure, aéroports, statut, places restantes
        (COMPLET si 0) et prix actuels Light, Classic, Flex et Business en DT."""
        return rechercher_vols_impl(ville_depart, ville_arrivee, date)

    @tool
    def meteo_destination(ville: str, date: str) -> str:
        """Donne la météo prévue (températures min/max, risque de pluie) dans une ville
        à une date au format AAAA-MM-JJ, au plus 15 jours à l'avance (API Open-Meteo)."""
        return meteo_destination_impl(ville, date)

    @tool
    def calculer_cout_modification(famille: str, prix_paye: float, nouveau_prix: float,
                                   vol_annule_par_compagnie: bool = False) -> str:
        """Calcule le coût exact d'un changement de vol : frais selon la famille tarifaire
        (Light, Classic, Flex, Business) + différence tarifaire si le nouveau vol est plus cher.
        prix_paye = prix payé pour le billet actuel ; nouveau_prix = prix actuel du nouveau vol
        dans la même famille. Si le vol a été annulé par la compagnie, le changement est gratuit."""
        return calculer_cout_modification_impl(famille, prix_paye, nouveau_prix,
                                               vol_annule_par_compagnie)

    return [consulter_mes_vols, rechercher_vols, rechercher_politique,
            meteo_destination, calculer_cout_modification]


def lister_passagers() -> list[tuple[str, str]]:
    """Pour la barre latérale de l'interface : (id, « Prénom Nom »)."""
    return [(r["id"], f"{r['prenom']} {r['nom']}")
            for r in _requete("SELECT id, prenom, nom FROM passagers ORDER BY id")]
