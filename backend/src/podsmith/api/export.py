"""Mix and export routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import projects
from ..db import database
from ..db.database import row_to_dict
from ..jobs import queue

router = APIRouter()


@router.post("/projects/{pid}/mix")
def mix(pid: str, body: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    projects.get_project(pid)
    job_id = queue.enqueue("mix", {"project_id": pid, "mastering": body.get("mastering")}, project_id=pid, priority=4)
    return {"job_id": job_id}


@router.post("/projects/{pid}/export")
def export(pid: str, body: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    projects.get_project(pid)
    job_id = queue.enqueue("export", {"project_id": pid, "preset": body.get("preset"), "options": body.get("options") or {}},
                           project_id=pid, priority=4)
    return {"job_id": job_id}


@router.get("/projects/{pid}/exports")
def list_exports(pid: str) -> list[dict[str, Any]]:
    with database.connect() as conn:
        rows = conn.execute("SELECT * FROM exports WHERE project_id=? ORDER BY created_at DESC LIMIT 50", (pid,)).fetchall()
    out = []
    from .. import files

    for r in rows:
        d = row_to_dict(r) or {}
        for o in d.get("outputs") or []:
            o["url"] = files.url_for(o["path"])
        out.append(d)
    return out
