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
from app.db import connection_ctx, get_connection
from app.models import JobRead, JobStage, JobStatus


logger = logging.getLogger(__name__)


class JobTerminalStateError(ValueError):
    """Raised when attempting to cancel a job that already completed or failed."""


def row_to_job(row: sqlite3.Row) -> JobRead:
    """Convert a SQLite jobs row into a JobRead Pydantic schema."""
    return JobRead(
        id=row["id"],
        shot_id=row["shot_id"],
        project_id=row["project_id"],
        stage=row["stage"],
        status=row["status"],
        progress=float(row["progress"] or 0.0),
        comfy_prompt_id=row["comfy_prompt_id"],
        error_message=row["error_message"],
        started_at=row["started_at"],
        completed_at=row["completed_at"],
        created_at=row["created_at"],
    )


def query_jobs(
    conn: sqlite3.Connection,
    *,
    project_id: str | None = None,
    status: JobStatus | None = None,
    limit: int = 50,
) -> list[JobRead]:
    """Query jobs ordered newest-first with optional project_id and status filters."""
    clauses: list[str] = []
    params: list[Any] = []
    if project_id is not None:
        clauses.append("project_id = ?")
        params.append(project_id)
    if status is not None:
        clauses.append("status = ?")
        params.append(status)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"SELECT * FROM jobs {where_sql} ORDER BY created_at DESC, rowid DESC LIMIT ?"
    params.append(limit)
    rows = conn.execute(sql, params).fetchall()
    return [row_to_job(row) for row in rows]


@dataclass
class JobContext:
    """Execution context passed to registered GPU stage handlers."""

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
    def is_cancelled(self) -> bool:
        """Return True if cancellation has been requested for this active job."""
        return self.cancel_event.is_set()

    async def update_progress(
        self,
        progress: float,
        *,
        comfy_prompt_id: str | None = None,
    ) -> JobRead | None:
        """Persist clamped job progress (0.0-1.0) and broadcast an SSE update."""
        clamped = min(max(float(progress), 0.0), 1.0)
        return self._queue._update_running_progress(
            self.job_id,
            clamped,
            comfy_prompt_id=comfy_prompt_id,
        )

    async def set_comfy_prompt_id(self, comfy_prompt_id: str) -> JobRead | None:
        """Persist ComfyUI prompt_id on the running job row and broadcast SSE update."""
        return self._queue._set_comfy_prompt_id(self.job_id, comfy_prompt_id)

    async def emit_event(self, event_name: str, data: dict[str, Any]) -> None:
        """Broadcast a domain SSE event (e.g. shot_update) to connected subscribers."""
        self._queue._broadcast(event_name, data)


JobHandler = Callable[[JobContext], Awaitable[None]]


