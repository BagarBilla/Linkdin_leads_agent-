"""Main Streamlit entrypoint for the LinkedIn Leads Agent UI."""

from __future__ import annotations

import streamlit as st

from ui.data import get_environment_status
from ui.runtime import get_runtime_manager

st.set_page_config(
    page_icon=":material/hub:",
    layout="wide",
)

# Initialize shared session-level UI state
if "preview_config" not in st.session_state:
    st.session_state.preview_config = None
if "preview_workflow_kind" not in st.session_state:
    st.session_state.preview_workflow_kind = None
if "selected_approval_uid" not in st.session_state:
    st.session_state.selected_approval_uid = None
if "last_approval_feedback" not in st.session_state:
    st.session_state.last_approval_feedback = None

runtime = get_runtime_manager()
env_status = get_environment_status()
rt_status = runtime.get_status()

# Count pending approvals safely for sidebar indicator
try:
    pending_approvals = runtime.list_pending_approvals()
    pending_count = len(pending_approvals)
except Exception:
    pending_approvals = []
    pending_count = 0

st.session_state["cached_pending_approvals"] = pending_approvals

pages = [
    st.Page(
        "app_pages/workflows.py",
        title="Agent control & workflows",
        icon=":material/play_circle:",
        default=True,
        help=(
            "Start or stop the browser runtime, monitor KPIs, and launch LinkedIn "
            "connection request or initial placement outreach workflows."
        ),
    ),
    st.Page(
        "app_pages/approvals.py",
        title="Approval queue",
        icon=":material/approval:",
        help=(
            "Review, edit, approve, or reject stacked human-in-the-loop LinkedIn "
            "replies and follow-up drafts paused in LangGraph."
        ),
    ),
    st.Page(
        "app_pages/leads.py",
        title="Leads & pipeline",
        icon=":material/group:",
        help=(
            "Search and filter tracked HR leads from SQLite, inspect outreach "
            "statuses, and view saved LinkedIn conversation histories."
        ),
    ),
    st.Page(
        "app_pages/knowledge.py",
        title="Knowledge base",
        icon=":material/menu_book:",
        help=(
            "Inspect the placement brochure and ChromaDB vector store, re-ingest "
            "the PDF, and test RAG context retrieval."
        ),
    ),
]

page = st.navigation(pages, position="sidebar")

with st.sidebar:
    st.subheader("Agent runtime", icon=":material/memory:")

    if rt_status["runtime_running"]:
        st.badge("Runtime active", icon=":material/check_circle:", color="green")
    else:
        st.badge("Runtime stopped", icon=":material/pause_circle:", color="gray")

    if pending_count > 0:
        st.badge(
            f"{pending_count} approval{'s' if pending_count != 1 else ''} waiting",
            icon=":material/pending_actions:",
            color="orange",
        )
    else:
        st.badge("0 pending approvals", icon=":material/task_alt:", color="blue")

    enable_heartbeat = st.toggle(
        "Auto-heartbeat scheduler",
        value=True,
        key="sidebar_enable_heartbeat",
        disabled=rt_status["runtime_running"],
        help="Automatically check active leads for replies and due follow-ups.",
    )
    heartbeat_hours = st.number_input(
        "Heartbeat interval (hours)",
        min_value=0.5,
        max_value=24.0,
        value=4.0,
        step=0.5,
        key="sidebar_heartbeat_hours",
        disabled=rt_status["runtime_running"],
    )

    if not rt_status["runtime_running"]:
        if st.button(
            "Start runtime",
            key="sidebar_start_runtime",
            type="primary",
            icon=":material/power_settings_new:",
            width="stretch",
        ):
            try:
                with st.spinner("Starting Playwright browser & LangGraph workflows..."):
                    runtime.start_runtime(
                        enable_heartbeat=enable_heartbeat,
                        heartbeat_interval_hours=float(heartbeat_hours),
                    )
                st.toast("Agent runtime started.", icon=":material/check_circle:")
                st.rerun()
            except Exception as exc:
                st.error(f"Failed to start runtime: {exc}", icon=":material/error:")
    else:
        with st.container(horizontal=True):
            if st.button(
                "Run heartbeat",
                key="sidebar_run_heartbeat",
                icon=":material/favorite:",
                disabled=rt_status["active_job"] is not None,
                width="stretch",
            ):
                try:
                    runtime.trigger_heartbeat_once()
                    st.toast("Heartbeat check started.", icon=":material/favorite:")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not start heartbeat: {exc}", icon=":material/error:")

            if st.button(
                "Stop",
                key="sidebar_stop_runtime",
                icon=":material/stop_circle:",
                width="stretch",
            ):
                try:
                    with st.spinner("Shutting down runtime cleanly..."):
                        runtime.stop_runtime()
                    st.toast("Agent runtime stopped.", icon=":material/stop_circle:")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Failed to stop runtime: {exc}", icon=":material/error:")

    st.caption("Environment checks")
    st.markdown(
        f"- Gemini API key: {'Configured' if env_status['google_api_key_set'] else 'Missing'}\n"
        f"- LinkedIn profile: {'Saved' if env_status['browser_profile_exists'] else 'Not initialized'}\n"
        f"- Brochure PDF: {'Found' if env_status['brochure_exists'] else 'Missing'}\n"
        f"- Vector store: {'Indexed' if env_status['chroma_ready'] else 'Not indexed'}"
    )

st.title(page.title, icon=page.icon, anchor=False)
page.run()
