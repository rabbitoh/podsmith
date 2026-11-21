"""Music / SFX / image assets and timeline items."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, File, Form, Query, UploadFile

from .. import projects
from ..audio import ffmpeg
from ..audio import io as aio
from ..audio.loudness import integrated_lufs
from ..db.database import now_iso
from ..errors import PodsmithError
from ..util.hashing import sha256_file
from ..util.ids import new_id
from ..util.paths import safe_filename
from .deps import ok, services

router = APIRouter()

AUDIO_EXT = {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".aac", ".opus"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}


@router.get("/assets")
def list_assets(project_id: str | None = Query(None)) -> list[dict[str, Any]]:
    return projects.list_assets(project_id)


@router.post("/assets")
async def upload_asset(file: UploadFile = File(...), kind: str = Form("music"), project_id: str | None = Form(None)) -> dict[str, Any]:
    s = services()
    if kind not in ("music", "sfx", "image"):
        raise PodsmithError("VALIDATION_ERROR", "kind must be music, sfx or image", 422)
    name = safe_filename(file.filename or "asset")
    ext = Path(name).suffix.lower()
    allowed = IMAGE_EXT if kind == "image" else AUDIO_EXT
    if ext not in allowed:
        raise PodsmithError("UNSUPPORTED_FILE", f"Unsupported file type '{ext}'", 400)
    aid = new_id()
    folder = projects.project_dir(s.cfg.data_dir, project_id, "assets") if project_id else s.cfg.sub("assets")
    dst = folder / f"{aid}{ext}"
    with open(dst, "wb") as out:
        shutil.copyfileobj(file.file, out)
    duration_ms = lufs = None
    if kind != "image":
        try:
            duration_ms = int(ffmpeg.duration_s(dst) * 1000)
            tmp = s.cfg.sub("tmp") / f"{aid}_probe.wav"
            ffmpeg.to_wav(dst, tmp, 48000, 2)
            x, sr = aio.read(tmp, mono=False)
            lufs = round(integrated_lufs(x, sr), 1)
            tmp.unlink(missing_ok=True)
        except PodsmithError:
            dst.unlink(missing_ok=True)
            raise
    asset = {"id": aid, "project_id": project_id, "kind": kind, "name": name, "path": str(dst), "sha": sha256_file(dst),
             "duration_ms": duration_ms, "loudness_lufs": lufs, "created_at": now_iso()}
    return projects.insert_asset(asset)


@router.delete("/assets/{asset_id}")
def delete_asset(asset_id: str) -> dict[str, Any]:
    projects.delete_asset(asset_id)
    return ok()


@router.post("/projects/{pid}/cover")
async def upload_cover(pid: str, file: UploadFile = File(...)) -> dict[str, Any]:
    s = services()
    ext = Path(file.filename or "cover.jpg").suffix.lower()
    if ext not in IMAGE_EXT:
        raise PodsmithError("UNSUPPORTED_FILE", "Cover must be PNG or JPEG", 400)
    dst = projects.project_dir(s.cfg.data_dir, pid) / f"cover{ext}"
    with open(dst, "wb") as out:
        shutil.copyfileobj(file.file, out)
    if ext in (".png", ".webp"):
        jpg = dst.with_suffix(".jpg")
        ffmpeg.run(["-i", str(dst), "-vf", "scale='min(1400,iw)':-1", str(jpg)])
        dst = jpg
    return projects.update_project(pid, {"cover_path": str(dst)})


@router.get("/projects/{pid}/timeline-items")
def list_items(pid: str) -> list[dict[str, Any]]:
    return projects.list_timeline_items(pid)


@router.post("/projects/{pid}/timeline-items")
def create_item(pid: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    projects.get_project(pid)
    return projects.create_timeline_item(pid, body)


@router.patch("/projects/{pid}/timeline-items/{item_id}")
def update_item(pid: str, item_id: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return projects.update_timeline_item(item_id, body)


@router.delete("/projects/{pid}/timeline-items/{item_id}")
def delete_item(pid: str, item_id: str) -> dict[str, Any]:
    projects.delete_timeline_item(item_id)
    return ok()
