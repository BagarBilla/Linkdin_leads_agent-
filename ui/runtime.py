"""Background asyncio runtime manager bridging Streamlit and the LangGraph/Playwright agent."""

from __future__ import annotations

import asyncio
import logging
import sys
import threading
from collections import deque
from concurrent.futures import Future
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import streamlit as st
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from app.browser.queue import BrowserQueue
from app.database.leads import get_active_leads, get_lead, init_db
from app.graph.nodes import (
    create_connection_initial_state,
    create_initial_state,
)
from app.graph.workflow import (
    build_connection_graph,
    build_discovery_graph,
    build_hr_lifecycle_graph,
)
from app.scheduler.heartbeat import heartbeat_loop, run_heartbeat_once

BASE_DIR = Path(__file__).resolve().parents[1]
CHECKPOINTS_DB = str(BASE_DIR / "checkpoints.db")


@dataclass
class PendingApproval:
    """Represents one paused human-in-the-loop approval interrupt."""

    uid: str
    thread_id: str
    interrupt_id: str | None
    hr_name: str
    profile_url: str
    pending_message_type: str
    drafted_reply: str
    latest_hr_message: str | None
    conversation_history: list[dict[str, Any]]
    status: str | None
    initial_message_at: str | None
    followup_due_at: str | None
    interrupt_message: str
    options: list[str]
    multi_interrupt_thread: bool = False


@dataclass
class JobRecord:
    """Tracks a background workflow or heartbeat run triggered from the UI."""

    job_id: str
    kind: str
    label: str
    started_at: str
    status: str = "running"  # running | completed | failed
    finished_at: str | None = None
    result: Any = None
    error: str | None = None
    config: dict[str, Any] = field(default_factory=dict)


class _RingLogHandler(logging.Handler):
    """Thread-safe ring buffer handler for displaying recent agent logs in the UI."""

    def __init__(self, buffer: deque[str], lock: threading.Lock):
        super().__init__()
        self._buffer = buffer
        self._lock = lock
        self.setFormatter(
            logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
        )

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
        except Exception:
            msg = record.getMessage()
        with self._lock:
            self._buffer.append(msg)


