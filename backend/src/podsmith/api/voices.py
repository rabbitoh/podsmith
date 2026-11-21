"""Voice library routes: clone drafts, design, save, preview, CRUD, export/import."""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, File, UploadFile

from .. import files
from ..db import seed
from ..errors import PodsmithError
from ..jobs import queue
from ..jobs.handlers.voices import design_candidate_path
from ..util.ids import new_id
from ..util.paths import safe_filename
from ..voices import drafts
from ..voices import service as voices
from .deps import ok, services

router = APIRouter(prefix="/voices")

ALLOWED_EXT = {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".webm", ".opus", ".aac", ".mp4"}
MAX_UPLOAD = 2 * 1024**3


@router.get("")
def list_voices() -> list[dict[str, Any]]:
    return [voices.to_api(v) for v in voices.list_rows()]


@router.get("/drafts/{draft_id}")
def get_draft(draft_id: str) -> dict[str, Any]:
    return drafts.to_api(drafts.path(services().cfg.data_dir, draft_id))


@router.post("/clone/upload")
async def clone_upload(files_in: list[UploadFile] = File(..., alias="files")) -> dict[str, Any]:
    s = services()
    draft_id, d = drafts.create(s.cfg.data_dir)
    total = 0
    for i, f in enumerate(files_in):
        name = safe_filename(f.filename or f"upload{i}.wav")
        ext = Path(name).suffix.lower() or ".wav"
        if ext not in ALLOWED_EXT:
            drafts.remove(d)
            raise PodsmithError("UNSUPPORTED_AUDIO", f"'{f.filename}' is not a supported audio file "
                                "(WAV, MP3, M4A, FLAC, OGG, WebM).", 400)
        dst = d / "uploads" / f"{i:02d}{ext}"
        with open(dst, "wb") as out:
            while chunk := await f.read(1 << 20):
                total += len(chunk)
                if total > MAX_UPLOAD:
                    drafts.remove(d)
                    raise PodsmithError("UPLOAD_TOO_LARGE", "Upload exceeds 2 GB", 413)
                out.write(chunk)
    job_id = queue.enqueue("clean_voice", {"draft_id": draft_id}, ref_id=draft_id, priority=2, engine="tools")
    return {"draft_id": draft_id, "job_id": job_id}


