"""Human-in-the-loop (HITL) stacked approval queue page."""

from __future__ import annotations

import hashlib

import streamlit as st

from ui.runtime import PendingApproval, get_runtime_manager

runtime = get_runtime_manager()
rt_status = runtime.get_status()


def _load_approvals() -> list[PendingApproval]:
    return runtime.list_pending_approvals()


def _select_approval(uid: str) -> None:
    st.session_state.selected_approval_uid = uid


st.caption(
    "Review every paused LangGraph human-approval interrupt stacked across active HR "
    "conversations. Approving or sending an edit resumes the thread and sends the "
    "message via LinkedIn; rejecting cancels sending for that draft."
)

if st.session_state.get("last_approval_feedback"):
    fb = st.session_state.pop("last_approval_feedback")
    level = fb.get("level", "success")
    msg = fb.get("message", "")
    if level == "info":
        st.info(msg, icon=":material/info:")
    elif level == "warning":
        st.warning(msg, icon=":material/warning:")
    else:
        st.success(msg, icon=":material/check_circle:")

with st.container(horizontal=True, vertical_alignment="center"):
    if st.button("Refresh queue", key="approvals_refresh", icon=":material/refresh:"):
        st.rerun()

try:
    pending_list = _load_approvals()
except Exception as exc:
    st.error(
        f"Failed to read pending approvals from checkpoints.db: {exc}",
        icon=":material/error:",
    )
    st.stop()

if not pending_list:
    with st.container(border=True):
        st.subheader("No approvals waiting", icon=":material/task_alt:")
        st.write(
            "All LangGraph HR lifecycle threads are clear. New approval requests appear "
            "here whenever the heartbeat detects an HR reply or a follow-up becomes due."
        )
        if rt_status["runtime_running"]:
            if st.button(
                "Run heartbeat check now",
                key="approvals_run_hb_empty",
                type="primary",
                icon=":material/favorite:",
                disabled=rt_status["active_job"] is not None,
            ):
                try:
                    runtime.trigger_heartbeat_once()
                    st.toast("Heartbeat check started.", icon=":material/favorite:")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not start heartbeat: {exc}", icon=":material/error:")
        else:
            st.caption(
                "Start the **Agent runtime** in the sidebar to run heartbeat checks."
            )
    st.stop()

# Ensure a valid selection exists in the stack
uids = [item.uid for item in pending_list]
if st.session_state.selected_approval_uid not in uids:
    st.session_state.selected_approval_uid = uids[0]

selected_idx = uids.index(st.session_state.selected_approval_uid)
current: PendingApproval = pending_list[selected_idx]

if not rt_status["runtime_running"]:
    st.warning(
        "The Agent runtime is currently stopped. You can inspect stacked drafts and "
        "**Reject** drafts right now, or start the **Agent runtime** in the sidebar "
        "to **Approve & send** or **Send edited message** through LinkedIn.",
        title="Runtime required for sending",
        icon=":material/warning:",
    )

stack_col, detail_col = st.columns([1, 2], gap="large")

with stack_col:
    with st.card(
        f"Approval stack ({len(pending_list)})",
        icon=":material/layers:",
        caption="Select any paused conversation to review.",
    ):
        for idx, item in enumerate(pending_list, start=1):
            is_selected = item.uid == current.uid
            type_label = "Follow-up" if item.pending_message_type == "followup" else "Reply"
            btn_label = f"#{idx} · {item.hr_name} ({type_label})"
            st.button(
                btn_label,
                key=f"stack_item_{item.uid}",
                type="primary" if is_selected else "secondary",
                on_click=_select_approval,
                args=(item.uid,),
                width="stretch",
            )
            snippet_source = item.latest_hr_message or item.drafted_reply
            snippet = (
                (snippet_source[:75] + "...")
                if len(snippet_source) > 75
                else snippet_source
            )
            st.caption(f"{item.status or 'PENDING'} · {snippet}")

