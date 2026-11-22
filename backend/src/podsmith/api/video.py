"""Talking-head video (ComfyUI) routes: status, per-project settings, portraits, plan and render."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, File, Query, UploadFile

from .. import files, projects
from ..audio import ffmpeg
from ..db import seed
from ..errors import PodsmithError
from ..jobs import queue
from ..jobs.handlers.export import clip_range
from ..video import ltx, render
from ..video.comfy import ComfyClient
from .deps import ok, services

router = APIRouter()
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}


@router.get("/video/status")
def status(url: str | None = None) -> dict[str, Any]:
    """Is ComfyUI reachable, and does it have the LTX-2.3 models and nodes this feature needs?"""
    c = ComfyClient(url or render.comfy_url(), timeout=10)
    try:
        stats = c.system_stats()
        missing_models = [f for _, (node, inp, f) in ltx.MODELS.items() if f not in c.options(node, inp)]
        missing_nodes = c.has_nodes(ltx.REQUIRED_NODES)
    except PodsmithError as e:
        return {"ok": False, "url": c.url, "error": e.message}
    finally:
        c.close()
    dev = (stats.get("devices") or [{}])[0]
    return {"ok": not missing_models and not missing_nodes, "url": c.url,
            "version": (stats.get("system") or {}).get("comfyui_version"), "gpu": dev.get("name"),
            "vram_free_mb": int((dev.get("vram_free") or 0) / 2**20), "missing_models": missing_models,
            "missing_nodes": missing_nodes}


@router.put("/video/comfy-url")
def put_comfy_url(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Where ComfyUI listens (shared by the Video tab and video sequences)."""
    seed.put_settings({"video": {**seed.get_setting("video", {}), "comfy_url": str(body.get("url") or "").strip()}})
    return ok(url=render.comfy_url())


def _view(pid: str, range_ms: tuple[int, int] | None) -> dict[str, Any]:
    p = projects.get_project(pid)
    vs = render.video_settings(p)
    speakers = []
    for s in projects.list_speakers(pid):
        cfg = vs["speakers"].get(s["id"]) or {}
        portrait = render.portrait_of(vs, s["id"])
        speakers.append({"id": s["id"], "name": s["name"], "color": s["color"], "prompt": cfg.get("prompt") or "",
                         "portrait_url": f"{files.url_for(portrait)}?v={int(portrait.stat().st_mtime)}" if portrait else None,
                         "default_prompt": render.speaker_prompt({**s, "id": "__default__"}, {**vs, "scene": ""})})
    if vs["mode"] == "background":
        total = range_ms[1] - range_ms[0] if range_ms else projects.layout(pid)[0].duration_ms
        plan = render.background_summary(vs, total)
    else:
        plan = render.make_plan(pid, vs, range_ms).summary(render.sec_per_s())
    image = render.background_image(vs)
    bg = {k: v for k, v in vs["bg"].items() if k != "image"}
    bg["image_url"] = f"{files.url_for(image)}?v={int(image.stat().st_mtime)}" if image else None
    return {"settings": {k: vs[k] for k in ("mode", "size", "max_chunk_s", "min_shot_s", "continuity", "scene")},
            "bg": bg, "default_bg_prompt": render.DEFAULT_BG_PROMPT,
            "speakers": speakers, "sizes": [{"value": k, "label": v[2]} for k, v in render.SIZES.items()],
            "plan": plan, "comfy_url": render.comfy_url()}


def _range(start_ms: int | None, end_ms: int | None, pid: str) -> tuple[int, int] | None:
    if start_ms is None or end_ms is None:
        return None
    return clip_range([start_ms, end_ms], projects.layout(pid)[0].duration_ms)


@router.get("/projects/{pid}/video")
def get_video(pid: str, start_ms: int | None = Query(None), end_ms: int | None = Query(None)) -> dict[str, Any]:
    return _view(pid, _range(start_ms, end_ms, pid))


