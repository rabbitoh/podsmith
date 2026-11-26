"""Video sequence routes: image-to-video built one prompted segment at a time, then stitched (see video.sequence)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, File, UploadFile
from starlette.concurrency import run_in_threadpool

from ..audio import ffmpeg
from ..errors import PodsmithError
from ..jobs import queue
from ..video import characters as chars
from ..video import render
from ..video import sequence as sq
from .deps import ok, services
from .video import IMAGE_EXT

router = APIRouter()
AUDIO_EXT = {".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".opus"}
JOB = "sequence_render"
PICTURE_JOB = "sequence_picture"


def _active_jobs(sid: str, type_: str = JOB) -> list[dict[str, Any]]:
    return [j for j in queue.list_jobs(status="queued,running") if j["type"] == type_ and j.get("ref_id") == sid]


def view(sid: str) -> dict[str, Any]:
    seq = sq.get(sid)
    links = sq.chain(seq)
    jobs = _active_jobs(sid)
    pictures = {(j.get("payload") or {}).get("segment_id"): j for j in _active_jobs(sid, PICTURE_JOB)}
    queued = {s for j in jobs for s in (j.get("payload") or {}).get("segment_ids", [])}
    now = sq.rendering_now(sid)
    segs = []
    for ln in links:
        s = ln.seg
        # a ready segment in a job's list was already done by it (or will be skipped): a new take changes the seed
        # before it's queued, so anything still to be generated is never "ready"
        state = ("rendering" if s["id"] == now else "queued" if s["id"] in queued and ln.status != "ready"
                 else ln.status)
        takes = s.get("takes") or []
        clip = sq.is_clip(s)
        own = sq.own_clip(s)
        segs.append({
            "id": s["id"], "index": ln.index, "prompt": s.get("prompt") or "", "duration_s": s["duration_s"],
            "seed": sq.seed_of(seq, s), "seconds": round(sq.seg_frames(s) / sq.FPS, 3),
            "parts": 1 if clip else len(sq.split_keep(sq.keep_frames(s["duration_s"]), sq.part_frames(seq))),
            "source": "clip" if clip else "generate",
            "own": {"name": own.get("name") or "", "has_sound": bool(own.get("audio"))} if own else None,
            "status": ln.status, "state": state, "error": s.get("error"), "start_url": sq.stamped_url(ln.start),
            # an own video always joins by a cut or transition, so it counts as a new shot
            "start": "new" if ln.new_shot or clip else "continue", "image_url": sq.stamped_url(s.get("image_path")),
            "transition": s.get("transition") or "cut", "transition_s": s.get("transition_s") or 1.0,
            "clip_url": sq.stamped_url(own["clip"] if own else None if clip else s.get("clip_path")),
            "last_url": sq.stamped_url(own["last"] if own else None if clip else s.get("last_path")),
            "take_id": s.get("take_id"), "picture_prompt": s.get("picture_prompt") or "",
            "picture_job": {"id": pictures[s["id"]]["id"], "status": pictures[s["id"]]["status"]}
            if s["id"] in pictures else None,
            "takes": [{"id": t["id"], "seed": t["seed"], "created_at": t["created_at"], "prompt": t.get("prompt", ""),
                       "current": ln.hash is not None and t["made_hash"] == ln.hash} for t in takes]})
    todo_s = sum(x["seconds"] for x in segs if x["status"] != "ready" and x["source"] == "generate")
    sound = seq.get("soundtrack_path")
    return {
        "id": seq["id"], "name": seq["name"], "settings": seq["settings"], "updated_at": seq["updated_at"],
        "sizes": [{"value": k, "label": v[2]} for k, v in render.SIZES.items()],
        "image_url": sq.stamped_url(seq.get("image_path")),
        "soundtrack": {"name": _sound_name(sound), "url": sq.stamped_url(sound)}
        if sound and Path(sound).exists() else None,
        "segments": segs,
        "own_sound": any(x["own"] and x["own"]["has_sound"] for x in segs),
        "total_s": round(sq.timeline_frames(links) / sq.FPS, 3),
        "estimated_s": round(todo_s * render.sec_per_s()),
        "jobs": [{"id": j["id"], "status": j["status"], "progress": j.get("progress") or 0, "message": j.get("message"),
                  "segment_ids": (j.get("payload") or {}).get("segment_ids", [])} for j in jobs],
        "exports": sq.exports(sid, services().cfg.data_dir),
        "comfy_url": render.comfy_url(),
        "characters": character_views(),
    }


def character_views() -> list[dict[str, Any]]:
    return [{"id": c["id"], "name": c["name"], "description": c.get("description") or "",
             "image_url": sq.stamped_url(c.get("image_path"))} for c in chars.list_all()]


def _sound_name(path: str) -> str:
    meta = Path(path).with_suffix(".name")
    return meta.read_text(encoding="utf-8").strip() if meta.exists() else Path(path).name


@router.get("/sequences")
def list_sequences() -> list[dict[str, Any]]:
    return sq.list_all()


@router.post("/sequences")
def create_sequence(body: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    seq = sq.create(str(body.get("name") or ""))
    if body.get("size"):
        sq.update(seq["id"], {"size": body["size"]})
    return view(seq["id"])


@router.get("/sequences/{sid}")
def get_sequence(sid: str) -> dict[str, Any]:
    return view(sid)


@router.put("/sequences/{sid}")
def put_sequence(sid: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    sq.update(sid, body)
    return view(sid)


@router.delete("/sequences/{sid}")
def delete_sequence(sid: str) -> dict[str, Any]:
    for j in _active_jobs(sid) + _active_jobs(sid, PICTURE_JOB):
        queue.cancel(j["id"])
    sq.delete(sid, services().cfg.data_dir)
    return ok()


async def _save_upload(file: UploadFile, folder: Path, stem: str, allowed: set[str], what: str) -> Path:
    ext = Path(file.filename or f"{stem}.bin").suffix.lower()
    if ext not in allowed:
        raise PodsmithError("UNSUPPORTED_FILE", f"{what} must be one of {', '.join(sorted(allowed))}", 400)
    raw = folder / f"{stem}.upload{ext}"
    with open(raw, "wb") as out:
        shutil.copyfileobj(file.file, out)
    return raw


@router.post("/sequences/{sid}/image")
async def upload_image(sid: str, file: UploadFile = File(...)) -> dict[str, Any]:
    """The first frame of the video. Replacing it puts every segment out of date (they all start from it)."""
    sq.get(sid)
    sq.set_file(sid, "image", await _save_image(file, sq.root(services().cfg.data_dir, sid)))
    return view(sid)


async def _save_image(file: UploadFile, folder: Path) -> Path:
    """Save an uploaded image as ``folder/image.png``."""
    raw = await _save_upload(file, folder, "image", IMAGE_EXT, "The image")
    dst = folder / "image.png"
    tmp = folder / ".image.png"
    try:
        ffmpeg.run(["-i", str(raw), "-frames:v", "1", str(tmp)])
    except PodsmithError as e:
        raise PodsmithError("UNSUPPORTED_FILE", "That image could not be read", 400) from e
    finally:
        raw.unlink(missing_ok=True)
    tmp.replace(dst)
    return dst


@router.delete("/sequences/{sid}/image")
def delete_image(sid: str) -> dict[str, Any]:
    sq.set_file(sid, "image", None)
    return view(sid)


@router.post("/sequences/{sid}/soundtrack")
async def upload_soundtrack(sid: str, file: UploadFile = File(...)) -> dict[str, Any]:
    """Optional audio laid under the stitched video (trimmed or padded with silence to the picture's length)."""
    sq.get(sid)
    folder = sq.root(services().cfg.data_dir, sid)
    raw = await _save_upload(file, folder, "soundtrack", AUDIO_EXT, "The soundtrack")
    try:
        sq.probe_ok(raw)
    except PodsmithError:
        raw.unlink(missing_ok=True)
        raise
    dst = folder / f"soundtrack{raw.suffix}"  # set_file removes a previous soundtrack with another extension
    raw.replace(dst)
    dst.with_suffix(".name").write_text(file.filename or dst.name, encoding="utf-8")
    sq.set_file(sid, "soundtrack", dst)
    return view(sid)


@router.delete("/sequences/{sid}/soundtrack")
def delete_soundtrack(sid: str) -> dict[str, Any]:
    seq = sq.get(sid)
    if seq.get("soundtrack_path"):
        Path(seq["soundtrack_path"]).with_suffix(".name").unlink(missing_ok=True)
    sq.set_file(sid, "soundtrack", None)
    return view(sid)


@router.post("/sequences/{sid}/segments")
def add_segment(sid: str, body: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    sq.get(sid)
    seg_id = sq.add_segment(sid, body.get("after_id"), str(body.get("prompt") or ""),
                            float(body["duration_s"]) if body.get("duration_s") is not None else None,
                            start=body.get("start") or "continue", transition=body.get("transition") or "cut")
    if body.get("source"):  # "clip": a segment for your own video
        sq.update_segment(seg_id, {"source": body["source"]})
    return view(sid)


@router.put("/sequences/{sid}/segments/{seg_id}")
def put_segment(sid: str, seg_id: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    _own(sid, seg_id)
    sq.update_segment(seg_id, body)
    return view(sid)


@router.delete("/sequences/{sid}/segments/{seg_id}")
def delete_segment(sid: str, seg_id: str) -> dict[str, Any]:
    _own(sid, seg_id)
    if sq.rendering_now(sid) == seg_id:
        raise PodsmithError("BUSY", "That segment is being generated; stop the render first", 409)
    sq.delete_segment(seg_id)
    return view(sid)


@router.post("/sequences/{sid}/segments/{seg_id}/image")
async def upload_segment_image(sid: str, seg_id: str, file: UploadFile = File(...)) -> dict[str, Any]:
    """The image a new-shot segment starts from."""
    _own(sid, seg_id)
    folder = sq.root(services().cfg.data_dir, sid, "segments", seg_id)
    sq.set_segment_image(seg_id, await _save_image(file, folder))
    return view(sid)


@router.delete("/sequences/{sid}/segments/{seg_id}/image")
def delete_segment_image(sid: str, seg_id: str) -> dict[str, Any]:
    _own(sid, seg_id)
    sq.set_segment_image(seg_id, None)
    return view(sid)


@router.post("/sequences/{sid}/segments/{seg_id}/clip")
async def upload_segment_clip(sid: str, seg_id: str, file: UploadFile = File(...)) -> dict[str, Any]:
    """Use your own video for this segment, fitted to the video's size and frame rate (its sound is kept)."""
    _own(sid, seg_id)
    if sq.rendering_now(sid) == seg_id:
        raise PodsmithError("BUSY", "That segment is being generated; stop the render first", 409)
    seq = sq.get(sid)
    folder = sq.root(services().cfg.data_dir, sid, "segments", seg_id)
    raw = await _save_upload(file, folder, "clip", sq.CLIP_EXT, "The video")
    try:  # FFmpeg work: off the event loop
        await run_in_threadpool(sq.set_own_clip, seg_id, raw, file.filename or raw.name, seq["settings"]["size"])
    finally:
        raw.unlink(missing_ok=True)  # set_own_clip moves it; this only cleans up when it failed first
    return view(sid)


@router.delete("/sequences/{sid}/segments/{seg_id}/clip")
def delete_segment_clip(sid: str, seg_id: str) -> dict[str, Any]:
    _own(sid, seg_id)
    sq.clear_own_clip(seg_id)
    return view(sid)


@router.post("/sequences/{sid}/segments/{seg_id}/takes/{take_id}/select")
def select_take(sid: str, seg_id: str, take_id: str) -> dict[str, Any]:
    _own(sid, seg_id)
    sq.select_take(seg_id, take_id)
    return view(sid)


def _own(sid: str, seg_id: str) -> None:
    if sq.get_segment(seg_id)["sequence_id"] != sid:
        raise PodsmithError("VALIDATION_ERROR", "segment does not belong to this sequence", 400)


@router.post("/sequences/{sid}/render")
def start_render(sid: str, body: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Generate segments: ``segment_ids`` (default: every one that isn't up to date), plus any earlier segments they
    need a start frame from. ``new_seed`` gives the listed segments a fresh seed first (a different take)."""
    seq = sq.get(sid)
    ids = body.get("segment_ids")
    if ids:
        for seg_id in ids:
            _own(sid, seg_id)
        if body.get("new_seed"):
            if seq["settings"].get("seed_lock"):
                raise PodsmithError("SEED_LOCKED", "The seed is locked for this video: unlock it for a new take", 400)
            for seg_id in ids:
                sq.update_segment(seg_id, {"new_seed": True})
        ids = sq.needed_for(seq, list(ids))
    else:
        ids = [ln.seg["id"] for ln in sq.chain(seq) if ln.status != "ready"]
    ids = [i for i in ids if not sq.is_clip(sq.get_segment(i))]  # own videos aren't generated
    if not ids:
        return {"job_id": None, "nothing_to_do": True, **view(sid)}
    empty = [str(ln.index + 1) for ln in sq.chain(seq) if ln.seg["id"] in ids and not sq.full_prompt(seq, ln.seg)]
    if empty:
        raise PodsmithError("VALIDATION_ERROR", f"Write a prompt for segment {', '.join(empty)} first", 400)
    for seg_id in ids:
        sq.set_error(seg_id, None)
    job_id = queue.enqueue(JOB, {"sequence_id": sid, "segment_ids": ids}, ref_id=sid, priority=6)
    return {"job_id": job_id, **view(sid)}


@router.post("/sequences/{sid}/segments/{seg_id}/picture")
def make_picture(sid: str, seg_id: str, body: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Make a shot's starting picture with Qwen Image from its picture prompt (``picture_prompt`` in the body saves
    it first), with the characters it names as references."""
    _own(sid, seg_id)
    if "picture_prompt" in body:
        sq.update_segment(seg_id, {"picture_prompt": body["picture_prompt"]})
    seq = sq.get(sid)
    sq.shot_start(seq, seg_id)
    if not (sq.get_segment(seg_id).get("picture_prompt") or "").strip():
        raise PodsmithError("VALIDATION_ERROR", "Describe the picture first", 400)
    if any((j.get("payload") or {}).get("segment_id") == seg_id for j in _active_jobs(sid, PICTURE_JOB)):
        raise PodsmithError("BUSY", "That picture is already being made", 409)
    if sq.rendering_now(sid) == seg_id:
        raise PodsmithError("BUSY", "That segment is being generated; wait for it or stop it first", 409)
    job_id = queue.enqueue(PICTURE_JOB, {"sequence_id": sid, "segment_id": seg_id}, ref_id=sid, priority=6)
    return {"job_id": job_id, **view(sid)}


@router.post("/sequences/{sid}/stitch")
def stitch(sid: str) -> dict[str, Any]:
    res = sq.stitch(sid, services().cfg.data_dir)
    return {"result": res, **view(sid)}
