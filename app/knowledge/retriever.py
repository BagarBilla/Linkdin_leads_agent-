
from app.knowledge.ingest import (
    CHROMA_PATH,
    COLLECTION_NAME,
    get_embeddings
)

from langchain_chroma import Chroma


def get_vector_store():

    return Chroma(
        collection_name=COLLECTION_NAME,
        embedding_function=get_embeddings(),
        persist_directory=str(CHROMA_PATH)
    )


def retrieve_context(
    query: str,
    k: int = 4
) -> str:

    if not query or not query.strip():
        raise ValueError("Search query cannot be empty.")

    vector_store = get_vector_store()

    # Find the most relevant document chunks
    results = vector_store.similarity_search(
        query=query,
        k=k
    )

    if not results:
        return "No relevant information found in the knowledge base."

    # Convert retrieved documents into usable context
    context_parts = []

    for index, document in enumerate(results, start=1):

        source = document.metadata.get("source", "Unknown")
        page = document.metadata.get("page", "Unknown")

        context_parts.append(
            f"""
            SOURCE {index}
            Document: {source}
            Page: {page}

            Content:
            {document.page_content}
            """
        )

    return "\n\n".join(context_parts)


if __name__ == "__main__":

    query = (
        "What academic programs, student specializations, "
        "and placement-related strengths does the institution offer?"
    )

    context = retrieve_context(query, k=4)

    print("\nRetrieved Knowledge:\n")
    print(context)
