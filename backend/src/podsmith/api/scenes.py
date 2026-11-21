"""Scene mode routes (MASTER_PROMPT §8.8): render a block of lines as one dialogue-engine pass."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Body

from .. import files, projects, scenes
from ..db import seed as settings
from ..errors import PodsmithError
from ..events import bus
from ..jobs import queue
from .deps import services

router = APIRouter()
log = logging.getLogger("podsmith.scenes")


def dialogue_engines() -> list[str]:
    """Installed engines that render native multi-speaker dialogue (mock only when the mock engine is shown)."""
    s = services()
    show_mock = bool(settings.get_setting("show_mock_engine", False))
    out = []
    for eid in s.registry.engines:
        if eid == "mock" and not show_mock:
            continue
        if not s.registry.available(eid):
            continue
        try:
            if s.registry.manifest(eid).capabilities.dialogue_native:
                out.append(eid)
        except PodsmithError as e:  # a broken engine must not break the scene UI, but must not vanish silently
            log.warning("engine %s: manifest unavailable: %s", eid, e.message[-300:])
    return out


def to_api(sc: dict[str, Any]) -> dict[str, Any]:
    return {**sc, "url": files.url_for(sc.get("path"))}


@router.get("/projects/{pid}/scenes")
def list_scenes(pid: str) -> dict[str, Any]:
    projects.get_project(pid)
    return {"scenes": [to_api(sc) for sc in scenes.with_validity(pid)], "engines": dialogue_engines()}


@router.post("/projects/{pid}/scenes/check")
def check(pid: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Can these lines be rendered as a scene? (drives the Script tab's button state)"""
    ordered = projects.list_lines(pid, with_takes=False)
    speakers = {s["id"]: s for s in projects.list_speakers(pid)}
    engines = dialogue_engines()
    errors = scenes.validate_block(ordered, list(body.get("line_ids") or []), speakers)
    if not engines:
        errors.append("Install MOSS-TTSD (Settings → Engines) to render scenes")
    return {"ok": not errors, "errors": errors, "engines": engines}


@router.post("/projects/{pid}/scenes")
def create(pid: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    engines = dialogue_engines()
    engine = body.get("engine") or (engines[0] if engines else None)
    if engine is None or engine not in engines:
        raise PodsmithError("NO_DIALOGUE_ENGINE", "No installed engine can render scenes; install MOSS-TTSD first", 409)
    sc = scenes.create(pid, list(body.get("line_ids") or []), engine, body.get("model"), int(body.get("seed") or 0))
    job_id = queue.enqueue("moss_scene", {"scene_id": sc["id"]}, project_id=pid, ref_id=sc["id"], priority=4,
                           engine=engine)
    bus.publish("scene.status", project_id=pid, scene_id=sc["id"], status="queued")
    return {"scene": to_api(sc), "job_id": job_id}


@router.delete("/scenes/{scene_id}")
def delete(scene_id: str) -> dict[str, Any]:
    sc = scenes.get(scene_id)
    scenes.delete(scene_id)
    bus.publish("scene.status", project_id=sc["project_id"], scene_id=scene_id, status="deleted")
    return {"ok": True}
