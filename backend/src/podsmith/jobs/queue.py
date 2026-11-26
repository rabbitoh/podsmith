"""Persistent job queue stored in SQLite (MASTER_PROMPT §6.2)."""

from __future__ import annotations

import json
from typing import Any

from ..db import database
from ..db.database import dumps, now_iso, row_to_dict
from ..errors import not_found
from ..events import bus
from ..util.ids import new_id

# Which execution lane each job type runs in.
LANES: dict[str, str] = {
    "synthesize": "gpu",
    "design_voice": "gpu",
    "clean_voice": "gpu",
    "preview": "gpu",
    "transcribe": "gpu",
    "audition": "gpu",
    "moss_scene": "gpu",
    "selftest": "gpu",
    "backchannel_bank": "gpu",
    "starter_voices": "gpu",
    "mix": "cpu",
    "apply_effects": "cpu",
    "export": "cpu",
    "peaks": "cpu",
    "install_engine": "io",
    "ai_outline": "io",
    "ai_script": "io",
    "ingest_source": "io",
    "video_render": "io",  # waits on ComfyUI; holds the GPU via GpuManager.exclusive() for the whole render
    "sequence_render": "io",  # same, for video-sequence segments
    "sequence_picture": "io",  # same, for a shot's starting picture (Qwen Image in ComfyUI)
    "image_generate": "io",  # same, for the Images page (Qwen Image 2.1 / NoctQ V4 in ComfyUI)
}


def lane_types(lane: str) -> list[str]:
    return [t for t, ln in LANES.items() if ln == lane]


def enqueue(type_: str, payload: dict[str, Any] | None = None, *, project_id: str | None = None,
            ref_id: str | None = None, priority: int = 5, engine: str | None = None) -> str:
    job_id = new_id()
    with database.transaction() as conn:
        conn.execute(
            "INSERT INTO jobs(id, type, project_id, ref_id, payload_json, priority, status, engine, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, 'queued', ?, ?)",
            (job_id, type_, project_id, ref_id, dumps(payload or {}), priority, engine, now_iso()),
        )
    bus.publish("job.queued", job=get(job_id))
    from .scheduler import wake

    wake()
    return job_id


def get(job_id: str) -> dict[str, Any]:
    with database.connect() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if row is None:
        raise not_found("job", job_id)
    d = row_to_dict(row)
    assert d is not None
    return d


