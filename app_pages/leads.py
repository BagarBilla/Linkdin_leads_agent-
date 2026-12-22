"""Leads database explorer and LangGraph conversation inspector page."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from ui.data import load_all_leads_df
from ui.runtime import get_runtime_manager

runtime = get_runtime_manager()

st.caption(
    "Explore tracked HR contacts stored in `app/database/leads.db`, filter by lifecycle "
    "status, and select a row to inspect its LinkedIn conversation checkpoint."
)

df = load_all_leads_df()

if df.empty:
    st.info(
        "No leads recorded yet in `app/database/leads.db`. Run **Initial placement "
        "outreach** from the workflows page to start tracking leads.",
        icon=":material/info:",
    )
    st.stop()

# Filter toolbar
available_statuses = sorted(df["status"].dropna().astype(str).unique().tolist())

with st.container(horizontal=True, vertical_alignment="bottom"):
    search_query = st.text_input(
        "Search leads",
        type="search",
        placeholder="Filter by HR name or LinkedIn URL",
        key="leads_search_query",
    )
    selected_statuses = st.multiselect(
        "Filter by status",
        options=available_statuses,
        default=[],
        placeholder="All statuses",
        key="leads_status_filter",
    )
    if st.button("Refresh", key="leads_refresh_btn", icon=":material/refresh:"):
        st.rerun()

filtered = df.copy()
if search_query and search_query.strip():
    q = search_query.strip().lower()
    mask = filtered["hr_name"].fillna("").str.lower().str.contains(q, regex=False) | (
        filtered["profile_url"].fillna("").str.lower().str.contains(q, regex=False)
    )
    filtered = filtered[mask]

if selected_statuses:
    filtered = filtered[filtered["status"].isin(selected_statuses)]

# Format timestamp columns cleanly for display
display_df = filtered[
    [
        "hr_name",
        "status",
        "has_hr_replied",
        "initial_message_at",
        "followup_due_at",
        "followup_sent_at",
        "updated_at",
        "profile_url",
    ]
].copy()

for ts_col in ["initial_message_at", "followup_due_at", "followup_sent_at", "updated_at"]:
    display_df[ts_col] = pd.to_datetime(display_df[ts_col], errors="coerce", utc=True)

st.caption(f"Showing {len(display_df)} of {len(df)} leads. Select a row to inspect details.")

selection = st.dataframe(
    display_df,
    key="leads_table",
    hide_index=True,
    on_select="rerun",
    selection_mode="single-row",
    alt="Tracked LinkedIn HR leads with outreach status, reply flag, and timestamps",
    column_config={
        "hr_name": st.column_config.TextColumn("HR name", pinned=True),
        "status": st.column_config.TextColumn("Status"),
        "has_hr_replied": st.column_config.CheckboxColumn("HR replied"),
        "initial_message_at": st.column_config.DatetimeColumn(
            "Initial sent", format="MMM DD, HH:mm"
        ),
        "followup_due_at": st.column_config.DatetimeColumn(
            "Follow-up due", format="MMM DD, HH:mm"
        ),
        "followup_sent_at": st.column_config.DatetimeColumn(
            "Follow-up sent", format="MMM DD, HH:mm"
        ),
        "updated_at": st.column_config.DatetimeColumn("Updated", format="MMM DD, HH:mm"),
        "profile_url": st.column_config.LinkColumn("LinkedIn profile"),
    },
)

selected_rows = selection.selection.rows if selection and selection.selection else []
if selected_rows:
    row = filtered.iloc[selected_rows[0]]
    profile_url = str(row["profile_url"])
    hr_name = str(row["hr_name"] or "Unknown HR")

    with st.card(
        f"Lead details — {hr_name}",
        icon=":material/person_search:",
        caption=profile_url,
    ):
        col_meta, col_msg = st.columns([1, 2], gap="large")

        with col_meta:
            st.table(
                {
                    "Status": str(row["status"]),
                    "HR replied": "Yes" if row["has_hr_replied"] else "No",
                    "Created": str(row["created_at"] or "-"),
                    "Updated": str(row["updated_at"] or "-"),
                    "Initial sent": str(row["initial_message_at"] or "-"),
                    "Follow-up due": str(row["followup_due_at"] or "-"),
                    "Follow-up sent": str(row["followup_sent_at"] or "-"),
                },
                border="horizontal",
                alt="Selected lead metadata summary",
            )
            if row["error"]:
                st.error(str(row["error"]), title="Recorded error", icon=":material/error:")

        with col_msg:
            if row["initial_message"]:
                st.markdown("**Initial outreach message**")
                st.text_area(
                    "Initial outreach message",
                    value=str(row["initial_message"]),
                    disabled=True,
                    height=130,
                    label_visibility="collapsed",
                    key=f"lead_init_msg_{profile_url}",
                )

            st.markdown("**Checkpoint conversation history**")
            try:
                snap = runtime.get_thread_snapshot(profile_url)
            except Exception as exc:
                snap = {}
                st.warning(
                    f"Could not read checkpoint for this lead: {exc}",
                    icon=":material/warning:",
                )

            if snap and snap.get("has_interrupt"):
                st.badge(
                    "Paused for human approval",
                    icon=":material/pending_actions:",
                    color="orange",
                )

            history = (snap.get("values") or {}).get("conversation_history") or []
            if history:
                with st.container(height=240, border=True):
                    for msg in history:
                        is_hr = bool(msg.get("is_from_hr"))
                        sender = msg.get("sender") or ("HR" if is_hr else "You")
                        ts = msg.get("timestamp")
                        with st.chat_message("user" if is_hr else "assistant"):
                            st.caption(f"**{sender}**" + (f" · _{ts}_" if ts else ""))
                            st.write(msg.get("message", ""))
            else:
                st.caption("No LangGraph conversation history recorded for this thread yet.")
