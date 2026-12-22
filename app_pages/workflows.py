"""Agent control, KPI overview, and LinkedIn workflow launcher page."""

from __future__ import annotations

import streamlit as st

from ui.data import get_environment_status, get_lead_summary_counts
from ui.runtime import get_runtime_manager

runtime = get_runtime_manager()
env_status = get_environment_status()
rt_status = runtime.get_status()
counts = get_lead_summary_counts()
pending_approvals = st.session_state.get("cached_pending_approvals", [])
pending_count = len(pending_approvals)

st.caption(
    "Launch LinkedIn HR connection or outreach workflows, monitor background jobs, "
    "and jump straight into queued human-in-the-loop approvals."
)

# Setup readiness warnings
missing_items: list[str] = []
if not env_status["google_api_key_set"]:
    missing_items.append("`GOOGLE_API_KEY` is missing from `.env`.")
if not env_status["brochure_exists"]:
    missing_items.append(
        "`data/resumes/Srinath_University_Placement_Brochure.pdf` was not found."
    )
if not env_status["chroma_ready"]:
    missing_items.append(
        "ChromaDB knowledge base is not indexed yet (visit **Knowledge base** to ingest)."
    )
if not env_status["browser_profile_exists"]:
    missing_items.append(
        "LinkedIn browser session is not saved yet (`python -m app.browser.session`)."
    )

if missing_items:
    st.warning(
        "Setup items to verify before running outreach:\n"
        + "\n".join(f"- {item}" for item in missing_items),
        title="Environment setup notice",
        icon=":material/warning:",
    )

if pending_count > 0:
    with st.container(border=True):
        with st.container(horizontal=True, vertical_alignment="center"):
            st.markdown(
                f":orange-badge[:material/pending_actions: {pending_count} pending "
                f"approval{'s' if pending_count != 1 else ''}] "
                "Human review is required before the agent sends drafted replies or follow-ups."
            )
            if st.button(
                "Review approval queue",
                key="overview_open_approvals",
                type="primary",
                icon=":material/approval:",
            ):
                st.switch_page("app_pages/approvals.py")

# KPI summary row
with st.grid(4, gap="medium"):
    st.metric(
        "Total tracked leads",
        counts["total"],
        border=True,
        height="stretch",
    )
    st.metric(
        "Pending approvals",
        pending_count,
        delta="Needs review" if pending_count > 0 else "Clear",
        delta_color="off" if pending_count == 0 else "normal",
        border=True,
        height="stretch",
    )
    st.metric(
        "Awaiting HR reply",
        counts["awaiting_reply"],
        border=True,
        height="stretch",
    )
    st.metric(
        "Replied / follow-up sent",
        counts["replied"] + counts["followup_sent"],
        border=True,
        height="stretch",
    )

# Workflow launcher card
with st.card(
    "Launch workflow",
    icon=":material/rocket_launch:",
    caption="Preview the LLM-extracted search keywords and target count before starting.",
):
    workflow_choice = st.segmented_control(
        "Workflow type",
        ["Connection requests", "Initial placement outreach"],
        default="Connection requests",
        required=True,
        key="wf_choice",
        persist_state="session",
    )
    workflow_kind = (
        "connection" if workflow_choice == "Connection requests" else "discovery"
    )

    user_prompt = st.text_area(
        "LinkedIn search request",
        placeholder=(
            "Example: Find 10 HR recruiters and talent acquisition leads at IT "
            "companies in Bengaluru"
        ),
        key="wf_user_prompt",
        persist_state="session",
        height=90,
    )

    with st.container(horizontal=True, vertical_alignment="center"):
        preview_clicked = st.button(
            "Preview configuration",
            key="wf_preview_btn",
            icon=":material/preview:",
            disabled=not (user_prompt and user_prompt.strip()),
        )

        can_launch = (
            rt_status["runtime_running"]
            and rt_status["active_job"] is None
            and st.session_state.preview_config is not None
            and st.session_state.preview_workflow_kind == workflow_kind
        )
        launch_clicked = st.button(
            f"Start {workflow_choice.lower()}",
            key="wf_launch_btn",
            type="primary",
            icon=":material/play_arrow:",
            disabled=not can_launch,
        )

    if preview_clicked:
        try:
            with st.spinner("Extracting search keywords and target count with Gemini..."):
                cfg = runtime.preview_workflow_config(
                    workflow_kind,
                    user_prompt.strip(),
                )
            st.session_state.preview_config = cfg
            st.session_state.preview_workflow_kind = workflow_kind
            st.toast("Workflow configuration ready.", icon=":material/check_circle:")
        except Exception as exc:
            st.error(
                f"Failed to parse workflow request: {exc}",
                icon=":material/error:",
            )

    if (
        st.session_state.preview_config is not None
        and st.session_state.preview_workflow_kind == workflow_kind
    ):
        cfg = st.session_state.preview_config
        with st.container(border=True):
            st.caption("Parsed workflow configuration")
            c1, c2, c3 = st.columns(3)
            c1.metric("Search keywords", cfg.get("search_keywords", "-"))
            c2.metric("Target count", cfg.get("target_count", 10))
            c3.metric("Start page", cfg.get("search_page", 1))

            if not rt_status["runtime_running"]:
                st.info(
                    "Start the **Agent runtime** in the sidebar before launching this workflow.",
                    icon=":material/info:",
                )

    if launch_clicked:
        try:
            job = runtime.launch_workflow(
                workflow_kind,
                st.session_state.preview_config,
            )
            st.success(
                f"Started `{job.label}` in the background.",
                icon=":material/play_arrow:",
            )
            st.rerun()
        except Exception as exc:
            st.error(f"Could not start workflow: {exc}", icon=":material/error:")


# Live background job monitor & runtime logs
@st.fragment(run_every="2s" if rt_status["active_job"] is not None else None)
def render_job_monitor() -> None:
    status_now = runtime.get_status()
    active_job = status_now["active_job"]
    recent_jobs = status_now["recent_jobs"]

    with st.card(
        "Execution monitor & logs",
        icon=":material/terminal:",
        caption="Tracks active and recent workflow runs and heartbeat checks.",
    ):
        if active_job is not None:
            st.info(
                f"Running: **{active_job.label}** (started `{active_job.started_at}`)",
                title="Background task in progress",
                icon=":material/sync:",
            )
        elif recent_jobs:
            latest = recent_jobs[0]
            if latest.status == "completed":
                st.success(
                    f"Latest job completed: **{latest.label}**",
                    icon=":material/check_circle:",
                )
            elif latest.status == "failed":
                st.error(
                    f"Latest job failed: **{latest.label}** — {latest.error}",
                    icon=":material/error:",
                )
            if latest.result is not None:
                with st.expander("Latest job output", on_change="rerun"):
                    st.json(latest.result)
        else:
            st.caption("No workflow jobs have been run in this UI session yet.")

        if len(recent_jobs) > 1:
            history_exp = st.expander(
                f"Recent runs ({len(recent_jobs)})",
                on_change="rerun",
            )
            if history_exp.open:
                with history_exp:
                    for j in recent_jobs[:10]:
                        st.markdown(
                            f"- `{j.job_id}` · **{j.label}** · `{j.status}` "
                            f"(started `{j.started_at}`)"
                        )

        logs_exp = st.expander("Runtime logs", on_change="rerun")
        if logs_exp.open:
            with logs_exp:
                lines = runtime.get_logs(limit=100)
                st.code(
                    "\n".join(lines) if lines else "No log entries captured yet.",
                    language="text",
                )


render_job_monitor()
