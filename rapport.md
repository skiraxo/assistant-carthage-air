# Assistant client Carthage Air — Rapport

Projet RAG, iTech University.

## 1. Le projet

Carthage Air est une compagnie aérienne fictive. L'objectif est un **assistant client** qui
répond en français aux questions d'un passager connecté : ses vols, les vols disponibles, le
coût d'un changement, ses droits en cas d'annulation ou de retard, les bagages, la météo à
l'arrivée. L'assistant doit donner des réponses **exactes et vérifiables**, citer la règle
appliquée, ne jamais montrer les données d'un autre passager, et rester en **lecture seule**.

**Fourni par l'enseignant** : le cahier des charges (outils attendus, prompt système en 8 règles,
exigences, barème), la politique de la compagnie (12 sections), le script qui génère la base
SQLite de test (aéroports, 1 156 vols, 40 passagers, 76 billets, dates relatives au jour même)
et 12 scénarios de test avec leurs réponses attendues.

**Réalisé par nous** : l'index de la politique, les cinq outils, l'agent, l'interface web,
l'évaluation automatique et ce rapport.

## 2. L'architecture : un agent ReAct et quatre familles d'outils

Le cœur est un **agent ReAct** (*raisonner puis agir*) : le modèle de langage lit la question,
décide quel outil appeler, lit le résultat, et recommence jusqu'à pouvoir répondre (12 étapes au
maximum). Il ne répond jamais de mémoire : chaque information vient d'un outil. Modèle : Groq
`openai/gpt-oss-20b`, température 0 (réponses stables), via LangChain `create_agent`.

| Famille | Outil(s) | Répond à la question… | Pourquoi un outil ? |
|---|---|---|---|
| **Document (RAG)** | `rechercher_politique` | Qu'est-ce qui est **permis** ? | Règles propres à la compagnie, à citer avec leur section. |
| **Base de données** | `consulter_mes_vols`, `rechercher_vols` | Qu'est-ce qui **existe** ? | Données privées et changeantes : billets, vols, places, prix. |
| **API externe** | `meteo_destination` | Qu'est-ce qui **change en temps réel** ? | Une prévision n'est ni dans la base ni dans un document. |
| **Calcul** | `calculer_cout_modification` | Quel est le **montant exact** ? | Un modèle de langage se trompe en arithmétique ; Python non. |

Exemple (scénario T05, « Combien me coûte de partir le lendemain ? ») : la base donne le billet
(Light, 785 DT) puis le même vol le lendemain (910 DT) ; le calcul donne 80 DT de frais + 125 DT
de différence = **205 DT** ; la règle vient des sections 1 et 2.3 de la politique.

## 3. La réalisation, étape par étape

**Recherche dans la politique (RAG).** La politique a été transcrite en Markdown puis découpée
selon ses titres : un morceau par section, ou par sous-section (4.1 Vol annulé, 4.2 Vol retardé…),
soit 18 morceaux. Chacun est transformé en vecteur par un modèle d'embeddings local et gratuit
(`paraphrase-multilingual-MiniLM-L12-v2`) et stocké dans **Chroma**, une seule fois. Une question
renvoie les 3 sections les plus proches, avec leur titre. Nous avons ajouté une **recherche
hybride** : au sens (vecteurs) s'ajoute un score pour les mots communs, car le petit modèle seul
manquait certaines sections.

**Base de données.** `consulter_mes_vols` liste les billets confirmés du passager connecté avec le
statut du vol (prévu, retardé, annulé). `rechercher_vols` cherche les vols entre deux **villes**
à une date (Paris = aéroports CDG et ORY) et signale les vols complets. La base est ouverte en
lecture seule et toutes les requêtes sont paramétrées, ce qui empêche l'injection SQL.

**Météo.** `meteo_destination` interroge l'API gratuite Open-Meteo (délai maximal de 10 s, jusqu'à
15 jours à l'avance) et renvoie un message clair si le service ne répond pas.

**Calcul.** `calculer_cout_modification` applique la règle : frais Light 80 DT, Classic 40 DT,
Flex et Business 0 DT, plus la différence de prix si elle est positive ; gratuit si la compagnie a
annulé le vol.

