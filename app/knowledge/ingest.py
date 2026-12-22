
import os
from pathlib import Path

from dotenv import load_dotenv

from pypdf import PdfReader
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from langchain_chroma import Chroma


# --------------------------------------------------
# Configuration
# --------------------------------------------------

BASE_DIR = Path(__file__).resolve().parents[2]

load_dotenv(BASE_DIR / ".env")

SOURCE_DOCUMENT_PATH = (
    BASE_DIR
    / "data"
    / "resumes"
    / "Srinath_University_Placement_Brochure.pdf"
)

CHROMA_PATH = BASE_DIR / "data" / "chroma_db"

COLLECTION_NAME = "placement_knowledge"

EMBEDDING_MODEL = os.getenv(
    "EMBEDDING_MODEL",
    "models/gemini-embedding-001"
)


# --------------------------------------------------
# Embedding model
# --------------------------------------------------

def get_embeddings():

    return GoogleGenerativeAIEmbeddings(
        model=EMBEDDING_MODEL
    )


# --------------------------------------------------
# Document ingestion
# --------------------------------------------------

def ingest_resume():

    if not SOURCE_DOCUMENT_PATH.exists():
        raise FileNotFoundError(
            f"Document not found: {SOURCE_DOCUMENT_PATH}"
        )

    print("Loading placement brochure...")
    
    reader = PdfReader(str(SOURCE_DOCUMENT_PATH))
    
    documents = []
    
    for page_number, page in enumerate(reader.pages, start=1):
    
        text = page.extract_text() or ""
    
        if text.strip():
            documents.append(
                Document(
                    page_content=text,
                    metadata={
                        "source": SOURCE_DOCUMENT_PATH.name,
                        "page": page_number
                    }
                )
            )
            
    if not documents:
        raise ValueError("No text extracted from the PDF.")

    print(f"Loaded {len(documents)} pages.")

    # Split documents into smaller chunks
    text_splitter = RecursiveCharacterTextSplitter(
        chunk_size=800,
        chunk_overlap=120,
        add_start_index=True
    )

    chunks = text_splitter.split_documents(documents)

    if not chunks:
        raise ValueError("No text chunks generated.")

    # Add source and document-type metadata
    for chunk in chunks:
        chunk.metadata["source"] = SOURCE_DOCUMENT_PATH.name
        chunk.metadata["document_type"] = "placement_brochure"

    print(f"Generated {len(chunks)} chunks.")

    # Initialize ChromaDB
    vector_store = Chroma(
        collection_name=COLLECTION_NAME,
        embedding_function=get_embeddings(),
        persist_directory=str(CHROMA_PATH)
    )

    # Remove previous chunks from this same source.
    # This prevents duplicate records when re-ingesting.
    existing = vector_store.get(
        where={"source": SOURCE_DOCUMENT_PATH.name}
    )

    if existing["ids"]:
        vector_store.delete(ids=existing["ids"])
        print("Removed previous versions of this document.")

    # Generate stable IDs for the chunks
    ids = [
        f"srinath-brochure-{index}"
        for index in range(len(chunks))
    ]

    # Generate embeddings and store documents
    vector_store.add_documents(
        documents=chunks,
        ids=ids
    )

    print("Ingestion completed successfully.")
    print(f"Stored {len(chunks)} chunks in ChromaDB.")
    print(f"Database location: {CHROMA_PATH}")


if __name__ == "__main__":
    ingest_resume()
