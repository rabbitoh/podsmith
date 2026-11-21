"""Line editing, rendering, takes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .. import projects
from ..errors import PodsmithError, not_found
from ..events import bus
from ..jobs import queue
from .deps import ok, services

router = APIRouter()


@router.get("/projects/{pid}/lines")
def list_lines(pid: str) -> list[dict[str, Any]]:
    projects.get_project(pid)
    return projects.list_lines(pid)


@router.patch("/projects/{pid}/lines/batch")
def batch(pid: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    ops = body.get("ops") or []
    res = projects.batch(pid, ops)
    if res["stale"]:
        queue.cancel_where(project_id=pid, type_="synthesize", ref_ids=res["stale"])
    deleted = [o["id"] for o in ops if o.get("op") == "delete"]
    if deleted:
        queue.cancel_where(project_id=pid, type_="synthesize", ref_ids=deleted)
    return res


def _engine_for_line(line: dict[str, Any]) -> str | None:
    if line.get("engine_override"):
        return line["engine_override"]
    if line.get("speaker_id"):
        try:
            spk = projects.get_speaker(line["speaker_id"])
        except PodsmithError:
            return None
        if spk.get("engine"):
            return spk["engine"]
        if spk.get("voice_id"):
            from ..voices import service as voices

            try:
                return voices.get_row(spk["voice_id"])["default_engine"]
            except PodsmithError:
                return None
    return None


def enqueue_lines(pid: str, line_ids: list[str], priority: int = 5, extra: dict[str, Any] | None = None) -> list[str]:
    jobs = []
    active = {j["ref_id"] for j in queue.list_jobs("queued,running", pid, limit=100000) if j["type"] == "synthesize"}
    for lid in line_ids:
        if lid in active and not extra:
            continue
        line = projects.get_line(lid)
        jobs.append(queue.enqueue("synthesize", {"line_id": lid, **(extra or {})}, project_id=pid, ref_id=lid,
                                  priority=priority, engine=_engine_for_line(line)))
    projects.mark_queued(line_ids)
    for lid in line_ids:
        bus.publish("line.status", project_id=pid, line_id=lid, status="queued")
    return jobs


@router.post("/projects/{pid}/render")
def render(pid: str, body: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    projects.get_project(pid)
    ids = projects.renderable_line_ids(pid, body.get("line_ids"), bool(body.get("only_stale", True)))
    _check_ready(pid, ids)
    jobs = enqueue_lines(pid, ids, priority=2 if body.get("line_ids") and len(ids) <= 3 else 5)
    return {"queued": len(jobs), "job_ids": jobs}


def _check_ready(pid: str, ids: list[str]) -> None:
    s = services()
    missing_voice = set()
    missing_engine = set()
    speakers = {sp["id"]: sp for sp in projects.list_speakers(pid)}
    for lid in ids:
        line = projects.get_line(lid)
        spk = speakers.get(line.get("speaker_id") or "")
        if spk is None or not spk.get("voice_id"):
            missing_voice.add(spk["name"] if spk else "(no speaker)")
            continue
        eng = _engine_for_line(line)
        if eng and not s.registry.available(eng):
            missing_engine.add(eng)
    if missing_voice:
        raise PodsmithError("NO_VOICE", f"Assign a voice to: {', '.join(sorted(missing_voice))}", 400)
    if missing_engine:
        raise PodsmithError("ENGINE_NOT_INSTALLED",
                            f"Install engine(s) first: {', '.join(sorted(missing_engine))} (Settings → Engines)", 409)


@router.post("/lines/{line_id}/regenerate")
def regenerate(line_id: str, body: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    line = projects.get_line(line_id)
    _check_ready(line["project_id"], [line_id])
    import random

    seed = body.get("seed")
    extra: dict[str, Any] = {"force": True}
    extra["seed"] = random.randint(1, 2**31 - 1) if seed in (None, "new") else int(seed)
    if body.get("params"):
        extra["params"] = body["params"]
    queue.cancel_where(project_id=line["project_id"], type_="synthesize", ref_ids=[line_id])
    jobs = enqueue_lines(line["project_id"], [line_id], priority=2, extra=extra)
    return {"job_id": jobs[0] if jobs else None}


@router.get("/lines/{line_id}/takes")
def takes(line_id: str) -> list[dict[str, Any]]:
    projects.get_line(line_id)
    return projects.list_takes(line_id)


@router.post("/lines/{line_id}/select-take")
def select_take(line_id: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    line = projects.get_line(line_id)
    take = projects.get_take(body["take_id"])
    if take is None or take["line_id"] != line_id:
        raise not_found("take", body.get("take_id", ""))
    qa = take.get("qa") or {}
    projects.select_take(line_id, take["id"], status="ready" if qa.get("passed", True) else "qa_failed")
    bus.publish("line.status", project_id=line["project_id"], line_id=line_id, status="ready", take_id=take["id"])
    return ok()


@router.patch("/takes/{take_id}")
def patch_take(take_id: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    t = projects.update_take(take_id, body)
    raw = projects.get_take(take_id) or {}
    line = projects.get_line(raw["line_id"])
    bus.publish("line.status", project_id=line["project_id"], line_id=line["id"], status=line["status"])
    return t