@router.put("/projects/{pid}/video")
def put_video(pid: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    p = projects.get_project(pid)
    vs = render.video_settings(p)
    if "size" in body and body["size"] not in render.SIZES:
        raise PodsmithError("VALIDATION_ERROR", "Unknown video size", 422)
    if "mode" in body and body["mode"] not in ("talking", "background"):
        raise PodsmithError("VALIDATION_ERROR", "mode must be talking or background", 422)
    if "continuity" in body and body["continuity"] not in ("speaker", "portrait"):
        raise PodsmithError("VALIDATION_ERROR", "continuity must be speaker or portrait", 422)
    for k, lo, hi in (("max_chunk_s", 2.0, 20.0), ("min_shot_s", 0.0, 10.0)):
        if k in body:
            body[k] = min(hi, max(lo, float(body[k])))
    for k in ("mode", "size", "max_chunk_s", "min_shot_s", "continuity", "scene"):
        if k in body:
            vs[k] = body[k]
    bg = body.get("bg") or {}
    if "prompt" in bg:
        vs["bg"]["prompt"] = str(bg["prompt"] or "")
    if "loop_s" in bg:
        vs["bg"]["loop_s"] = min(120.0, max(0.0, float(bg["loop_s"])))
    for k in ("subtitles", "speakers", "waveform", "title"):
        if k in bg:
            vs["bg"][k] = bool(bg[k])
    for sid, cfg in (body.get("speakers") or {}).items():
        vs["speakers"][sid] = {**(vs["speakers"].get(sid) or {}), "prompt": str((cfg or {}).get("prompt") or "")}
    projects.update_project(pid, {"settings": {"video": vs}})
    if "comfy_url" in body:
        seed.put_settings({"video": {**seed.get_setting("video", {}), "comfy_url": str(body["comfy_url"] or "").strip()}})
    return _view(pid, None)


@router.post("/projects/{pid}/video/portraits/{sid}")
async def upload_portrait(pid: str, sid: str, file: UploadFile = File(...)) -> dict[str, Any]:
    p = projects.get_project(pid)
    if projects.get_speaker(sid)["project_id"] != pid:
        raise PodsmithError("VALIDATION_ERROR", "speaker does not belong to this project", 400)
    ext = Path(file.filename or "portrait.png").suffix.lower()
    if ext not in IMAGE_EXT:
        raise PodsmithError("UNSUPPORTED_FILE", "Portrait must be PNG, JPEG or WebP", 400)
    folder = projects.project_dir(services().cfg.data_dir, pid, "video", "portraits")
    raw = folder / f"{sid}.upload{ext}"
    with open(raw, "wb") as out:
        shutil.copyfileobj(file.file, out)
    dst = folder / f"{sid}.png"
    try:
        ffmpeg.run(["-i", str(raw), "-frames:v", "1", str(dst)])
    except PodsmithError as e:
        raise PodsmithError("UNSUPPORTED_FILE", "That image could not be read", 400) from e
    finally:
        raw.unlink(missing_ok=True)
    vs = render.video_settings(p)
    vs["speakers"][sid] = {**(vs["speakers"].get(sid) or {}), "portrait": str(dst)}
    projects.update_project(pid, {"settings": {"video": vs}})
    return _view(pid, None)


@router.delete("/projects/{pid}/video/portraits/{sid}")
def delete_portrait(pid: str, sid: str) -> dict[str, Any]:
    p = projects.get_project(pid)
    vs = render.video_settings(p)
    cfg = vs["speakers"].get(sid) or {}
    if cfg.get("portrait"):
        Path(cfg["portrait"]).unlink(missing_ok=True)
        cfg.pop("portrait")
        vs["speakers"][sid] = cfg
        projects.update_project(pid, {"settings": {"video": vs}})
    return _view(pid, None)


@router.post("/projects/{pid}/video/background-image")
async def upload_background_image(pid: str, file: UploadFile = File(...)) -> dict[str, Any]:
    """Optional first frame for the background footage (otherwise it's generated from the prompt alone)."""
    p = projects.get_project(pid)
    ext = Path(file.filename or "image.png").suffix.lower()
    if ext not in IMAGE_EXT:
        raise PodsmithError("UNSUPPORTED_FILE", "The image must be PNG, JPEG or WebP", 400)
    folder = projects.project_dir(services().cfg.data_dir, pid, "video")
    raw = folder / f"background.upload{ext}"
    with open(raw, "wb") as out:
        shutil.copyfileobj(file.file, out)
    dst = folder / "background.png"
    try:
        ffmpeg.run(["-i", str(raw), "-frames:v", "1", str(dst)])
    except PodsmithError as e:
        raise PodsmithError("UNSUPPORTED_FILE", "That image could not be read", 400) from e
    finally:
        raw.unlink(missing_ok=True)
    vs = render.video_settings(p)
    vs["bg"]["image"] = str(dst)
    projects.update_project(pid, {"settings": {"video": vs}})
    return _view(pid, None)


@router.delete("/projects/{pid}/video/background-image")
def delete_background_image(pid: str) -> dict[str, Any]:
    p = projects.get_project(pid)
    vs = render.video_settings(p)
    if vs["bg"].get("image"):
        Path(vs["bg"]["image"]).unlink(missing_ok=True)
        vs["bg"]["image"] = None
        projects.update_project(pid, {"settings": {"video": vs}})
    return _view(pid, None)


@router.post("/projects/{pid}/video/render")
def start_render(pid: str, body: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    p = projects.get_project(pid)
    for j in queue.list_jobs(status="queued,running", project_id=pid):
        if j["type"] == "video_render":
            return {"job_id": j["id"], "already_running": True}
    vs = render.video_settings(p)
    range_ms = _range(*(body.get("range_ms") or [None, None]), pid) if body.get("range_ms") else None
    if vs["mode"] == "talking" and not render.make_plan(pid, vs, range_ms).chunks:
        raise PodsmithError("NO_PORTRAITS", "Add a portrait for at least one speaker first", 400)
    job_id = queue.enqueue("video_render", {"project_id": pid, "range_ms": list(range_ms) if range_ms else None},
                           project_id=pid, priority=6)
    return {"job_id": job_id}


@router.delete("/projects/{pid}/video/cache")
def clear_cache(pid: str) -> dict[str, Any]:
    for cache in ("work", "work-bg"):
        shutil.rmtree(projects.project_dir(services().cfg.data_dir, pid, "video", cache), ignore_errors=True)
    return ok()
