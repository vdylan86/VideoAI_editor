from __future__ import annotations

import asyncio
import json
import sqlite3
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse

from app.db import get_db
from app.models import JobRead, JobStatus
from app.queue import JobTerminalStateError, query_jobs
from app.routers._uploads import get_job_queue

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


@router.get("", response_model=list[JobRead])
def list_jobs(project_id: str | None = None, job_status: JobStatus | None = Query(default=None, alias="status"), limit: int = Query(default=50, ge=1, le=200), conn: sqlite3.Connection = Depends(get_db)) -> list[JobRead]:
    return query_jobs(conn, project_id=project_id, status=job_status, limit=limit)


@router.post("/{job_id}/cancel", response_model=JobRead)
async def cancel_job(job_id: str, request: Request) -> JobRead:
    try: job = await get_job_queue(request).cancel_job(job_id)
    except JobTerminalStateError as exc: raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if job is None: raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Job '{job_id}' not found")
    return job


@router.get("/stream")
async def stream_jobs(request: Request) -> StreamingResponse:
    queue = get_job_queue(request)
    sub_queue = queue.subscribe()

    async def event_stream() -> AsyncIterator[str]:
        try:
            yield ": connected\n\n"
            while not await request.is_disconnected():
                try: msg = await asyncio.wait_for(sub_queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"; continue
                yield f"event: {msg.get('event', 'message')}\ndata: {json.dumps(msg.get('data', {}))}\n\n"
        except asyncio.CancelledError: pass
        finally: queue.unsubscribe(sub_queue)

    return StreamingResponse(event_stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"})