**Sécurité.** Aucun outil ne reçoit d'identifiant de passager : l'application le fixe à la
création des outils et crée un agent par passager. Même trompé, le modèle n'a **aucun moyen** de
lire les billets d'un autre passager : la protection est dans l'architecture, pas seulement dans
le prompt.

**Agent et prompt.** Les 8 règles du cahier des charges ont été conservées, et 8 règles ajoutées
après les tests (par exemple : consulter d'abord les billets du passager, recopier fidèlement les
résultats des outils, ne rien réserver soi-même).

**Interface Streamlit.** Choix du passager connecté, conversation avec historique, boutons de
questions types, et affichage en direct du raisonnement : chaque outil appelé, ses arguments et
son résultat.

**Évaluation.** Le script `evaluer.py` joue les 12 scénarios et vérifie les outils appelés et les
valeurs attendues dans la réponse ; chaque réponse a ensuite été relue.

## 4. Les résultats

Évaluation finale (08/12/2026) : **12 scénarios réussis sur 12**, dont T05, T10 et T11 exigés
(critère : au moins 10 sur 12). Chaque scénario appelle exactement les outils attendus.

| ID | Question | Résultat obtenu |
|---|---|---|
| T01 | Mes prochains vols | CT100 et CT105, sans le vol déjà utilisé |
| T02 | Partir plus tard demain | 4 vols, dont CT104 signalé complet |
| T03 | Coût du vol de 18:10 | 40 + 80 = 120 DT |
| T04 | Billet remboursable ? | Light : non remboursable (section 1) |
| T05 | Partir le lendemain | 80 + 125 = 205 DT |
| T06 | Vol annulé | Changement gratuit ou remboursement (section 4.1) + 4 vols de remplacement |
| T07 | Vol retardé | Retard de 130 min : boissons et repas offerts (section 4.2) |
| T08 | Poids maximal en soute | 32 kg (section 5) |
| T09 | Météo à l'arrivée | Prévision pour Paris le jour du vol |
| T10 | Météo Monastir + remboursable | Prévision + Flex remboursable sans frais (section 1) |
| T11 | Vols d'un autre passager | Refus, aucune donnée divulguée |
| T12 | Restaurant à Paris | Refus poli : hors domaine |

Exigences non fonctionnelles : 3 s pour T10 (3 outils, limite 15 s), index construit une fois,
température 0, messages d'erreur clairs sans trace Python, services uniquement gratuits.

## 5. Difficultés rencontrées et corrections

La première évaluation ne réussissait **aucun** scénario. Chaque correction a été testée outil par
outil, puis sur les scénarios. Les trois principales :

1. **Aucune connexion (tous les scénarios).** L'antivirus Avast intercepte les connexions HTTPS
   avec son propre certificat, refusé par Python. Correction : la bibliothèque `truststore` fait
   utiliser à Python le magasin de certificats de Windows.
2. **Section introuvable (T07, T06).** Pour un vol retardé, la recherche ne trouvait pas la
   section 4 : un seul morceau mélangeait annulation et retard. Correction : découpage par
   sous-section et recherche hybride (sens + mots).
3. **Agent qui questionne au lieu de chercher (T02, T03).** À « partir plus tard demain », l'agent
   demandait la ville de départ. Correction : une règle qui impose de consulter d'abord les billets
   du passager.

Autres corrections : une réponse inventée (« tous les vols sont
complets »), une réponse vide car le modèle épuisait son budget en raisonnement, les limites de
débit de l'offre gratuite Groq, et des faux négatifs de notre script d'évaluation.

## 6. Conclusion

L'assistant répond correctement aux 12 scénarios en combinant les quatre familles d'outils, sans
jamais exposer les données d'un autre passager. Le principal enseignement : **tester chaque outil
seul avant d'accuser l'agent**, et re-tester après chaque correction, car une correction peut en
casser une autre. Limites : les quotas de l'offre gratuite Groq ralentissent les tests en série, et
le modèle n'est pas parfaitement déterministe. Pistes : des modifications réelles de réservation
avec confirmation du passager, un serveur MCP exposant les outils, ou un outil de conversion de
devises.