@router.post("/drafts/{draft_id}/clean")
def reclean(draft_id: str, body: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    drafts.path(services().cfg.data_dir, draft_id)
    payload = {"draft_id": draft_id, "steps": body.get("steps"), "region": body.get("region")}
    job_id = queue.enqueue("clean_voice", payload, ref_id=draft_id, priority=2, engine="tools")
    return {"job_id": job_id}


@router.post("/drafts/{draft_id}/save")
def save_draft(draft_id: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    s = services()
    d = drafts.path(s.cfg.data_dir, draft_id)
    st = drafts.load_state(d)
    anchor = d / "anchor.wav"
    if not anchor.exists():
        raise PodsmithError("DRAFT_NOT_READY", "Audio cleanup has not finished yet", 409)
    consent = body.get("consent_source")
    if consent not in ("self", "consented", "licensed") or not body.get("consent_confirmed"):
        raise PodsmithError("CONSENT_REQUIRED", "Confirm you have the right to clone this voice", 422)
    v = voices.create(
        s.cfg.data_dir, name=body.get("name", ""), kind="cloned", anchor_src=anchor,
        anchor_transcript=body.get("anchor_transcript", st.get("anchor_transcript", "")),
        default_engine=body.get("default_engine") or seed.get_setting("default_engine", "qwen3"),
        consent_source=consent, consent_subject=body.get("consent_subject"), consent_note=body.get("consent_note"),
        description=body.get("description"), accent=body.get("accent"), gender=body.get("gender"),
        age_range=body.get("age_range"), tags=body.get("tags") or [],
        extra_clips=[("original", d / "original.wav", None, None),
                     ("cleaned", d / "cleaned.wav", st.get("transcript"), st.get("steps"))],
    )
    drafts.remove(d)
    job_id = queue.enqueue("preview", {"voice_id": v["id"]}, ref_id=v["id"], priority=3, engine=v["default_engine"])
    return {"voice": voices.to_api(v), "preview_job_id": job_id}


@router.delete("/drafts/{draft_id}")
def discard_draft(draft_id: str) -> dict[str, Any]:
    drafts.remove(drafts.path(services().cfg.data_dir, draft_id))
    return ok()


DESIGN_VARIATIONS = ("similar", "balanced", "wild")


@router.post("/design")
def design(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    s = services()
    description = (body.get("description") or "").strip()
    if len(description) < 8:
        raise PodsmithError("VALIDATION_ERROR", "Describe the voice in a bit more detail", 422)
    engine = body.get("engine") or "qwen3"
    if not s.registry.available(engine):
        raise PodsmithError("ENGINE_NOT_INSTALLED", f"Engine '{engine}' is not installed", 409)
    variation = body.get("variation") or "balanced"
    if variation not in DESIGN_VARIATIONS:
        raise PodsmithError("VALIDATION_ERROR", f"variation must be one of {', '.join(DESIGN_VARIATIONS)}", 422)
    text = (body.get("text") or "").strip() or None  # the sample line candidates speak (default: audition text)
    if text and len(text) > 400:
        raise PodsmithError("VALIDATION_ERROR", "Keep the sample line under 400 characters", 422)
    payload = {"description": description, "engine": engine, "n": int(body.get("n", 3)), "text": text,
               "variation": variation}
    if body.get("seed") is not None:
        payload["seed"] = int(body["seed"])
    job_id = queue.enqueue("design_voice", payload, priority=2, engine=engine)
    return {"job_id": job_id}


@router.post("/design/{job_id}/save")
def save_design(job_id: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    s = services()
    job = queue.get(job_id)
    if job["status"] != "done":
        raise PodsmithError("DESIGN_NOT_READY", "Voice design has not finished", 409)
    res = job.get("result") or {}
    idx = int(body.get("candidate_index", 0))
    src = design_candidate_path(s, job, idx)
    cand = next(c for c in res["candidates"] if int(c["index"]) == idx)
    engine = res["engine"]
    default_engine = body.get("default_engine") or engine
    v = voices.create(
        s.cfg.data_dir, name=body.get("name", ""), kind="designed", anchor_src=src, anchor_transcript=res["text"],
        default_engine=default_engine, consent_source="designed", description=res["description"],
        accent=body.get("accent"), gender=body.get("gender"), age_range=body.get("age_range"),
        tags=body.get("tags") or [], design_engine=engine, design_seed=cand.get("seed"),
    )
    voices.set_preview(v["id"], Path(v["anchor_path"]))
    return {"voice": voices.to_api(voices.get_row(v["id"]))}


@router.post("/starter")
def starter(body: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    engine = body.get("engine") or "qwen3"
    if not services().registry.available(engine):
        raise PodsmithError("ENGINE_NOT_INSTALLED", f"Install {engine} first", 409)
    return {"job_id": queue.enqueue("starter_voices", {"engine": engine}, priority=3, engine=engine)}


@router.post("/import")
async def import_voice(file: UploadFile = File(...)) -> dict[str, Any]:
    s = services()
    tmp = s.cfg.sub("tmp") / f"import-{new_id()}.zip"
    with open(tmp, "wb") as out:
        shutil.copyfileobj(file.file, out)
    try:
        with zipfile.ZipFile(tmp) as z:
            meta = json.loads(z.read("voice.json").decode("utf-8"))
            extract = s.cfg.sub("tmp", f"import-{new_id()}")
            for name in z.namelist():
                if name.endswith("/") or ".." in name or name.startswith(("/", "\\")):
                    continue
                z.extract(name, extract)
    except (zipfile.BadZipFile, KeyError, json.JSONDecodeError) as e:
        raise PodsmithError("BAD_VOICE_PACK", "Not a valid .podsmith-voice file", 400) from e
    finally:
        tmp.unlink(missing_ok=True)
    extra = [(c, extract / f"{c}.wav", None, None) for c in ("original", "cleaned") if (extract / f"{c}.wav").exists()]
    v = voices.create(
        s.cfg.data_dir, name=meta.get("name", "Imported voice"), kind=meta.get("kind", "cloned"),
        anchor_src=extract / "anchor.wav", anchor_transcript=meta.get("anchor_transcript", ""),
        default_engine=meta.get("default_engine", seed.get_setting("default_engine", "qwen3")),
        consent_source=meta.get("consent_source", "licensed"), consent_subject=meta.get("consent_subject"),
        consent_note=meta.get("consent_note"), description=meta.get("description"), accent=meta.get("accent"),
        gender=meta.get("gender"), age_range=meta.get("age_range"), tags=meta.get("tags") or [],
        design_engine=meta.get("design_engine"), design_seed=meta.get("design_seed"), extra_clips=extra,
    )
    if meta.get("effects"):  # character effects travel with the voice
        v = voices.update(v["id"], {"effects": meta["effects"]})
    if (extract / "preview.wav").exists():
        dst = Path(v["anchor_path"]).parent / "preview.wav"
        shutil.copyfile(extract / "preview.wav", dst)
        voices.set_preview(v["id"], dst)
    shutil.rmtree(extract, ignore_errors=True)
    return {"voice": voices.to_api(voices.get_row(v["id"]))}


@router.get("/effects/presets")
def effect_presets() -> list[dict[str, Any]]:
    from ..audio import effects as fxmod

    return fxmod.preset_list()


@router.post("/{voice_id}/effects/preview")
def preview_effects(voice_id: str, body: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Audition effect settings (not saved) on the voice's preview clip, or its reference if it has none."""
    from ..audio import effects as fxmod

    v = voices.get_row(voice_id)
    src = Path(v.get("preview_path") or v["anchor_path"])
    if not src.exists():
        raise PodsmithError("NOT_FOUND", "This voice has no audio to preview", 404)
    fx = fxmod.from_dict(body.get("effects"))
    work = services().cfg.sub("cache", "fx-preview")
    base = work / f"{voice_id}{src.suffix}"
    if not base.exists() or base.stat().st_mtime < src.stat().st_mtime:
        shutil.copyfile(src, base)  # effected copies land in the cache, never beside the voice's own files
    out = fxmod.ensure_fx(base, fx)
    return {"url": files.url_for(out), "active": fx.is_active(), "effects": fxmod.to_dict(fx)}


@router.get("/{voice_id}")
def get_voice(voice_id: str) -> dict[str, Any]:
    return voices.to_api(voices.get_row(voice_id), with_clips=True)


@router.patch("/{voice_id}")
def patch_voice(voice_id: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return voices.to_api(voices.update(voice_id, body))


@router.delete("/{voice_id}")
def delete_voice(voice_id: str) -> dict[str, Any]:
    voices.soft_delete(voice_id)
    return ok()


@router.post("/{voice_id}/restore")
def restore_voice(voice_id: str) -> dict[str, Any]:
    return voices.to_api(voices.restore(voice_id))


@router.post("/{voice_id}/duplicate")
def duplicate_voice(voice_id: str) -> dict[str, Any]:
    return voices.to_api(voices.duplicate(services().cfg.data_dir, voice_id))


@router.post("/{voice_id}/preview")
def preview(voice_id: str, body: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    v = voices.get_row(voice_id)
    engine = body.get("engine") or v["default_engine"]
    job_id = queue.enqueue("preview", {"voice_id": voice_id, "engine": engine, "text": body.get("text")},
                           ref_id=voice_id, priority=2, engine=engine)
    return {"job_id": job_id}


@router.post("/{voice_id}/export")
def export_voice(voice_id: str) -> dict[str, Any]:
    s = services()
    v = voices.get_row(voice_id)
    vdir = Path(v["anchor_path"]).parent
    out_dir = s.cfg.sub("exports", "voices")
    out = out_dir / f"{safe_filename(v['name'], 'voice')}.podsmith-voice"
    meta = {k: v[k] for k in v if k not in ("anchor_path", "preview_path", "deleted_at")}
    meta["format"] = "podsmith-voice/1"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("voice.json", json.dumps(meta, indent=2, ensure_ascii=False))
        z.write(vdir / "anchor.wav", "anchor.wav")
        for name in ("original.wav", "cleaned.wav"):
            if (vdir / name).exists():
                z.write(vdir / name, name)
        if v.get("preview_path") and Path(v["preview_path"]).exists():
            z.write(v["preview_path"], "preview.wav")
    return {"url": files.url_for(out), "path": str(out), "filename": out.name}
