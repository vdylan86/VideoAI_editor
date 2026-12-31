from __future__ import annotations

import asyncio
import json
import sqlite3
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse

from app.db import get_db
from app.models import JobRead, JobStatus
from app.queue import GpuJobQueue, JobTerminalStateError, query_jobs


router = APIRouter(prefix="/api/jobs", tags=["jobs"])


def _get_job_queue(request: Request) -> GpuJobQueue:
    """Retrieve the GpuJobQueue instance attached to app.state."""
    queue = getattr(request.app.state, "job_queue", None)
    if queue is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GPU job queue is not initialized",
        )
    return queue


@router.get("", response_model=list[JobRead])
def list_jobs(
    project_id: str | None = None,
    job_status: JobStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[JobRead]:
    """List active and recent GPU jobs ordered newest first."""
    return query_jobs(conn, project_id=project_id, status=job_status, limit=limit)


@router.post("/{job_id}/cancel", response_model=JobRead)
async def cancel_job(job_id: str, request: Request) -> JobRead:
    """Cancel a queued job or interrupt an active ComfyUI job."""
    queue = _get_job_queue(request)
    try:
        job = await queue.cancel_job(job_id)
    except JobTerminalStateError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job '{job_id}' not found",
        )
    return job


@router.get("/stream")
async def stream_jobs(request: Request) -> StreamingResponse:
    """Stream live job progress and shot status updates via Server-Sent Events."""
    queue = _get_job_queue(request)
    sub_queue = queue.subscribe()

    async def event_stream() -> AsyncIterator[str]:
        try:
            yield ": connected\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(sub_queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                event_name = msg.get("event", "message")
                data_json = json.dumps(msg.get("data", {}))
                yield f"event: {event_name}\ndata: {data_json}\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            queue.unsubscribe(sub_queue)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
