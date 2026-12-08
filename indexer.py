"""Lot 1 — Découpe la politique par section et l'indexe dans Chroma.

Usage : uv run indexer.py
"""

import shutil
from pathlib import Path

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_text_splitters import MarkdownHeaderTextSplitter

RACINE = Path(__file__).resolve().parent
CHEMIN_POLITIQUE = RACINE / "data" / "politique_carthage_air.md"
CHEMIN_CHROMA = RACINE / "chroma_db"
COLLECTION = "politique_carthage_air"
MODELE_EMBEDDINGS = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"


def charger_embeddings() -> HuggingFaceEmbeddings:
    return HuggingFaceEmbeddings(model_name=MODELE_EMBEDDINGS)


def decouper_politique() -> list[Document]:
    """Un chunk par section (« ## 1. Familles tarifaires ») ou, quand elle en a, par
    sous-section (« ### 4.2 Vol retardé »). Chaque sous-section est précédée du titre de
    sa section parente pour garder le contexte.

    Pourquoi : avec un seul chunk pour toute la section 4, la question « mon vol est
    retardé, ai-je droit à quelque chose ? » ne remontait pas la section 4 (embedding
    dilué entre annulation et retard). Découper par sous-section corrige ce rappel."""
    texte = CHEMIN_POLITIQUE.read_text(encoding="utf-8")
    splitter = MarkdownHeaderTextSplitter(
        headers_to_split_on=[("#", "document"), ("##", "section"), ("###", "sous_section")],
        strip_headers=True,
    )
    chunks = []
    for doc in splitter.split_text(texte):
        section = doc.metadata.get("section")
        corps = doc.page_content.strip()
        if not section or not corps:  # introduction du document, ou titre de section seul
            continue
        sous = doc.metadata.get("sous_section")
        titre = sous or section  # « 4.2 Vol retardé » ou « 5. Bagages »
        entete = f"## {section}\n### {sous}" if sous else f"## {section}"
        doc.page_content = f"{entete}\n\n{corps}"
        doc.metadata["titre"] = titre
        doc.metadata["numero"] = titre.split(" ")[0].rstrip(".")  # « 4.2 » ou « 5 »
        chunks.append(doc)
    return chunks


def indexer() -> Chroma:
    if CHEMIN_CHROMA.exists():
        shutil.rmtree(CHEMIN_CHROMA)
    chunks = decouper_politique()
    store = Chroma.from_documents(
        chunks,
        embedding=charger_embeddings(),
        collection_name=COLLECTION,
        persist_directory=str(CHEMIN_CHROMA),
    )
    print(f"{len(chunks)} sections indexées dans {CHEMIN_CHROMA.name}/")
    return store


def ouvrir_index() -> Chroma:
    """Ouvre l'index existant (le construit s'il n'existe pas encore)."""
    if not CHEMIN_CHROMA.exists():
        return indexer()
    return Chroma(
        collection_name=COLLECTION,
        embedding_function=charger_embeddings(),
        persist_directory=str(CHEMIN_CHROMA),
    )


if __name__ == "__main__":
    store = indexer()
    for doc in store.similarity_search("poids valise soute", k=1):
        print("Test « poids valise soute » ->", doc.metadata["titre"])
