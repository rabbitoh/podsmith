"""Image routes: the Images page's library, making pictures with Qwen Image 2.1 / NoctQ V4, and using a picture in a
video or on a character (see video.images)."""

from __future__ import annotations

from typing import Any

import httpx
from fastapi import APIRouter, Body, File, UploadFile

from ..errors import PodsmithError
from ..jobs import queue
from ..util.ids import new_id
from ..video import images, qwen, render
from ..video import sequence as sq
from ..video.comfy import ComfyClient
from .deps import ok, services
from .sequences import _save_upload
from .video import IMAGE_EXT

router = APIRouter()
JOB = "image_generate"


def _view(img: dict[str, Any]) -> dict[str, Any]:
    model = qwen.IMAGE_MODELS.get(img.get("model") or "")
    return {
        "id": img["id"], "url": sq.stamped_url(img["path"]), "path": img["path"], "source": img["source"],
        "name": img.get("name") or "", "prompt": img.get("prompt") or "", "negative": img.get("negative") or "",
        "model": img.get("model") or "", "model_label": model[0] if model else "", "width": img["width"],
        "height": img["height"], "seed": img.get("seed"), "steps": img.get("steps"), "cfg": img.get("cfg"),
        "refs": img.get("refs") or [], "created_at": img["created_at"],
    }


def _models() -> list[dict[str, Any]]:
    return [{"key": k, "label": label, "file": f} for k, (label, f) in qwen.IMAGE_MODELS.items()]


def library() -> dict[str, Any]:
    jobs = [j for j in queue.list_jobs(status="queued,running") if j["type"] == JOB]
    return {
        "images": [_view(i) for i in images.list_all()],
        "jobs": [{"id": j["id"], "status": j["status"], "progress": j.get("progress") or 0, "message": j.get("message"),
                  **{k: (j.get("payload") or {}).get(k) for k in ("prompt", "model", "count", "width", "height")}}
                 for j in reversed(jobs)],
        "models": _models(),
        "limits": {"count": images.MAX_COUNT, "refs": qwen.MAX_REFS, "min_side": images.MIN_SIDE,
                   "max_side": images.MAX_SIDE, "max_pixels": images.MAX_PIXELS, "steps": images.MAX_STEPS,
                   "cfg": images.MAX_CFG, "default_steps": qwen.STEPS},
    }


@router.get("/images")
def list_images() -> dict[str, Any]:
    return library()


@router.get("/images/models")
def models() -> dict[str, Any]:
    """Which of the models ComfyUI has (``available`` is None when ComfyUI isn't reachable)."""
    url = render.comfy_url()
    c = ComfyClient(url, timeout=4)
    try:
        offered: list[str] | None = c.options("UNETLoader", "unet_name")
    except (PodsmithError, httpx.HTTPError, ValueError, KeyError):
        offered = None
    finally:
        c.close()
    return {"comfy_url": url, "reachable": offered is not None,
            "models": [{**m, "available": None if offered is None else m["file"] in offered} for m in _models()]}


@router.post("/images/generate")
def generate(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    params = images.request(body)
    job_id = queue.enqueue(JOB, params, priority=6)
    return {"job_id": job_id, **library()}


@router.post("/images/import")
async def import_image(file: UploadFile = File(...)) -> dict[str, Any]:
    folder = images.folder(services().cfg.data_dir)
    raw = await _save_upload(file, folder, f".import-{new_id()}", IMAGE_EXT, "The image")
    try:
        img = images.import_file(raw, services().cfg.data_dir, file.filename or "")
    finally:
        raw.unlink(missing_ok=True)
    return {"image": _view(img), **library()}


@router.delete("/images/{iid}")
def delete_image(iid: str) -> dict[str, Any]:
    images.delete(iid)
    return library()


@router.post("/images/{iid}/use")
def use_image(iid: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Copy the picture into a video (``target: video``, ``sequence_id``, optional ``segment_id`` of a shot start) or
    onto a character (``target: character``, ``character_id``, or ``name`` for a new one)."""
    return ok(message=images.use(iid, body, services().cfg.data_dir))
