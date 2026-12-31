from __future__ import annotations

import asyncio
import logging
import sqlite3
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.comfy_client import ComfyClient, ComfyClientError, ComfyInterruptedError
from app.db import connection_ctx
from app.models import JobRead, JobStage, JobStatus

logger = logging.getLogger(__name__)


class JobTerminalStateError(ValueError):
    """Raised when attempting to cancel a job that already completed or failed."""


def row_to_job(row: sqlite3.Row) -> JobRead:
    data = dict(row)
    data["progress"] = float(data["progress"] or 0.0)
    return JobRead(**data)


def query_jobs(conn: sqlite3.Connection, *, project_id: str | None = None, status: JobStatus | None = None, limit: int = 50) -> list[JobRead]:
    clauses, params = [], []
    for col, val in (("project_id", project_id), ("status", status)):
        if val is not None:
            clauses.append(f"{col} = ?"); params.append(val)
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(f"SELECT * FROM jobs {where_sql} ORDER BY created_at DESC, rowid DESC LIMIT ?", [*params, limit]).fetchall()
    return [row_to_job(row) for row in rows]


@dataclass
class JobContext:
    job_id: str
    shot_id: str | None
    project_id: str | None
    stage: JobStage
    payload: dict[str, Any]
    comfy_client: ComfyClient
    db_path: Path
    cancel_event: asyncio.Event
    _queue: GpuJobQueue = field(repr=False)

    @property
    def is_cancelled(self) -> bool: return self.cancel_event.is_set()

    async def update_progress(self, progress: float, *, comfy_prompt_id: str | None = None) -> JobRead | None:
        sets, params = ["progress = ?"], [min(max(float(progress), 0.0), 1.0)]
        if comfy_prompt_id is not None:
            sets.append("comfy_prompt_id = ?"); params.append(comfy_prompt_id)
        return self._queue._update_job(self.job_id, sets, params, extra_where=" AND status = 'running'", broadcast=True)

    async def set_comfy_prompt_id(self, comfy_prompt_id: str) -> JobRead | None:
        return self._queue._update_job(self.job_id, ["comfy_prompt_id = ?"], [comfy_prompt_id], broadcast=True)

    async def emit_event(self, event_name: str, data: dict[str, Any]) -> None:
        self._queue._broadcast(event_name, data)


JobHandler = Callable[[JobContext], Awaitable[None]]


