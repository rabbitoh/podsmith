"""Job queue routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from ..jobs import queue
from .deps import ok

router = APIRouter(prefix="/jobs")


@router.get("")
def list_jobs(status: str | None = Query(None), project_id: str | None = Query(None),
              limit: int = Query(200)) -> list[dict[str, Any]]:
    return queue.list_jobs(status, project_id, limit)


@router.get("/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    return queue.get(job_id)


@router.post("/{job_id}/cancel")
def cancel(job_id: str) -> dict[str, Any]:
    queue.cancel(job_id)
    return ok()


@router.post("/{job_id}/retry")
def retry(job_id: str) -> dict[str, Any]:
    queue.retry(job_id)
    return ok()


@router.post("/cancel-all")
def cancel_all(project_id: str | None = Query(None)) -> dict[str, Any]:
    return ok(cancelled=queue.cancel_where(project_id=project_id))