class GpuJobQueue:
    """Strict FIFO single-GPU async worker queue backed by SQLite jobs table."""

    def __init__(self, db_path: Path | str, comfy_client: ComfyClient) -> None:
        self.db_path = Path(db_path)
        self.comfy_client = comfy_client
        self._queue: asyncio.Queue[tuple[str, dict[str, Any]]] = asyncio.Queue()
        self._handlers: dict[str, JobHandler] = {}
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._worker_task: asyncio.Task[None] | None = None
        self._stopping = False
        self._active_job_id: str | None = None
        self._active_cancel_requested = False
        self._active_cancel_event: asyncio.Event | None = None

    def register_handler(self, stage: JobStage | str, handler: JobHandler) -> None:
        """Register an async execution handler for a pipeline stage."""
        self._handlers[str(stage)] = handler

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        """Register an SSE subscriber queue."""
        sub_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._subscribers.add(sub_queue)
        return sub_queue

    def unsubscribe(self, subscriber_queue: asyncio.Queue[dict[str, Any]]) -> None:
        """Remove an SSE subscriber queue."""
        self._subscribers.discard(subscriber_queue)

    def _broadcast(self, event_name: str, data: dict[str, Any]) -> None:
        """Push an event payload to all active SSE subscribers without blocking."""
        message = {"event": event_name, "data": data}
        for sub_queue in list(self._subscribers):
            sub_queue.put_nowait(message)

    def _broadcast_job(self, job: JobRead) -> None:
        """Emit a standardized job_update SSE event."""
        self._broadcast("job_update", job.model_dump())

    async def start(self) -> None:
        """Start the single FIFO background worker task if not already running."""
        if self._worker_task is not None and not self._worker_task.done():
            return
        self._stopping = False
        self._worker_task = asyncio.create_task(
            self._worker_loop(),
            name="gpu-fifo-worker",
        )

    async def stop(self) -> None:
        """Gracefully stop the background worker task."""
        self._stopping = True
        if self._worker_task is None:
            return
        self._worker_task.cancel()
        try:
            await self._worker_task
        except asyncio.CancelledError:
            pass
        finally:
            self._worker_task = None

    async def join(self) -> None:
        """Wait until all currently queued jobs have been processed."""
        await self._queue.join()

    def get_job(self, job_id: str) -> JobRead | None:
        """Fetch a single job row by id."""
        conn = get_connection(self.db_path)
        try:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return row_to_job(row) if row is not None else None
        finally:
            conn.close()

    def list_jobs(
        self,
        *,
        project_id: str | None = None,
        status: JobStatus | None = None,
        limit: int = 50,
    ) -> list[JobRead]:
        """List jobs ordered newest-first with optional project_id and status filters."""
        conn = get_connection(self.db_path)
        try:
            return query_jobs(conn, project_id=project_id, status=status, limit=limit)
        finally:
            conn.close()

    async def enqueue(
        self,
        stage: JobStage,
        *,
        shot_id: str | None = None,
        project_id: str | None = None,
        payload: dict[str, Any] | None = None,
        job_id: str | None = None,
    ) -> JobRead:
        """Persist a new queued job row in SQLite and push it onto the FIFO queue."""
        new_id = job_id or str(uuid.uuid4())
        with connection_ctx(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO jobs (id, shot_id, project_id, stage, status, progress)
                VALUES (?, ?, ?, ?, 'queued', 0.0)
                """,
                (new_id, shot_id, project_id, str(stage)),
            )
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (new_id,)).fetchone()
        job = row_to_job(row)
        self._broadcast_job(job)
        await self._queue.put((job.id, dict(payload or {})))
        return job

    async def cancel_job(self, job_id: str) -> JobRead | None:
        """Cancel a queued job immediately or interrupt an active ComfyUI job."""
        job = self.get_job(job_id)
        if job is None:
            return None

        if job.status in ("completed", "failed"):
            raise JobTerminalStateError(
                f"Cannot cancel job '{job_id}' in terminal state '{job.status}'"
            )

        if job.status == "cancelled":
            return job

        if job.status == "queued" and self._active_job_id != job_id:
            updated = self._mark_job_status(job_id, status="cancelled", mark_completed=True)
            if updated is not None:
                self._broadcast_job(updated)
            return updated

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

    def _mark_job_status(
        self,
        job_id: str,
        *,
        status: JobStatus,
        progress: float | None = None,
        error_message: str | None = None,
        mark_started: bool = False,
        mark_completed: bool = False,
    ) -> JobRead | None:
        sets = ["status = ?"]
        params: list[Any] = [status]
        if progress is not None:
            sets.append("progress = ?")
            params.append(progress)
        if error_message is not None:
            sets.append("error_message = ?")
            params.append(error_message)
        if mark_started:
            sets.append("started_at = CURRENT_TIMESTAMP")
        if mark_completed:
            sets.append("completed_at = CURRENT_TIMESTAMP")

        params.append(job_id)
        with connection_ctx(self.db_path) as conn:
            conn.execute(f"UPDATE jobs SET {', '.join(sets)} WHERE id = ?", params)
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return row_to_job(row) if row is not None else None

    def _update_running_progress(
        self,
        job_id: str,
        progress: float,
        *,
        comfy_prompt_id: str | None = None,
    ) -> JobRead | None:
        sets = ["progress = ?"]
        params: list[Any] = [progress]
        if comfy_prompt_id is not None:
            sets.append("comfy_prompt_id = ?")
            params.append(comfy_prompt_id)
        params.append(job_id)

        with connection_ctx(self.db_path) as conn:
            conn.execute(
                f"UPDATE jobs SET {', '.join(sets)} WHERE id = ? AND status = 'running'",
                params,
            )
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            return None
        job = row_to_job(row)
        self._broadcast_job(job)
        return job

    def _set_comfy_prompt_id(self, job_id: str, comfy_prompt_id: str) -> JobRead | None:
        with connection_ctx(self.db_path) as conn:
            conn.execute(
                "UPDATE jobs SET comfy_prompt_id = ? WHERE id = ?",
                (comfy_prompt_id, job_id),
            )
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            return None
        job = row_to_job(row)
        self._broadcast_job(job)
        return job

    async def _worker_loop(self) -> None:
        """Consume jobs one at a time in strict FIFO order."""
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
        job = self.get_job(job_id)
        if job is None or job.status == "cancelled":
            return

        cancel_event = asyncio.Event()
        self._active_job_id = job_id
        self._active_cancel_requested = False
        self._active_cancel_event = cancel_event

        running_job = self._mark_job_status(
            job_id,
            status="running",
            progress=0.0,
            mark_started=True,
        )
        if running_job is not None:
            self._broadcast_job(running_job)

        ctx = JobContext(
            job_id=job.id,
            shot_id=job.shot_id,
            project_id=job.project_id,
            stage=job.stage,
            payload=payload,
            comfy_client=self.comfy_client,
            db_path=self.db_path,
            cancel_event=cancel_event,
            _queue=self,
        )

        try:
            handler = self._handlers.get(job.stage)
            if handler is None:
                raise RuntimeError(f"No handler registered for stage '{job.stage}'")

            await handler(ctx)

            if self._active_cancel_requested:
                final_job = self._mark_job_status(
                    job_id,
                    status="cancelled",
                    mark_completed=True,
                )
            else:
                final_job = self._mark_job_status(
                    job_id,
                    status="completed",
                    progress=1.0,
                    mark_completed=True,
                )
            if final_job is not None:
                self._broadcast_job(final_job)

        except ComfyInterruptedError:
            final_job = self._mark_job_status(
                job_id,
                status="cancelled",
                mark_completed=True,
            )
            if final_job is not None:
                self._broadcast_job(final_job)
        except asyncio.CancelledError:
            status_on_cancel: JobStatus = "cancelled" if self._active_cancel_requested else "failed"
            err_msg = None if status_on_cancel == "cancelled" else "Worker stopped while job was running"
            final_job = self._mark_job_status(
                job_id,
                status=status_on_cancel,
                error_message=err_msg,
                mark_completed=True,
            )
            if final_job is not None:
                self._broadcast_job(final_job)
            if self._stopping:
                raise
        except Exception as exc:
            logger.exception("Job %s (%s) failed: %s", job_id, job.stage, exc)
            final_job = self._mark_job_status(
                job_id,
                status="failed",
                error_message=str(exc),
                mark_completed=True,
            )
            if final_job is not None:
                self._broadcast_job(final_job)
        finally:
            self._active_job_id = None
            self._active_cancel_requested = False
            self._active_cancel_event = None
