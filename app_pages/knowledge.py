"""Knowledge base management and RAG retrieval testing page."""

from __future__ import annotations

import streamlit as st

from app.knowledge.ingest import SOURCE_DOCUMENT_PATH, ingest_resume
from app.knowledge.retriever import retrieve_context
from ui.data import get_chroma_collection_stats, get_environment_status

env_status = get_environment_status()
kb_stats = get_chroma_collection_stats()

st.caption(
    "Inspect the placement brochure PDF and ChromaDB vector store used to personalize "
    "initial outreach, replies, and follow-up drafts."
)

brochure_size_kb = (
    round(SOURCE_DOCUMENT_PATH.stat().st_size / 1024, 1)
    if SOURCE_DOCUMENT_PATH.is_file()
    else 0.0
)

with st.grid(3, gap="medium"):
    st.metric(
        "Brochure PDF",
        "Present" if env_status["brochure_exists"] else "Missing",
        delta=f"{brochure_size_kb} KB" if brochure_size_kb else None,
        delta_color="off",
        border=True,
        height="stretch",
    )
    st.metric(
        "Indexed chunks",
        kb_stats.get("chunk_count", 0),
        border=True,
        height="stretch",
    )
    st.metric(
        "Gemini API key",
        "Configured" if env_status["google_api_key_set"] else "Missing",
        border=True,
        height="stretch",
    )

if kb_stats.get("error"):
    st.warning(
        f"Could not inspect ChromaDB collection: {kb_stats['error']}",
        icon=":material/warning:",
    )

with st.card(
    "Placement brochure & ingestion",
    icon=":material/upload_file:",
    caption=str(SOURCE_DOCUMENT_PATH),
):
    sources = kb_stats.get("sources") or []
    st.markdown(
        "**Indexed sources:** "
        + (", ".join(f"`{s}`" for s in sources) if sources else "_None_")
    )

    if st.button(
        "Re-ingest placement brochure into ChromaDB",
        key="kb_ingest_btn",
        type="primary",
        icon=":material/sync:",
        disabled=not (env_status["brochure_exists"] and env_status["google_api_key_set"]),
    ):
        try:
            with st.spinner("Extracting PDF pages and generating Gemini embeddings..."):
                ingest_resume()
            st.success(
                "Placement brochure ingested into ChromaDB successfully.",
                icon=":material/check_circle:",
            )
            st.rerun()
        except Exception as exc:
            st.error(f"Ingestion failed: {exc}", icon=":material/error:")

with st.card(
    "Test knowledge retrieval",
    icon=":material/search:",
    caption="Run a semantic similarity query against ChromaDB (`retrieve_context`).",
):
    with st.form("kb_query_form", border=False):
        query = st.text_input(
            "Retrieval query",
            value=(
                "What academic programs, student specializations, and placement "
                "strengths does Srinath University offer?"
            ),
            key="kb_query_input",
        )
        k_val = st.slider("Top-K chunks", min_value=1, max_value=8, value=4, key="kb_k")
        submitted = st.form_submit_button(
            "Search knowledge base",
            icon=":material/search:",
            disabled=not env_status["google_api_key_set"],
        )

    if submitted:
        if not query.strip():
            st.warning("Enter a search query first.", icon=":material/warning:")
        else:
            try:
                with st.spinner("Querying ChromaDB..."):
                    result_text = retrieve_context(query=query.strip(), k=k_val)
                st.code(result_text, language="text")
            except Exception as exc:
                st.error(f"Retrieval failed: {exc}", icon=":material/error:")
