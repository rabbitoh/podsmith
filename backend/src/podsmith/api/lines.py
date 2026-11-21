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
    from ..engines.routing import pick_engine
    from ..voices import service as voices

    speaker = voice = None
    if line.get("speaker_id"):
        try:
            speaker = projects.get_speaker(line["speaker_id"])
            if speaker.get("voice_id"):
                voice = voices.get_row(speaker["voice_id"])
        except PodsmithError:
            pass
    try:
        settings = projects.get_project(line["project_id"])["settings"]
    except PodsmithError:
        settings = {}
    return pick_engine(line, speaker, voice, settings, services().registry)


def enqueue_lines(pid: str, line_ids: list[str], priority: int = 5, extra: dict[str, Any] | None = None) -> list[str]:
    jobs = []
    active = {j["ref_id"] for j in queue.list_jobs("queued,running", pid, limit=100000) if j["type"] == "synthesize"}
    todo = [lid for lid in line_ids if extra or lid not in active]
    # Mark queued *before* enqueueing: workers start immediately and must not have their result overwritten.
    projects.mark_queued(todo)
    for lid in todo:
        bus.publish("line.status", project_id=pid, line_id=lid, status="queued")
    for lid in todo:
        line = projects.get_line(lid)
        jobs.append(queue.enqueue("synthesize", {"line_id": lid, **(extra or {})}, project_id=pid, ref_id=lid,
                                  priority=priority, engine=_engine_for_line(line)))
    return jobs


@router.post("/projects/{pid}/render")
def render(pid: str, body: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    projects.get_project(pid)
    if "engine" in body:  # "render every line with" (None / "" = each voice's own engine)
        set_render_engine(pid, body["engine"] or None)
    ids = projects.renderable_line_ids(pid, body.get("line_ids"), bool(body.get("only_stale", True)))
    _check_ready(pid, ids)
    jobs = enqueue_lines(pid, ids, priority=2 if body.get("line_ids") and len(ids) <= 3 else 5)
    return {"queued": len(jobs), "job_ids": jobs}


def set_render_engine(pid: str, engine: str | None) -> int:
    """Choose one engine for every line (or None for each voice's own) and mark lines whose take came from a
    different engine as stale, so the next render redoes exactly those. Returns how many lines went stale."""
    s = services()
    if engine is not None:
        if not s.registry.available(engine):
            raise PodsmithError("ENGINE_NOT_INSTALLED", f"Install {engine} first (Settings → Engines)", 409)
        if not s.registry.manifest(engine).capabilities.clone:
            raise PodsmithError("ENGINE_NO_CLONE", f"{engine} can't render your voices", 400)
    projects.update_project(pid, {"settings": {"render_engine": engine}})
    stale = []
    for line in projects.list_lines(pid):
        take = line.get("take")
        if line["kind"] not in ("speech", "backchannel") or line["status"] not in ("ready", "qa_failed") or not take:
            continue
        if take.get("engine") != _engine_for_line(line):
            stale.append(line["id"])
    projects.mark_stale(pid, stale)
    return len(stale)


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


@router.get("/takes/{take_id}/peaks")
def take_peaks(take_id: str) -> dict[str, Any]:
    from pathlib import Path

    from ..audio.peaks import peaks_for

    t = projects.get_take(take_id)
    if t is None:
        raise not_found("take", take_id)
    return peaks_for(Path(t["path"]))


@router.get("/assets/{asset_id}/peaks")
def asset_peaks(asset_id: str) -> dict[str, Any]:
    from pathlib import Path

    from ..audio import ffmpeg
    from ..audio.peaks import peaks_for

    a = projects.get_asset(asset_id)
    src = Path(a["path"])
    wav = src.with_suffix(".mixcache.wav")
    if not wav.exists():
        ffmpeg.to_wav(src, wav, 48000, 2)
    return peaks_for(wav)


@router.patch("/takes/{take_id}")
def patch_take(take_id: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    t = projects.update_take(take_id, body)
    raw = projects.get_take(take_id) or {}
    line = projects.get_line(raw["line_id"])
    bus.publish("line.status", project_id=line["project_id"], line_id=line["id"], status=line["status"])
    return t