with detail_col:
    is_followup = current.pending_message_type == "followup"
    type_badge = (
        ":violet-badge[:material/forward_to_inbox: Follow-up draft]"
        if is_followup
        else ":blue-badge[:material/reply: Reply draft]"
    )

    with st.container(border=True):
        with st.container(horizontal=True, vertical_alignment="center"):
            st.subheader(current.hr_name, anchor=False)
            st.markdown(type_badge)
            st.link_button(
                "LinkedIn profile",
                current.profile_url,
                icon=":material/open_in_new:",
                size="small",
            )

        st.caption(
            f"Item {selected_idx + 1} of {len(pending_list)} · "
            f"Thread status: `{current.status or 'UNKNOWN'}` · "
            f"{current.interrupt_message}"
        )

        # Stack navigation controls
        with st.container(horizontal=True):
            prev_uid = uids[selected_idx - 1] if selected_idx > 0 else None
            next_uid = uids[selected_idx + 1] if selected_idx + 1 < len(uids) else None
            st.button(
                "Previous",
                key="approval_prev_btn",
                icon=":material/arrow_back:",
                disabled=prev_uid is None,
                on_click=_select_approval,
                args=(prev_uid,) if prev_uid else (current.uid,),
            )
            st.button(
                "Next",
                key="approval_next_btn",
                icon=":material/arrow_forward:",
                disabled=next_uid is None,
                on_click=_select_approval,
                args=(next_uid,) if next_uid else (current.uid,),
            )

        # Conversation context
        st.markdown("**Conversation history**")
        if current.conversation_history:
            with st.container(height=260, border=True):
                for msg in current.conversation_history:
                    is_hr = bool(msg.get("is_from_hr"))
                    role = "user" if is_hr else "assistant"
                    sender = msg.get("sender") or ("HR" if is_hr else "You")
                    ts = msg.get("timestamp")
                    header = f"**{sender}**" + (f" · _{ts}_" if ts else "")
                    with st.chat_message(role):
                        st.caption(header)
                        st.write(msg.get("message", ""))
        else:
            st.caption("No prior conversation messages stored in checkpoint.")

        if current.latest_hr_message:
            st.info(
                current.latest_hr_message,
                title="Latest HR message triggering this draft",
                icon=":material/mark_chat_unread:",
            )

        # Draft review & edit area
        draft_sig = hashlib.sha1(current.drafted_reply.encode("utf-8")).hexdigest()[:8]
        editor_key = f"approval_draft_text_{current.uid}_{draft_sig}"
        st.session_state.setdefault(editor_key, current.drafted_reply)

        def _reset_draft(key: str = editor_key, original: str = current.drafted_reply) -> None:
            st.session_state[key] = original

        edited_text = st.text_area(
            "Message to send on LinkedIn",
            key=editor_key,
            height=170,
            help="Send as-is to approve, or edit the text directly before sending.",
        )

        is_modified = edited_text.strip() != current.drafted_reply.strip()
        word_count = len(edited_text.split()) if edited_text.strip() else 0
        mode_note = (
            "Modified from AI draft — submitting will use `edit`."
            if is_modified
            else "Matches AI draft — submitting will use `approve`."
        )
        st.caption(f"{word_count} words · {len(edited_text)} characters · {mode_note}")

        with st.container(horizontal=True, vertical_alignment="center"):
            send_label = "Save edit & send" if is_modified else "Approve & send"
            send_clicked = st.button(
                send_label,
                key=f"approval_send_btn_{current.uid}",
                type="primary",
                icon=":material/send:",
                disabled=(not rt_status["runtime_running"]) or (not edited_text.strip()),
            )
            reject_clicked = st.button(
                "Reject draft",
                key=f"approval_reject_btn_{current.uid}",
                icon=":material/close:",
            )
            st.button(
                "Reset to AI draft",
                key=f"approval_reset_btn_{current.uid}",
                type="tertiary",
                icon=":material/restart_alt:",
                disabled=not is_modified,
                on_click=_reset_draft,
            )

        if send_clicked:
            action = "edit" if is_modified else "approve"
            try:
                with st.spinner("Resuming LangGraph and sending message on LinkedIn..."):
                    res = runtime.submit_approval_decision(
                        thread_id=current.thread_id,
                        action=action,
                        edited_reply=edited_text if is_modified else None,
                        interrupt_id=current.interrupt_id,
                        multi_interrupt_thread=current.multi_interrupt_thread,
                    )
                if res.get("still_interrupted"):
                    st.session_state.last_approval_feedback = {
                        "level": "info",
                        "message": (
                            f"Before sending to {current.hr_name}, a new HR reply was "
                            "detected. A fresh reply draft is now ready for review."
                        ),
                    }
                else:
                    # Advance to next remaining item in the stack if possible
                    remaining = [u for u in uids if u != current.uid]
                    st.session_state.selected_approval_uid = (
                        remaining[min(selected_idx, len(remaining) - 1)]
                        if remaining
                        else None
                    )
                    st.session_state.last_approval_feedback = {
                        "level": "success",
                        "message": (
                            f"Message {'edited & ' if is_modified else ''}sent to "
                            f"{current.hr_name}."
                        ),
                    }
                st.rerun()
            except Exception as exc:
                st.error(
                    f"Failed to send approved message: {exc}",
                    icon=":material/error:",
                )

        if reject_clicked:
            try:
                with st.spinner("Recording rejection in LangGraph checkpoint..."):
                    runtime.submit_approval_decision(
                        thread_id=current.thread_id,
                        action="reject",
                        interrupt_id=current.interrupt_id,
                        multi_interrupt_thread=current.multi_interrupt_thread,
                    )
                remaining = [u for u in uids if u != current.uid]
                st.session_state.selected_approval_uid = (
                    remaining[min(selected_idx, len(remaining) - 1)]
                    if remaining
                    else None
                )
                st.session_state.last_approval_feedback = {
                    "level": "warning",
                    "message": f"Rejected drafted message for {current.hr_name}.",
                }
                st.rerun()
            except Exception as exc:
                st.error(f"Failed to reject draft: {exc}", icon=":material/error:")
