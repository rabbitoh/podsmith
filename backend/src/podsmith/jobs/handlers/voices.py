"""Voice jobs: clean_voice (Flow A), design_voice (Flow B), preview."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import numpy as np
from podsmith_engine_sdk.protocol import (
    DenoiseRequest,
    DesignRequest,
    SeparateRequest,
    SynthRequest,
    TranscribeRequest,
)

from ... import files
from ...audio import ffmpeg
from ...audio import io as aio
from ...audio.loudness import level_to
from ...db import seed
from ...errors import PodsmithError
from ...events import bus
from ...util.ids import new_id
from ...voices import drafts
from ...voices import service as voices
from ...voices.segment import WordT, best_window, energy_window
from ..scheduler import JobContext, handler
from .synthesize import synthesize_text

log = logging.getLogger("podsmith.voices")

MIN_SECONDS = 3.0
MUSIC_THRESHOLD_DB = -30.0


def _combine_uploads(d: Path) -> Path:
    uploads = sorted((d / "uploads").iterdir())
    if not uploads:
        raise PodsmithError("NO_AUDIO", "No audio was uploaded", 400)
    parts: list[np.ndarray] = []
    for i, src in enumerate(uploads):
        wav = d / f"upload_{i}.wav"
        try:
            ffmpeg.to_wav(src, wav, aio.SR, 1)
        except PodsmithError as e:
            raise PodsmithError("UNSUPPORTED_AUDIO", f"Could not read '{src.name}'. Supported: WAV, MP3, M4A, FLAC, OGG, WebM.", 400) from e
        x, _ = aio.read(wav)
        parts.append(x)
        parts.append(np.zeros(int(aio.SR * 0.3), np.float32))
    combined = np.concatenate(parts[:-1]) if parts else np.zeros(0, np.float32)
    out = d / "original.wav"
    aio.write(out, combined)
    return out


@handler("clean_voice")
def clean_voice(ctx: JobContext) -> dict[str, Any]:
    s = ctx.services
    d = drafts.path(s.cfg.data_dir, ctx.payload["draft_id"])
    state = drafts.load_state(d)
    steps = {**drafts.DEFAULT_STEPS, **(ctx.payload.get("steps") or state.get("steps") or {})}
    region = ctx.payload.get("region")  # optional manual anchor window [start_s, end_s]
    warnings: list[str] = []
    results: list[dict[str, Any]] = []

    ctx.progress(0.05, "Converting audio…")
    original = d / "original.wav" if (d / "original.wav").exists() and not ctx.payload.get("reconvert") else _combine_uploads(d)
    x, sr = aio.read(original)
    total_s = len(x) / sr
    if total_s < MIN_SECONDS:
        raise PodsmithError("AUDIO_TOO_SHORT", f"Need at least {MIN_SECONDS:.0f} seconds of speech (got {total_s:.1f} s).", 400)
    if total_s > 600:
        warnings.append("Audio longer than 10 minutes; only the first 10 minutes are used.")
        x = x[: sr * 600]
        aio.write(original, x)
    results.append({"step": "convert", "enabled": True, "path": str(original), "note": f"{total_s:.1f} s, 48 kHz mono"})

    tools = s.tools()
    if tools is None:
        warnings.append("Tools engine not installed: vocal isolation, AI denoise and auto-transcription were skipped.")
    current = original
    music_detected = False

    # vocal isolation
    isolate = steps.get("isolate", "auto")
    if tools is not None and isolate in (True, "auto"):
        ctx.check_cancelled()
        ctx.progress(0.15, "Isolating voice from music/background…")
        s.gpu.ensure(s.tools_engine_id(), "separator")
        sep = tools.separate(SeparateRequest(path=str(current), out_dir=str(d / "sep")))
        music_detected = (sep.instrumental_rms_db or -120) > MUSIC_THRESHOLD_DB
        use = isolate is True or music_detected
        vocals = d / "isolated.wav"
        if use:
            ffmpeg.to_wav(sep.vocals_path, vocals, aio.SR, 1)
            current = vocals
        results.append({"step": "isolate", "enabled": use, "path": str(vocals) if use else None,
                        "note": "music/background detected" if music_detected else "no music detected"})
    else:
        results.append({"step": "isolate", "enabled": False, "note": "off" if tools else "tools not installed"})

    # denoise
    if steps.get("denoise"):
        ctx.check_cancelled()
        ctx.progress(0.4, "Removing background noise…")
        out = d / "denoised.wav"
        if tools is not None:
            tools.denoise(DenoiseRequest(path=str(current), out_path=str(out), atten_lim_db=18.0))
            note = "DeepFilterNet3 (18 dB limit)"
        else:
            ffmpeg.to_wav(current, out, aio.SR, 1, extra_filters=["afftdn=nr=12:nf=-40"])
            note = "FFmpeg spectral denoise (fallback)"
        current = out
        results.append({"step": "denoise", "enabled": True, "path": str(out), "note": note})
    else:
        results.append({"step": "denoise", "enabled": False})

    y, _ = aio.read(current)
    if steps.get("trim"):
        ctx.progress(0.55, "Trimming silences…")
        y, _, _ = aio.trim_silence(y, sr, pad_ms=150)
        y = aio.collapse_silences(y, sr, max_ms=700, keep_ms=300)
        results.append({"step": "trim", "enabled": True, "note": "edges trimmed, long pauses shortened"})
    if steps.get("normalize"):
        y, gain = level_to(y, sr, -20.0, max_gain_db=24.0)
        results.append({"step": "normalize", "enabled": True, "note": f"-20 LUFS ({gain:+.1f} dB)"})
    clip_ratio = aio.clipping_ratio(y)
    if clip_ratio > 0.001:
        warnings.append("The recording clips (distorts) in places; a cleaner recording will clone better.")
    cleaned = d / "cleaned.wav"
    aio.write(cleaned, y)

    # transcription + anchor selection
    ctx.check_cancelled()
    transcript, words = "", []
    if tools is not None:
        ctx.progress(0.7, "Transcribing…")
        s.gpu.ensure(s.tools_engine_id(), "whisper")
        tr = tools.transcribe(TranscribeRequest(path=str(cleaned), language="en", word_timestamps=True))
        transcript = tr.text
        words = [WordT(w.word, w.start, w.end) for w in tr.words]
    duration = len(y) / sr
    if region:
        a_start, a_end = float(region[0]), float(region[1])
        a_text = " ".join(w.word for w in words if w.start >= a_start - 0.05 and w.end <= a_end + 0.05)
    elif words:
        win = best_window(words, duration)
        a_start, a_end, a_text = win.start, win.end, win.text
    else:
        a_start, a_end = energy_window(y, sr, 10.0)
        a_text = ""
    anchor = y[int(a_start * sr) : int(a_end * sr)]
    anchor = aio.fade(anchor, sr, 10, 30)
    aio.write(d / "anchor.wav", anchor)
    if words and len(words) < 3:
        warnings.append("Very little speech was detected — check the recording.")

    state.update({
        "status": "cleaned", "steps": steps, "step_results": results, "warnings": warnings,
        "music_detected": music_detected, "transcript": transcript, "anchor_transcript": a_text,
        "anchor_start_s": round(a_start, 3), "anchor_end_s": round(a_end, 3), "duration_s": round(duration, 3),
        "words": [w.__dict__ for w in words],
    })
    drafts.save_state(d, state)
    ctx.progress(1.0, "Done")
    return {"draft_id": ctx.payload["draft_id"]}


@handler("design_voice")
def design_voice(ctx: JobContext) -> dict[str, Any]:
    s = ctx.services
    engine_id = ctx.payload["engine"]
    manifest = s.registry.manifest(engine_id)
    if not manifest.capabilities.design:
        raise PodsmithError("ENGINE_NO_DESIGN", f"{manifest.name} cannot design voices", 400)
    design_model = next((m.id for m in manifest.models if m.role == "design"), manifest.default_model)
    ctx.progress(0.1, "Loading voice design model…")
    client = s.gpu.ensure(engine_id, design_model)
    n = int(ctx.payload.get("n", 3))
    out_dir = s.cfg.sub("cache", "designs", ctx.id)
    text = ctx.payload.get("text") or seed.get_setting("audition_text")
    base_seed = int(ctx.payload.get("seed", np.random.default_rng().integers(1, 2**31 - 1)))
    ctx.progress(0.3, f"Designing {n} candidate voice{'s' if n > 1 else ''}…")
    results = client.design(DesignRequest(description=ctx.payload["description"], text=text, n=n, seed=base_seed,
                                          out_dir=str(out_dir), model=design_model,
                                          variation=ctx.payload.get("variation") or "balanced"))
    candidates = []
    for i, r in enumerate(results):
        ingested = out_dir / f"cand_{i + 1}_48k.wav"
        aio.ingest(r.out_path, ingested)
        audio, sr = aio.read(ingested)
        audio, _, _ = aio.trim_silence(audio, sr, 60)
        audio, _ = level_to(audio, sr, -20.0, 12.0)
        aio.write(ingested, aio.fade(audio, sr, 5, 20))
        candidates.append({"index": i, "path": str(ingested), "url": files.url_for(ingested), "seed": r.seed})
    return {"engine": engine_id, "description": ctx.payload["description"], "text": text, "candidates": candidates}


@handler("preview")
def preview(ctx: JobContext) -> dict[str, Any]:
    s = ctx.services
    v = voices.get_row(ctx.payload["voice_id"])
    engine_id = ctx.payload.get("engine") or v["default_engine"]
    text = ctx.payload.get("text") or seed.get_setting("audition_text")
    out = Path(v["anchor_path"]).parent / f"preview-{engine_id}.wav"
    ctx.progress(0.2, f"Rendering preview with {engine_id}…")
    res = synthesize_text(s, engine_id, voices.voice_ref(v), text, {}, seed=1234, out_path=out,
                          check=ctx.check_cancelled)
    voices.set_preview(v["id"], out)
    return {"voice_id": v["id"], "url": files.url_for(out), "warnings": res["warnings"], "engine": engine_id}


STARTER_VOICES = [
    ("Aussie host — Mia", "en-AU", "A warm, friendly Australian woman in her thirties with a clear, relaxed voice and a natural "
     "conversational pace, speaking with a natural Australian English accent."),
    ("Aussie host — Jack", "en-AU", "An easy-going Australian man in his late thirties with a slightly gravelly, warm voice and a "
     "laid-back pace, speaking with a natural broad Australian English accent."),
    ("British narrator — Eleanor", "en-GB", "A composed British woman in her forties with a smooth, articulate voice and a measured "
     "pace, speaking with a natural Southern British English accent."),
    ("American guest — Marcus", "en-US", "An energetic American man in his thirties with a bright, confident voice and a quick pace, "
     "speaking with a natural General American accent."),
]


@handler("starter_voices")
def starter_voices(ctx: JobContext) -> dict[str, Any]:
    """First-run helper: design four starter voices and save candidate 1 of each."""
    s = ctx.services
    engine_id = ctx.payload.get("engine", "qwen3")
    manifest = s.registry.manifest(engine_id)
    design_model = next((m.id for m in manifest.models if m.role == "design"), manifest.default_model)
    client = s.gpu.ensure(engine_id, design_model)
    text = seed.get_setting("audition_text")
    created = []
    for i, (name, accent, desc) in enumerate(STARTER_VOICES):
        ctx.check_cancelled()
        ctx.progress(i / len(STARTER_VOICES), f"Designing {name}…")
        out_dir = s.cfg.sub("cache", "designs", f"{ctx.id}-{i}")
        res = client.design(DesignRequest(description=desc, text=text, n=1, seed=4242 + i, out_dir=str(out_dir), model=design_model))
        ingested = out_dir / "starter_48k.wav"
        aio.ingest(res[0].out_path, ingested)
        audio, sr = aio.read(ingested)
        audio, _, _ = aio.trim_silence(audio, sr, 60)
        audio, _ = level_to(audio, sr, -20.0, 12.0)
        aio.write(ingested, aio.fade(audio, sr, 5, 20))
        v = voices.create(s.cfg.data_dir, name=name, kind="designed", anchor_src=ingested, anchor_transcript=text,
                          default_engine=seed.get_setting("default_engine", engine_id), consent_source="designed",
                          description=desc, accent=accent, tags=["starter"], design_engine=engine_id, design_seed=4242 + i)
        voices.set_preview(v["id"], Path(v["anchor_path"]))
        created.append(v["id"])
    seed.put_settings({"starter_voices_offered": True})
    return {"voices": created}


def design_candidate_path(s: Any, job: dict[str, Any], index: int) -> Path:
    cands = (job.get("result") or {}).get("candidates") or []
    for c in cands:
        if int(c["index"]) == int(index):
            return Path(c["path"])
    raise PodsmithError("CANDIDATE_NOT_FOUND", "Design candidate not found", 404)


__all__ = ["clean_voice", "design_voice", "preview", "design_candidate_path", "new_id"]


# Expose the synth request type for tests that build requests manually.
_ = SynthRequest


@handler("apply_effects")
def apply_effects(ctx: JobContext) -> dict[str, Any]:
    """Render effected copies of every selected take voiced by this voice (after its effects change)."""
    from ...audio import effects as fxmod
    from ...db import database

    voice_id = ctx.payload["voice_id"]
    fx = fxmod.from_dict(voices.get_row(voice_id).get("effects"))
    with database.connect() as conn:
        rows = conn.execute(
            "SELECT t.path, l.project_id, l.id AS line_id FROM takes t JOIN lines l ON l.selected_take_id = t.id"
            " JOIN speakers s ON s.id = l.speaker_id WHERE s.voice_id = ?", (voice_id,)).fetchall()
    projects_touched: set[str] = set()
    for i, r in enumerate(rows):
        ctx.check_cancelled()
        if fx.is_active():
            fxmod.ensure_fx(Path(r["path"]), fx)
        projects_touched.add(r["project_id"])
        if i % 20 == 0:
            ctx.progress(i / max(1, len(rows)), f"Applying voice effects ({i}/{len(rows)})")
    for pid in projects_touched:
        bus.publish("line.status", project_id=pid, line_id=None, status="effects")
    return {"takes": len(rows), "active": fx.is_active(), "effects": fxmod.to_dict(fx)}