class GpuJobQueue:
    """Strict FIFO single-GPU async worker queue backed by SQLite jobs table."""

    def __init__(self, db_path: Path | str, comfy_client: ComfyClient) -> None:
        self.db_path, self.comfy_client = Path(db_path), comfy_client
        self._queue: asyncio.Queue[tuple[str, dict[str, Any]]] = asyncio.Queue()
        self._handlers: dict[str, JobHandler] = {}
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._worker_task: asyncio.Task[None] | None = None
        self._stopping, self._active_job_id, self._active_cancel_requested = False, None, False
        self._active_cancel_event: asyncio.Event | None = None

    def register_handler(self, stage: JobStage | str, handler: JobHandler) -> None: self._handlers[str(stage)] = handler
    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(); self._subscribers.add(q); return q
    def unsubscribe(self, subscriber_queue: asyncio.Queue[dict[str, Any]]) -> None: self._subscribers.discard(subscriber_queue)
    def _broadcast(self, event_name: str, data: dict[str, Any]) -> None:
        msg = {"event": event_name, "data": data}
        for q in list(self._subscribers):
            q.put_nowait(msg)

    async def start(self) -> None:
        if self._worker_task is None or self._worker_task.done():
            self._stopping = False
            self._worker_task = asyncio.create_task(self._worker_loop(), name="gpu-fifo-worker")

    async def stop(self) -> None:
        self._stopping = True
        if self._worker_task is not None:
            self._worker_task.cancel()
            try:
                await self._worker_task
            except asyncio.CancelledError:
                pass
            finally:
                self._worker_task = None

    async def join(self) -> None: await self._queue.join()

    def get_job(self, job_id: str) -> JobRead | None:
        with connection_ctx(self.db_path) as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return row_to_job(row) if row is not None else None

    def list_jobs(self, *, project_id: str | None = None, status: JobStatus | None = None, limit: int = 50) -> list[JobRead]:
        with connection_ctx(self.db_path) as conn:
            return query_jobs(conn, project_id=project_id, status=status, limit=limit)

    async def enqueue(
        self, stage: JobStage, *, shot_id: str | None = None, project_id: str | None = None,
        payload: dict[str, Any] | None = None, job_id: str | None = None,
    ) -> JobRead:
        new_id = job_id or str(uuid.uuid4())
        with connection_ctx(self.db_path) as conn:
            conn.execute("INSERT INTO jobs (id, shot_id, project_id, stage, status, progress) VALUES (?, ?, ?, ?, 'queued', 0.0)", (new_id, shot_id, project_id, str(stage)))
            job = row_to_job(conn.execute("SELECT * FROM jobs WHERE id = ?", (new_id,)).fetchone())
        self._broadcast("job_update", job.model_dump())
        await self._queue.put((job.id, dict(payload or {})))
        return job

    async def cancel_job(self, job_id: str) -> JobRead | None:
        if (job := self.get_job(job_id)) is None:
            return None
        if job.status in ("completed", "failed"):
            raise JobTerminalStateError(f"Cannot cancel job '{job_id}' in terminal state '{job.status}'")
        if job.status == "cancelled":
            return job
        if job.status == "queued" and self._active_job_id != job_id:
            return self._mark_job_status(job_id, status="cancelled", mark_completed=True)
        if self._active_job_id == job_id:
            self._active_cancel_requested = True
            if self._active_cancel_event is not None:
                self._active_cancel_event.set()
            try:
                await self.comfy_client.interrupt()
            except ComfyClientError as exc:
                logger.warning("ComfyUI interrupt failed for active job %s: %s", job_id, exc)
            return self.get_job(job_id)
        return job

    def _update_job(
        self, job_id: str, assignments: list[str], params: list[Any], *, extra_where: str = "", broadcast: bool = False
    ) -> JobRead | None:
        with connection_ctx(self.db_path) as conn:
            conn.execute(f"UPDATE jobs SET {', '.join(assignments)} WHERE id = ?{extra_where}", [*params, job_id])
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            return None
        job = row_to_job(row)
        if broadcast:
            self._broadcast("job_update", job.model_dump())
        return job

    def _mark_job_status(
        self, job_id: str, *, status: JobStatus, progress: float | None = None, error_message: str | None = None,
        mark_started: bool = False, mark_completed: bool = False,
    ) -> JobRead | None:
        sets, params = ["status = ?"], [status]
        if progress is not None: sets.append("progress = ?"); params.append(progress)
        if error_message is not None: sets.append("error_message = ?"); params.append(error_message)
        if mark_started: sets.append("started_at = CURRENT_TIMESTAMP")
        if mark_completed: sets.append("completed_at = CURRENT_TIMESTAMP")
        return self._update_job(job_id, sets, params, broadcast=True)

    async def _worker_loop(self) -> None:
        while True:
            job_id, payload = await self._queue.get()
            try:
                await self._execute_single_job(job_id, payload)
            except asyncio.CancelledError:
                if self._stopping:
                    raise
            finally:
                self._queue.task_done()

    async def _execute_single_job(self, job_id: str, payload: dict[str, Any]) -> None:
        if (job := self.get_job(job_id)) is None or job.status == "cancelled":
            return
        cancel_event = asyncio.Event()
        self._active_job_id, self._active_cancel_requested, self._active_cancel_event = job_id, False, cancel_event
        self._mark_job_status(job_id, status="running", progress=0.0, mark_started=True)
        ctx = JobContext(
            job_id=job.id, shot_id=job.shot_id, project_id=job.project_id, stage=job.stage,
            payload=payload, comfy_client=self.comfy_client, db_path=self.db_path, cancel_event=cancel_event, _queue=self,
        )
        try:
            if (handler := self._handlers.get(job.stage)) is None:
                raise RuntimeError(f"No handler registered for stage '{job.stage}'")
            await handler(ctx)
            if self._active_cancel_requested:
                self._mark_job_status(job_id, status="cancelled", mark_completed=True)
            else:
                self._mark_job_status(job_id, status="completed", progress=1.0, mark_completed=True)
        except ComfyInterruptedError:
            self._mark_job_status(job_id, status="cancelled", mark_completed=True)
        except asyncio.CancelledError:
            st: JobStatus = "cancelled" if self._active_cancel_requested else "failed"
            self._mark_job_status(job_id, status=st, error_message=None if st == "cancelled" else "Worker stopped while job was running", mark_completed=True)
            if self._stopping:
                raise
        except Exception as exc:
            logger.exception("Job %s (%s) failed: %s", job_id, job.stage, exc)
            self._mark_job_status(job_id, status="failed", error_message=str(exc), mark_completed=True)
        finally:
            self._active_job_id = self._active_cancel_event = None
            self._active_cancel_requested = False