def list_jobs(status: str | None = None, project_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    sql = "SELECT * FROM jobs WHERE 1=1"
    args: list[Any] = []
    if status:
        statuses = status.split(",")
        sql += f" AND status IN ({','.join('?' * len(statuses))})"
        args += statuses
    if project_id:
        sql += " AND project_id = ?"
        args.append(project_id)
    sql += " ORDER BY created_at DESC LIMIT ?"
    args.append(limit)
    with database.connect() as conn:
        return [row_to_dict(r) for r in conn.execute(sql, args).fetchall()]  # type: ignore[misc]


def claim_next(lane: str, prefer_engine: str | None = None) -> dict[str, Any] | None:
    types = lane_types(lane)
    placeholders = ",".join("?" * len(types))
    with database.transaction() as conn:
        row = None
        if prefer_engine:
            row = conn.execute(
                f"SELECT * FROM jobs WHERE status='queued' AND type IN ({placeholders}) AND engine = ?"
                " ORDER BY priority ASC, created_at ASC LIMIT 1",
                (*types, prefer_engine),
            ).fetchone()
        if row is None:
            row = conn.execute(
                f"SELECT * FROM jobs WHERE status='queued' AND type IN ({placeholders})"
                " ORDER BY priority ASC, created_at ASC LIMIT 1",
                types,
            ).fetchone()
        if row is None:
            return None
        conn.execute(
            "UPDATE jobs SET status='running', started_at=?, attempts=attempts+1, error=NULL WHERE id=?",
            (now_iso(), row["id"]),
        )
    job = get(row["id"])
    bus.publish("job.started", job=job)
    return job


def claim_batch(type_: str, engine: str, exclude_id: str, limit: int) -> list[dict[str, Any]]:
    """Atomically claim up to `limit` more queued jobs of a type for the same engine (batched synthesis)."""
    if limit <= 0:
        return []
    with database.transaction() as conn:
        rows = conn.execute(
            "SELECT id FROM jobs WHERE status='queued' AND type=? AND engine=? AND id<>?"
            " ORDER BY priority ASC, created_at ASC LIMIT ?",
            (type_, engine, exclude_id, limit),
        ).fetchall()
        ids = [r["id"] for r in rows]
        now = now_iso()
        for jid in ids:
            conn.execute("UPDATE jobs SET status='running', started_at=?, attempts=attempts+1 WHERE id=?", (now, jid))
    jobs = [get(j) for j in ids]
    for j in jobs:
        bus.publish("job.started", job=j)
    return jobs


def progress(job_id: str, fraction: float, message: str | None = None) -> None:
    with database.transaction() as conn:
        conn.execute("UPDATE jobs SET progress=?, message=COALESCE(?, message) WHERE id=?",
                     (max(0.0, min(1.0, fraction)), message, job_id))
    bus.publish("job.progress", job_id=job_id, progress=fraction, message=message)


def finish(job_id: str, result: dict[str, Any] | None = None) -> None:
    with database.transaction() as conn:
        conn.execute(
            "UPDATE jobs SET status='done', progress=1, result_json=?, finished_at=? WHERE id=?",
            (dumps(result or {}), now_iso(), job_id),
        )
    bus.publish("job.done", job=get(job_id))


def fail(job_id: str, error: str, code: str | None = None) -> None:
    with database.transaction() as conn:
        conn.execute(
            "UPDATE jobs SET status='failed', error=?, finished_at=? WHERE id=?",
            (json.dumps({"code": code or "JOB_FAILED", "message": error}), now_iso(), job_id),
        )
    bus.publish("job.failed", job=get(job_id))


def cancel(job_id: str) -> None:
    with database.transaction() as conn:
        conn.execute(
            "UPDATE jobs SET status='cancelled', finished_at=? WHERE id=? AND status IN ('queued','running')",
            (now_iso(), job_id),
        )
    bus.publish("job.cancelled", job=get(job_id))


def cancel_where(project_id: str | None = None, type_: str | None = None, ref_ids: list[str] | None = None) -> int:
    sql = "UPDATE jobs SET status='cancelled', finished_at=? WHERE status='queued'"
    args: list[Any] = [now_iso()]
    if project_id:
        sql += " AND project_id=?"
        args.append(project_id)
    if type_:
        sql += " AND type=?"
        args.append(type_)
    if ref_ids:
        sql += f" AND ref_id IN ({','.join('?' * len(ref_ids))})"
        args += ref_ids
    with database.transaction() as conn:
        cur = conn.execute(sql, args)
        return cur.rowcount


def is_cancelled(job_id: str) -> bool:
    with database.connect() as conn:
        row = conn.execute("SELECT status FROM jobs WHERE id=?", (job_id,)).fetchone()
    return row is None or row["status"] == "cancelled"


def retry(job_id: str) -> None:
    with database.transaction() as conn:
        conn.execute(
            "UPDATE jobs SET status='queued', error=NULL, progress=0, started_at=NULL, finished_at=NULL WHERE id=?",
            (job_id,),
        )
    from .scheduler import wake

    wake()


def resume_interrupted() -> int:
    """On startup: anything left 'running' by a crash goes back to 'queued'."""
    with database.transaction() as conn:
        cur = conn.execute("UPDATE jobs SET status='queued', progress=0 WHERE status='running'")
        return cur.rowcount


def pending_count(project_id: str | None = None) -> int:
    sql = "SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running')"
    args: list[Any] = []
    if project_id:
        sql += " AND project_id=?"
        args.append(project_id)
    with database.connect() as conn:
        return int(conn.execute(sql, args).fetchone()[0])


def purge_finished(older_than_iso: str) -> None:
    with database.transaction() as conn:
        conn.execute("DELETE FROM jobs WHERE status IN ('done','cancelled') AND finished_at < ?", (older_than_iso,))