class AgentRuntimeManager:
    """Singleton manager running Playwright + LangGraph on a dedicated asyncio thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._loop_ready = threading.Event()

        self._exit_stack: AsyncExitStack | None = None
        self._checkpointer: AsyncSqliteSaver | None = None
        self._browser_queue: BrowserQueue | None = None
        self._browser_task: asyncio.Task | None = None
        self._heartbeat_task: asyncio.Task | None = None

        self._discovery_graph = None
        self._hr_graph = None
        self._connection_graph = None

        self._running = False
        self._heartbeat_enabled = False
        self._heartbeat_interval_seconds = 4 * 60 * 60
        self._last_error: str | None = None

        self._jobs: dict[str, JobRecord] = {}
        self._job_order: deque[str] = deque(maxlen=25)
        self._active_task: asyncio.Task | None = None
        self._active_job_id: str | None = None

        self._logs: deque[str] = deque(maxlen=250)
        self._log_handler = _RingLogHandler(self._logs, self._lock)
        self._attach_log_handler()
        self._ensure_loop_thread()

    def _attach_log_handler(self) -> None:
        root_logger = logging.getLogger()
        if self._log_handler not in root_logger.handlers:
            root_logger.addHandler(self._log_handler)
            if root_logger.level == logging.NOTSET or root_logger.level > logging.INFO:
                root_logger.setLevel(logging.INFO)

    def _ensure_loop_thread(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._loop_ready.clear()
        self._thread = threading.Thread(
            target=self._run_event_loop,
            name="linkedin-agent-loop",
            daemon=True,
        )
        self._thread.start()
        self._loop_ready.wait(timeout=10)

    def _run_event_loop(self) -> None:
        if sys.platform == "win32":
            loop = asyncio.ProactorEventLoop()
        else:
            loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._loop_ready.set()
        try:
            loop.run_forever()
        finally:
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            loop.close()

    def _submit_coro(self, coro) -> Future:
        self._ensure_loop_thread()
        assert self._loop is not None
        return asyncio.run_coroutine_threadsafe(coro, self._loop)

    def _append_log(self, message: str) -> None:
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        with self._lock:
            self._logs.append(f"{ts} | INFO | ui.runtime | {message}")

    # ------------------------------------------------------------------
    # Public status & lifecycle
    # ------------------------------------------------------------------

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            active_job = (
                self._jobs.get(self._active_job_id)
                if self._active_job_id
                else None
            )
            recent_jobs = [
                self._jobs[jid]
                for jid in reversed(self._job_order)
                if jid in self._jobs
            ]
            return {
                "runtime_running": self._running,
                "browser_running": bool(
                    self._browser_queue and self._browser_queue.running
                ),
                "heartbeat_running": bool(
                    self._heartbeat_task and not self._heartbeat_task.done()
                ),
                "heartbeat_interval_seconds": self._heartbeat_interval_seconds,
                "last_error": self._last_error,
                "active_job": active_job,
                "recent_jobs": recent_jobs,
            }

    def get_logs(self, limit: int = 120) -> list[str]:
        with self._lock:
            items = list(self._logs)
        return items[-limit:]

    def start_runtime(
        self,
        enable_heartbeat: bool = True,
        heartbeat_interval_hours: float = 4.0,
    ) -> None:
        interval_seconds = max(60, int(heartbeat_interval_hours * 3600))
        fut = self._submit_coro(
            self._async_start_runtime(enable_heartbeat, interval_seconds)
        )
        fut.result(timeout=60)

    async def _async_start_runtime(
        self,
        enable_heartbeat: bool,
        interval_seconds: int,
    ) -> None:
        if self._running:
            # Allow toggling heartbeat if runtime is already up.
            if enable_heartbeat and (
                not self._heartbeat_task or self._heartbeat_task.done()
            ):
                self._heartbeat_interval_seconds = interval_seconds
                self._heartbeat_task = asyncio.create_task(
                    heartbeat_loop(self._hr_graph, interval_seconds=interval_seconds)
                )
                self._heartbeat_enabled = True
                self._append_log("Heartbeat scheduler started.")
            return

        self._last_error = None
        try:
            init_db()
            browser_queue = BrowserQueue()
            browser_task = asyncio.create_task(browser_queue.start())

            while not browser_queue.running:
                if browser_task.done():
                    await browser_task
                await asyncio.sleep(0.1)

            exit_stack = AsyncExitStack()
            checkpointer = await exit_stack.enter_async_context(
                AsyncSqliteSaver.from_conn_string(CHECKPOINTS_DB)
            )

            discovery_graph = build_discovery_graph(browser_queue=browser_queue)
            hr_graph = build_hr_lifecycle_graph(
                browser_queue=browser_queue,
                checkpointer=checkpointer,
            )
            connection_graph = build_connection_graph(browser_queue=browser_queue)

            heartbeat_task = None
            if enable_heartbeat:
                heartbeat_task = asyncio.create_task(
                    heartbeat_loop(hr_graph, interval_seconds=interval_seconds)
                )

            with self._lock:
                self._browser_queue = browser_queue
                self._browser_task = browser_task
                self._exit_stack = exit_stack
                self._checkpointer = checkpointer
                self._discovery_graph = discovery_graph
                self._hr_graph = hr_graph
                self._connection_graph = connection_graph
                self._heartbeat_task = heartbeat_task
                self._heartbeat_enabled = enable_heartbeat
                self._heartbeat_interval_seconds = interval_seconds
                self._running = True

            self._append_log("Agent runtime initialized (Playwright + 3 LangGraph workflows).")
        except Exception as exc:
            self._last_error = str(exc)
            self._append_log(f"Runtime startup failed: {exc}")
            await self._async_stop_runtime()
            raise

    def stop_runtime(self) -> None:
        fut = self._submit_coro(self._async_stop_runtime())
        fut.result(timeout=30)

    async def _async_stop_runtime(self) -> None:
        if self._active_task and not self._active_task.done():
            self._active_task.cancel()
            await asyncio.gather(self._active_task, return_exceptions=True)

        if self._heartbeat_task and not self._heartbeat_task.done():
            self._heartbeat_task.cancel()
            await asyncio.gather(self._heartbeat_task, return_exceptions=True)

        if self._browser_task and not self._browser_task.done():
            if self._browser_queue:
                await self._browser_queue.stop()
            await asyncio.gather(self._browser_task, return_exceptions=True)

        if self._exit_stack is not None:
            await self._exit_stack.aclose()

        with self._lock:
            self._heartbeat_task = None
            self._browser_task = None
            self._browser_queue = None
            self._exit_stack = None
            self._checkpointer = None
            self._discovery_graph = None
            self._hr_graph = None
            self._connection_graph = None
            self._running = False
            self._heartbeat_enabled = False
            if self._active_job_id and self._active_job_id in self._jobs:
                job = self._jobs[self._active_job_id]
                if job.status == "running":
                    job.status = "failed"
                    job.error = "Stopped by user."
                    job.finished_at = datetime.now(timezone.utc).isoformat()
            self._active_task = None
            self._active_job_id = None

        self._append_log("Agent runtime stopped cleanly.")

    # ------------------------------------------------------------------
    # Workflow execution (non-blocking background tasks)
    # ------------------------------------------------------------------

    def preview_workflow_config(self, workflow_kind: str, user_prompt: str) -> dict[str, Any]:
        """Parse search keywords and target count using the existing agent helper."""
        if workflow_kind == "connection":
            return create_connection_initial_state(user_prompt)
        return create_initial_state(user_prompt)

    def launch_workflow(
        self,
        workflow_kind: str,
        initial_state: dict[str, Any],
    ) -> JobRecord:
        """Launch connection_graph or discovery_graph in the background."""
        if not self._running:
            raise RuntimeError("Start the Agent Runtime first before launching a workflow.")
        fut = self._submit_coro(self._async_launch_workflow(workflow_kind, initial_state))
        return fut.result(timeout=10)

    async def _async_launch_workflow(
        self,
        workflow_kind: str,
        initial_state: dict[str, Any],
    ) -> JobRecord:
        if self._active_task and not self._active_task.done():
            raise RuntimeError("Another workflow or heartbeat check is already running.")

        job_id = f"{workflow_kind}-{datetime.now(timezone.utc).strftime('%H%M%S')}"
        label = (
            f"Connection requests ({initial_state.get('search_keywords')}, "
            f"target {initial_state.get('target_count')})"
            if workflow_kind == "connection"
            else f"Initial outreach ({initial_state.get('search_keywords')}, "
            f"target {initial_state.get('target_count')})"
        )
        record = JobRecord(
            job_id=job_id,
            kind=workflow_kind,
            label=label,
            started_at=datetime.now(timezone.utc).isoformat(),
            config=dict(initial_state),
        )
        with self._lock:
            self._jobs[job_id] = record
            self._job_order.append(job_id)
            self._active_job_id = job_id

        graph = self._connection_graph if workflow_kind == "connection" else self._discovery_graph

        async def _runner():
            self._append_log(f"Started job {job_id}: {label}")
            try:
                result = await graph.ainvoke(initial_state)
                with self._lock:
                    record.status = "completed"
                    record.result = result
                    record.finished_at = datetime.now(timezone.utc).isoformat()
                self._append_log(f"Completed job {job_id}.")
            except asyncio.CancelledError:
                with self._lock:
                    record.status = "failed"
                    record.error = "Job cancelled."
                    record.finished_at = datetime.now(timezone.utc).isoformat()
                self._append_log(f"Cancelled job {job_id}.")
            except Exception as exc:
                with self._lock:
                    record.status = "failed"
                    record.error = str(exc)
                    record.finished_at = datetime.now(timezone.utc).isoformat()
                self._append_log(f"Job {job_id} failed: {exc}")
            finally:
                with self._lock:
                    if self._active_job_id == job_id:
                        self._active_job_id = None
                        self._active_task = None

        self._active_task = asyncio.create_task(_runner())
        return record

    def trigger_heartbeat_once(self) -> JobRecord:
        if not self._running or self._hr_graph is None:
            raise RuntimeError("Start the Agent Runtime first to run a heartbeat check.")
        fut = self._submit_coro(self._async_trigger_heartbeat_once())
        return fut.result(timeout=10)

    async def _async_trigger_heartbeat_once(self) -> JobRecord:
        if self._active_task and not self._active_task.done():
            raise RuntimeError("Another workflow or heartbeat check is already running.")

        job_id = f"heartbeat-{datetime.now(timezone.utc).strftime('%H%M%S')}"
        record = JobRecord(
            job_id=job_id,
            kind="heartbeat",
            label="Manual heartbeat check (all active leads)",
            started_at=datetime.now(timezone.utc).isoformat(),
        )
        with self._lock:
            self._jobs[job_id] = record
            self._job_order.append(job_id)
            self._active_job_id = job_id

        async def _runner():
            self._append_log("Manual heartbeat check started.")
            try:
                await run_heartbeat_once(self._hr_graph)
                with self._lock:
                    record.status = "completed"
                    record.result = {"message": "Heartbeat cycle finished."}
                    record.finished_at = datetime.now(timezone.utc).isoformat()
                self._append_log("Manual heartbeat check completed.")
            except asyncio.CancelledError:
                with self._lock:
                    record.status = "failed"
                    record.error = "Heartbeat cancelled."
                    record.finished_at = datetime.now(timezone.utc).isoformat()
            except Exception as exc:
                with self._lock:
                    record.status = "failed"
                    record.error = str(exc)
                    record.finished_at = datetime.now(timezone.utc).isoformat()
                self._append_log(f"Manual heartbeat check failed: {exc}")
            finally:
                with self._lock:
                    if self._active_job_id == job_id:
                        self._active_job_id = None
                        self._active_task = None

        self._active_task = asyncio.create_task(_runner())
        return record

    # ------------------------------------------------------------------
    # Human-in-the-loop (HITL) stacked approval inspection & resume
    # ------------------------------------------------------------------

    def list_pending_approvals(self) -> list[PendingApproval]:
        """Collect all paused LangGraph HITL interrupts across all threads."""
        fut = self._submit_coro(self._async_list_pending_approvals())
        return fut.result(timeout=20)

    async def _get_all_candidate_threads(self) -> list[str]:
        from ui.data import list_checkpoint_thread_ids

        seen: set[str] = set()
        ordered: list[str] = []

        for tid in list_checkpoint_thread_ids():
            if tid not in seen:
                seen.add(tid)
                ordered.append(tid)

        try:
            for lead in get_active_leads():
                url = lead.get("profile_url")
                if url and url not in seen:
                    seen.add(url)
                    ordered.append(url)
        except Exception:
            pass

        return ordered

    async def _collect_approvals_with_graph(self, hr_graph) -> list[PendingApproval]:
        threads = await self._get_all_candidate_threads()
        pending: list[PendingApproval] = []

        for tid in threads:
            config = {"configurable": {"thread_id": tid}}
            snapshot = await hr_graph.aget_state(config)
            if not snapshot or not snapshot.tasks:
                continue

            thread_interrupts = []
            for task in snapshot.tasks:
                for intr in getattr(task, "interrupts", ()) or ():
                    thread_interrupts.append(intr)

            if not thread_interrupts:
                continue

            values = snapshot.values or {}
            lead_row = None
            try:
                lead_row = get_lead(tid)
            except Exception:
                lead_row = None

            multi = len(thread_interrupts) > 1
            for idx, intr in enumerate(thread_interrupts):
                payload = intr.value if isinstance(intr.value, dict) else {"message": str(intr.value)}
                intr_id = getattr(intr, "id", None)
                uid = f"{tid}::{intr_id or idx}"
                hr_name = (
                    payload.get("hr_name")
                    or values.get("hr_name")
                    or (lead_row.get("hr_name") if lead_row else None)
                    or "Unknown HR"
                )
                profile_url = payload.get("profile_url") or values.get("profile_url") or tid
                drafted_reply = (
                    payload.get("drafted_reply")
                    or values.get("drafted_reply")
                    or ""
                )
                pending_type = values.get("pending_message_type") or (
                    "followup" if values.get("followup_due") else "reply"
                )
                pending.append(
                    PendingApproval(
                        uid=uid,
                        thread_id=tid,
                        interrupt_id=intr_id,
                        hr_name=hr_name,
                        profile_url=profile_url,
                        pending_message_type=pending_type,
                        drafted_reply=drafted_reply,
                        latest_hr_message=values.get("latest_hr_message"),
                        conversation_history=list(values.get("conversation_history") or []),
                        status=values.get("status") or (lead_row.get("status") if lead_row else None),
                        initial_message_at=values.get("initial_message_at")
                        or (lead_row.get("initial_message_at") if lead_row else None),
                        followup_due_at=values.get("followup_due_at")
                        or (lead_row.get("followup_due_at") if lead_row else None),
                        interrupt_message=str(
                            payload.get("message") or "Review the generated LinkedIn message."
                        ),
                        options=list(payload.get("options") or ["approve", "edit", "reject"]),
                        multi_interrupt_thread=multi,
                    )
                )

        return pending

    async def _async_list_pending_approvals(self) -> list[PendingApproval]:
        if not Path(CHECKPOINTS_DB).is_file():
            return []

        if self._running and self._hr_graph is not None:
            return await self._collect_approvals_with_graph(self._hr_graph)

        async with AsyncSqliteSaver.from_conn_string(CHECKPOINTS_DB) as checkpointer:
            temp_graph = build_hr_lifecycle_graph(
                browser_queue=None,
                checkpointer=checkpointer,
            )
            return await self._collect_approvals_with_graph(temp_graph)

    def submit_approval_decision(
        self,
        thread_id: str,
        action: str,
        edited_reply: str | None = None,
        interrupt_id: str | None = None,
        multi_interrupt_thread: bool = False,
    ) -> dict[str, Any]:
        """Resume a paused HITL thread with approve, edit, or reject."""
        if action not in {"approve", "edit", "reject"}:
            raise ValueError(f"Unsupported approval action: {action}")
        if action == "edit" and (not edited_reply or not edited_reply.strip()):
            raise ValueError("Edited message cannot be empty.")

        fut = self._submit_coro(
            self._async_submit_approval_decision(
                thread_id=thread_id,
                action=action,
                edited_reply=edited_reply.strip() if edited_reply else None,
                interrupt_id=interrupt_id,
                multi_interrupt_thread=multi_interrupt_thread,
            )
        )
        return fut.result(timeout=120)

    async def _async_submit_approval_decision(
        self,
        thread_id: str,
        action: str,
        edited_reply: str | None,
        interrupt_id: str | None,
        multi_interrupt_thread: bool,
    ) -> dict[str, Any]:
        decision: dict[str, Any] = {"action": action}
        if action == "edit":
            decision["edited_reply"] = edited_reply

        resume_payload = (
            {interrupt_id: decision}
            if multi_interrupt_thread and interrupt_id
            else decision
        )
        config = {"configurable": {"thread_id": thread_id}}

        if action in {"approve", "edit"}:
            if not self._running or self._hr_graph is None:
                raise RuntimeError(
                    "Start the Agent Runtime before approving or editing, because sending "
                    "the message requires the LinkedIn Playwright browser."
                )
            result = await self._hr_graph.ainvoke(
                Command(resume=resume_payload),
                config=config,
            )
            snapshot = await self._hr_graph.aget_state(config)
        else:
            # Rejection exits at route_after_approval -> END without browser actions.
            if self._running and self._hr_graph is not None:
                result = await self._hr_graph.ainvoke(
                    Command(resume=resume_payload),
                    config=config,
                )
                snapshot = await self._hr_graph.aget_state(config)
            else:
                async with AsyncSqliteSaver.from_conn_string(CHECKPOINTS_DB) as checkpointer:
                    temp_graph = build_hr_lifecycle_graph(
                        browser_queue=None,
                        checkpointer=checkpointer,
                    )
                    result = await temp_graph.ainvoke(
                        Command(resume=resume_payload),
                        config=config,
                    )
                    snapshot = await temp_graph.aget_state(config)

        still_interrupted = any(
            getattr(task, "interrupts", None)
            for task in (snapshot.tasks if snapshot else ())
        )
        self._append_log(
            f"Approval '{action}' applied to {thread_id} (re-interrupted={still_interrupted})."
        )
        return {
            "thread_id": thread_id,
            "action": action,
            "result": result,
            "still_interrupted": still_interrupted,
            "status": (snapshot.values or {}).get("status") if snapshot else None,
        }

    def get_thread_snapshot(self, thread_id: str) -> dict[str, Any]:
        """Read checkpoint state for a lead/thread for display in the Leads page."""
        fut = self._submit_coro(self._async_get_thread_snapshot(thread_id))
        return fut.result(timeout=15)

    async def _async_get_thread_snapshot(self, thread_id: str) -> dict[str, Any]:
        if not Path(CHECKPOINTS_DB).is_file():
            return {}

        config = {"configurable": {"thread_id": thread_id}}
        if self._running and self._hr_graph is not None:
            snapshot = await self._hr_graph.aget_state(config)
        else:
            async with AsyncSqliteSaver.from_conn_string(CHECKPOINTS_DB) as checkpointer:
                temp_graph = build_hr_lifecycle_graph(
                    browser_queue=None,
                    checkpointer=checkpointer,
                )
                snapshot = await temp_graph.aget_state(config)

        if not snapshot:
            return {}
        return {
            "values": dict(snapshot.values or {}),
            "next": tuple(snapshot.next or ()),
            "has_interrupt": any(
                getattr(t, "interrupts", None) for t in (snapshot.tasks or ())
            ),
        }


@st.cache_resource
def get_runtime_manager() -> AgentRuntimeManager:
    """Return the shared singleton AgentRuntimeManager across reruns."""
    return AgentRuntimeManager()
