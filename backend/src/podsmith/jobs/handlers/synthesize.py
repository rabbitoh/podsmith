"""Line synthesis (MASTER_PROMPT §8.5 B/C): delivery + tag mapping, chunking, ingest, QA, retries, takes."""

from __future__ import annotations

import hashlib
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from podsmith_engine_sdk.protocol import SynthRequest, TranscribeRequest, VoiceRef

from ... import files, projects
from ...audio import effects as fxmod
from ...audio import io as aio
from ...audio.loudness import level_to
from ...audio.qa import QaReport, QaThresholds, evaluate
from ...db import seed as settings
from ...engines import delivery as dmod
from ...engines.routing import pick_engine
from ...engines.tags import map_tags
from ...errors import PodsmithError
from ...events import bus
from ...script import cues as cuemod
from ...services import Services
from ...util.hashing import sha256_obj
from ...util.ids import new_id
from ...voices import service as voices
from ...voices.segment import split_sentences
from .. import queue
from ..scheduler import JobContext, handler

log = logging.getLogger("podsmith.synth")


def clone_model(s: Services, engine_id: str) -> str:
    m = s.registry.manifest(engine_id)
    return next((x.id for x in m.models if x.role == "clone"), m.default_model)


def synthesize_text(s: Services, engine_id: str, voice: VoiceRef, text: str, delivery_raw: dict[str, Any] | None,
                    seed: int, out_path: Path, params: dict[str, Any] | None = None,
                    check: Callable[[], None] | None = None, defaults: dict[str, Any] | None = None) -> dict[str, Any]:
    """Render text with one engine into a 48 kHz mono take at out_path (trimmed, faded, leveled)."""
    manifest = s.registry.manifest(engine_id)
    caps = manifest.capabilities
    if not caps.clone:
        raise PodsmithError("ENGINE_NO_CLONE", f"{manifest.name} cannot render cloned voices", 400)
    plans, warnings, d, post_speed = plan_chunks(text, delivery_raw, defaults, caps, manifest.name)
    model = clone_model(s, engine_id)
    client = s.gpu.ensure(engine_id, model)
    tmp_dir = out_path.parent / ".raw"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    pieces: list[tuple[np.ndarray, int]] = []
    t0 = time.time()
    engine_warnings: list[str] = []
    for i, cp in enumerate(plans):
        if check:
            check()
        raw = tmp_dir / f"{out_path.stem}_{i}.wav"
        res = client.synthesize(SynthRequest(text=cp.text, voice=voice, delivery=cp.delivery, seed=seed + i,
                                             model=model, params=params or {}, out_path=str(raw)))
        engine_warnings += res.warnings
        ingested = tmp_dir / f"{out_path.stem}_{i}_48k.wav"
        aio.ingest(raw, ingested, speed=cp.post_speed)
        x, _ = aio.read(ingested)
        x, _, _ = aio.trim_silence(x, aio.SR, 40)
        pieces.append((x, cp.pause_before_ms))
        _move_mock_sidecar(raw, ingested)
        raw.unlink(missing_ok=True)
    elapsed = time.time() - t0
    audio = join_pieces(pieces)
    audio = aio.fade(audio, aio.SR, 5, 5)
    audio, gain = level_to(audio, aio.SR, -20.0, 6.0)
    aio.write(out_path, audio)
    _merge_mock_sidecars(tmp_dir, out_path, len(plans))
    for p in tmp_dir.glob(f"{out_path.stem}_*"):
        p.unlink(missing_ok=True)
    dur_ms = int(len(audio) * 1000 / aio.SR)
    for w in engine_warnings:
        if w not in warnings:
            warnings.append(w)
    return {"duration_ms": dur_ms, "warnings": warnings, "model": model, "engine_version": manifest.version,
            "delivery": d.model_dump(), "post_speed": post_speed, "elapsed_s": elapsed,
            "rtf": elapsed / max(0.001, dur_ms / 1000), "audio": audio, "gain_db": gain}


@dataclass
class ChunkPlan:
    text: str
    delivery: Any  # engine-side Delivery (speed may be moved to post-processing)
    post_speed: float
    pause_before_ms: int = 0


def plan_chunks(text: str, delivery_raw: dict[str, Any] | None, defaults: dict[str, Any] | None, caps: Any,
                engine_name: str) -> tuple[list[ChunkPlan], list[str], Any, float]:
    """Split a line at its delivery cues ([slower, deliberate], [pause] …), then into engine-sized chunks.

    Returns the chunks, warnings, the delivery of the first stretch (recorded on the take) and the overall speed
    (weighted by text length, for QA's speaking-rate checks)."""
    segs = cuemod.segments(text) or [cuemod.Segment(text, {}, 0)]
    plans: list[ChunkPlan] = []
    warnings: list[str] = []
    first = None
    weighted, total = 0.0, 0
    for seg in segs:
        d = dmod.normalize({**(delivery_raw or {}), **seg.patch}, defaults)
        first = first or d
        d_engine, post_speed = dmod.split_speed(d, caps)
        seg_text, dropped = map_tags(seg.text, caps.nonverbal_tags)
        for w in [f"tag [{t}] not supported by {engine_name}; dropped" for t in dropped] + dmod.delivery_warnings(d, caps):
            if w not in warnings:
                warnings.append(w)
        weighted += d.speed * max(1, len(seg_text))
        total += max(1, len(seg_text))
        pause = seg.pause_before_ms
        for chunk in split_sentences(seg_text, caps.max_chars) or [seg_text]:
            plans.append(ChunkPlan(chunk, d_engine, post_speed, pause))
            pause = 0
    if not any(cp.text.strip() for cp in plans):
        raise PodsmithError("NOTHING_TO_SAY", "There are no words to speak: text in [brackets] is never spoken, and "
                            f"{engine_name} can't voice the tags left", 400)
    kept: list[ChunkPlan] = []  # drop stretches that were only tags the engine can't voice
    carry = 0
    for cp in plans:
        if cp.text.strip():
            cp.pause_before_ms += carry
            carry = 0
            kept.append(cp)
        else:
            carry += cp.pause_before_ms
    return kept, warnings, first, weighted / max(1, total)


def join_pieces(pieces: list[tuple[np.ndarray, int]]) -> np.ndarray:
    """Crossfade consecutive chunks; where a cue asked for a pause, insert that much silence instead."""
    out: np.ndarray | None = None
    for x, pause_ms in pieces:
        gap = np.zeros(int(aio.SR * pause_ms / 1000), dtype=x.dtype)
        if out is None:
            out = np.concatenate([gap, x]) if pause_ms else x
        elif pause_ms:
            out = np.concatenate([aio.fade(out, aio.SR, 0, 20), gap, aio.fade(x, aio.SR, 20, 0)])
        else:
            out = aio.crossfade_concat([out, x], aio.SR, 60)
    assert out is not None
    return out


def _move_mock_sidecar(raw: Path, ingested: Path) -> None:
    side = Path(str(raw) + ".mock.json")
    if side.exists():
        side.replace(Path(str(ingested) + ".mock.json"))


def _merge_mock_sidecars(tmp_dir: Path, out_path: Path, n: int) -> None:
    """Mock engine writes the spoken text beside each file; join them for the mock transcriber."""
    import json

    texts = []
    for i in range(n):
        side = tmp_dir / f"{out_path.stem}_{i}_48k.wav.mock.json"
        if side.exists():
            texts.append(json.loads(side.read_text(encoding="utf-8"))["text"])
            side.unlink()
    if texts:
        Path(str(out_path) + ".mock.json").write_text(json.dumps({"text": " ".join(texts)}), encoding="utf-8")


def run_qa(s: Services, engine_id: str, text: str, audio: np.ndarray, take_path: Path, speed: float) -> tuple[QaReport, list[dict[str, Any]] | None]:
    qa_cfg = settings.get_setting("qa", {})
    th = QaThresholds.from_settings(qa_cfg)
    transcript, words = None, None
    if qa_cfg.get("enabled", True):
        tools = s.tools(for_engine=engine_id)
        if tools is not None:
            try:
                tid = s.tools_engine_id(engine_id)
                if tid and tid != "mock":
                    s.gpu.ensure(tid, "whisper")
                tr = tools.transcribe(TranscribeRequest(path=str(take_path), language="en", word_timestamps=True))
                transcript = tr.text
                words = [w.model_dump() for w in tr.words]
            except PodsmithError as e:
                log.warning("QA transcription failed: %s", e.message)
    rep = evaluate(text, audio, aio.SR, transcript, speed=speed, th=th)
    if transcript is None and "wer" in rep.skipped and not qa_cfg.get("enabled", True):
        rep.skipped = ["qa disabled"]
    return rep, words


def default_seed(line_id: str) -> int:
    return int.from_bytes(hashlib.sha256(line_id.encode()).digest()[:3], "little")


def input_hash(engine_id: str, engine_version: str, model: str, anchor_sha: str, text: str, delivery: dict[str, Any],
               seed: int, params: dict[str, Any]) -> str:
    return sha256_obj({"engine": engine_id, "v": engine_version, "model": model, "anchor": anchor_sha,
                       "text": " ".join(text.split()), "delivery": delivery, "seed": seed, "params": params})


def mark_line_error(line_id: str, message: str) -> None:
    try:
        line = projects.get_line(line_id)
    except PodsmithError:
        return
    projects.set_line_status(line_id, "error", error=message)
    bus.publish("line.status", project_id=line["project_id"], line_id=line_id, status="error", error=message)


@dataclass
class Prep:
    """Everything needed to render one line, resolved once."""

    line: dict[str, Any]
    project_id: str
    voice: dict[str, Any]
    ref: VoiceRef
    engine_id: str
    model: str
    version: str
    params: dict[str, Any]
    base_seed: int
    input_hash: str
    take_dir: Path
    force: bool


def prepare(s: Services, line_id: str, payload: dict[str, Any]) -> Prep | dict[str, Any]:
    """Resolve a line for rendering. Returns a Prep, or a result dict when nothing needs rendering."""
    line = projects.get_line(line_id)
    project_id = line["project_id"]
    if line["kind"] not in ("speech", "backchannel"):
        return {"skipped": "not a speech line"}
    if not line["text"].strip():
        projects.set_line_status(line_id, "draft")
        return {"skipped": "empty text"}
    speaker = projects.get_speaker(line["speaker_id"]) if line.get("speaker_id") else None
    if speaker is None or not speaker.get("voice_id"):
        raise PodsmithError("NO_VOICE", "This line's speaker has no voice assigned", 400)
    voice = voices.get_row(speaker["voice_id"])
    ref = voices.voice_ref(voice)
    project = projects.get_project(project_id)
    engine_id = pick_engine(line, speaker, voice, project["settings"], s.registry) or voice["default_engine"]
    if not s.registry.available(engine_id):
        raise PodsmithError("ENGINE_NOT_INSTALLED", f"Engine '{engine_id}' is not installed", 409)
    manifest = s.registry.manifest(engine_id)
    spoken, dropped = map_tags(line["text"], manifest.capabilities.nonverbal_tags)
    if not spoken.strip():  # only [directions] or tags this engine can't voice: the engine would get no text
        why = (f"{manifest.name} can't voice {', '.join(f'[{t}]' for t in dropped)}" if dropped
               else "text in [brackets] is a direction and is never spoken")
        raise PodsmithError("NOTHING_TO_SAY", f"This line has no words to speak ({why}). Add the words, or make it "
                            "a pause, music or sound cue line instead", 400)
    model = clone_model(s, engine_id)
    params = {**(speaker.get("engine_params") or {}), **(payload.get("params") or {})}
    base_seed = payload.get("seed")
    if base_seed is None:
        base_seed = line["seed"] if line.get("seed") is not None else default_seed(line_id)
    d = dmod.normalize(line.get("delivery"), voice.get("default_delivery")).model_dump()
    h = input_hash(engine_id, manifest.version, model, ref.anchor_sha, line["text"], d, int(base_seed), params)
    force = bool(payload.get("force"))
    if not force:
        existing = projects.find_take_by_hash(line_id, h)
        if existing:
            qa = existing.get("qa") or {}
            projects.select_take(line_id, existing["id"], status="ready" if qa.get("passed", True) else "qa_failed")
            bus.publish("line.status", project_id=project_id, line_id=line_id, status="ready", take_id=existing["id"])
            return {"take_id": existing["id"], "cached": True}
    return Prep(line=line, project_id=project_id, voice=voice, ref=ref, engine_id=engine_id, model=model,
                version=manifest.version, params=params, base_seed=int(base_seed), input_hash=h,
                take_dir=s.cfg.sub("projects", project_id, "takes", line_id), force=force)


def _max_retries() -> int:
    qa_cfg = settings.get_setting("qa", {})
    return int(qa_cfg.get("max_retries", 2)) if qa_cfg.get("enabled", True) else 0


def _set_rendering(p: Prep) -> None:
    projects.set_line_status(p.line["id"], "rendering")
    bus.publish("line.status", project_id=p.project_id, line_id=p.line["id"], status="rendering")


def render_single(s: Services, p: Prep, ctx: JobContext, first: dict[str, Any] | None = None) -> dict[str, Any]:
    """Retry loop for one line. `first` is an already-rendered (failed) attempt from a batch."""
    retries = _max_retries()
    best: dict[str, Any] | None = first
    attempts_log: list[dict[str, Any]] = list(first["attempts"]) if first else []
    start = 1 if first else 0
    for attempt in range(start, retries + 1):
        if best is not None and best["qa"].passed:
            break
        ctx.check_cancelled()
        seed_i = p.base_seed + attempt * 7919
        take_id = new_id()
        path = p.take_dir / f"{take_id}.wav"
        ctx.progress(0.1 + 0.8 * attempt / (retries + 1), f"Rendering ({p.engine_id})" + (f" retry {attempt}" if attempt else ""))
        res = synthesize_text(s, p.engine_id, p.ref, p.line["text"], p.line.get("delivery"), seed_i, path, p.params,
                              check=ctx.check_cancelled, defaults=p.voice.get("default_delivery"))
        qa, words = run_qa(s, p.engine_id, p.line["text"], res["audio"], path, res["post_speed"])
        attempts_log.append({"seed": seed_i, "passed": qa.passed, "reasons": qa.reasons})
        cand = {"take_id": take_id, "path": path, "seed": seed_i, "res": res, "qa": qa, "words": words}
        if best is None or qa.score() < best["qa"].score():
            if best is not None:
                Path(best["path"]).unlink(missing_ok=True)
            best = cand
        else:
            path.unlink(missing_ok=True)
    assert best is not None
    best["attempts"] = attempts_log
    return save_take(s, p, best)


def save_take(s: Services, p: Prep, best: dict[str, Any]) -> dict[str, Any]:
    line_id = p.line["id"]
    for leftover in p.take_dir.glob("*.mock.json"):
        if not Path(str(leftover)[: -len(".mock.json")]).exists():
            leftover.unlink(missing_ok=True)
    res = best["res"]
    qa: QaReport = best["qa"]
    qa_dict = qa.to_dict()
    qa_dict["attempts"] = best.get("attempts", [])
    take = {
        "id": best["take_id"], "line_id": line_id, "input_hash": p.input_hash, "engine": p.engine_id,
        "model_id": res["model"], "engine_version": res["engine_version"], "seed": best["seed"],
        "params_json": {"params": p.params, "delivery": res["delivery"], "warnings": res["warnings"],
                        "post_speed": res["post_speed"], "rtf": round(res["rtf"], 3), "batched": res.get("batched", 1)},
        "path": str(best["path"]), "duration_ms": res["duration_ms"], "sample_rate": aio.SR,
        "qa_json": qa_dict, "word_timings_json": best["words"],
    }
    projects.insert_take(take)
    fx = fxmod.from_dict(p.voice.get("effects"))
    if fx.is_active():  # the voice's effects, ready before the UI is told the take exists
        fxmod.ensure_fx(Path(take["path"]), fx)
    line = projects.get_line(line_id)
    prev = projects.get_take(line["selected_take_id"]) if line.get("selected_take_id") else None
    prev_passed = bool(prev and (prev.get("qa") or {}).get("passed", True))
    select = qa.passed or not prev or not prev_passed or p.force
    status = "ready" if qa.passed else "qa_failed"
    if select:
        projects.select_take(line_id, take["id"], status=status, warnings=res["warnings"])
    else:
        projects.set_line_status(line_id, "ready")
    bus.publish("line.status", project_id=p.project_id, line_id=line_id, status=status if select else "ready",
                take_id=take["id"])
    _record_rtf(s, p.engine_id, res["model"], res["rtf"])
    return {"take_id": take["id"], "qa": qa_dict, "url": files.url_for(take["path"]), "selected": select}


def _batchable(s: Services, p: Prep) -> bool:
    caps = s.registry.manifest(p.engine_id).capabilities
    if caps.batch_size <= 1 or p.force or cuemod.has_cues(p.line["text"]):
        return False
    d = dmod.normalize(p.line.get("delivery"), p.voice.get("default_delivery"))
    _, post_speed = dmod.split_speed(d, caps)
    text, _ = map_tags(p.line["text"], caps.nonverbal_tags)
    return len(text) <= caps.max_chars and abs(post_speed - 1.0) < 1e-3


def render_batch(s: Services, preps: list[Prep], ctx: JobContext) -> list[dict[str, Any]]:
    """One engine call for several single-chunk lines, then per-line ingest/QA; failures fall back to retries."""
    engine_id = preps[0].engine_id
    manifest = s.registry.manifest(engine_id)
    caps = manifest.capabilities
    model = preps[0].model
    client = s.gpu.ensure(engine_id, model)
    reqs = []
    meta = []
    for p in preps:
        _set_rendering(p)
        d = dmod.normalize(p.line.get("delivery"), p.voice.get("default_delivery"))
        engine_text, dropped = map_tags(p.line["text"], caps.nonverbal_tags)
        warnings = [f"tag [{t}] not supported by {manifest.name}; dropped" for t in dropped] + dmod.delivery_warnings(d, caps)
        take_id = new_id()
        raw = p.take_dir / ".raw" / f"{take_id}_b.wav"
        raw.parent.mkdir(parents=True, exist_ok=True)
        reqs.append(SynthRequest(text=engine_text, voice=p.ref, delivery=d, seed=p.base_seed, model=model,
                                 params=p.params, out_path=str(raw)))
        meta.append({"take_id": take_id, "raw": raw, "warnings": warnings, "delivery": d})
    ctx.check_cancelled()
    t0 = time.time()
    results = client.synthesize_batch(reqs)
    elapsed = time.time() - t0
    total_audio = sum(r.duration_ms for r in results) / 1000
    outs = []
    for p, m, r in zip(preps, meta, results, strict=True):
        path = p.take_dir / f"{m['take_id']}.wav"
        ingested = p.take_dir / ".raw" / f"{m['take_id']}_48k.wav"
        aio.ingest(m["raw"], ingested)
        _move_mock_sidecar(m["raw"], ingested)
        x, _ = aio.read(ingested)
        x, _, _ = aio.trim_silence(x, aio.SR, 40)
        x = aio.fade(x, aio.SR, 5, 5)
        x, gain = level_to(x, aio.SR, -20.0, 6.0)
        aio.write(path, x)
        side = Path(str(ingested) + ".mock.json")
        if side.exists():
            side.replace(Path(str(path) + ".mock.json"))
        m["raw"].unlink(missing_ok=True)
        ingested.unlink(missing_ok=True)
        warnings = m["warnings"] + [w for w in r.warnings if w not in m["warnings"]]
        dur_ms = int(len(x) * 1000 / aio.SR)
        res = {"duration_ms": dur_ms, "warnings": warnings, "model": model, "engine_version": manifest.version,
               "delivery": m["delivery"].model_dump(), "post_speed": 1.0, "elapsed_s": elapsed,
               "rtf": elapsed / max(0.001, total_audio), "audio": x, "gain_db": gain, "batched": len(preps)}
        qa, words = run_qa(s, engine_id, p.line["text"], x, path, 1.0)
        best = {"take_id": m["take_id"], "path": path, "seed": p.base_seed, "res": res, "qa": qa, "words": words,
                "attempts": [{"seed": p.base_seed, "passed": qa.passed, "reasons": qa.reasons, "batched": len(preps)}]}
        if qa.passed or _max_retries() == 0:
            outs.append(save_take(s, p, best))
        else:
            outs.append(render_single(s, p, ctx, first=best))
    return outs


@handler("synthesize")
def synthesize_line(ctx: JobContext) -> dict[str, Any]:
    s: Services = ctx.services
    prep = prepare(s, ctx.payload["line_id"], ctx.payload)
    if isinstance(prep, dict):
        return prep
    if not _batchable(s, prep):
        _set_rendering(prep)
        return render_single(s, prep, ctx)
    # Claim more queued lines for the same engine and render them in one GPU call.
    batch_size = s.registry.manifest(prep.engine_id).capabilities.batch_size
    extra_jobs = queue.claim_batch("synthesize", prep.engine_id, exclude_id=ctx.id, limit=batch_size - 1)
    preps: list[Prep] = [prep]
    owners: list[dict[str, Any] | None] = [None]
    for job in extra_jobs:
        try:
            p2 = prepare(s, job["payload"]["line_id"], job.get("payload") or {})
        except PodsmithError as e:
            queue.fail(job["id"], e.message, e.code)
            mark_line_error(job["payload"]["line_id"], e.message)
            continue
        if isinstance(p2, dict):
            queue.finish(job["id"], p2)
            continue
        if p2.engine_id != prep.engine_id or p2.model != prep.model or not _batchable(s, p2):
            queue.retry(job["id"])  # put back; it will be processed on its own
            continue
        preps.append(p2)
        owners.append(job)
    try:
        results = render_batch(s, preps, ctx)
    except Exception:
        for job in owners[1:]:
            if job is not None:
                queue.retry(job["id"])
        raise
    for job, res in zip(owners[1:], results[1:], strict=True):
        if job is not None and not queue.is_cancelled(job["id"]):
            queue.finish(job["id"], res)
    return {**results[0], "batched_with": len(preps) - 1}


def _record_rtf(s: Services, engine_id: str, model: str, rtf: float) -> None:
    measured = s.registry.state(engine_id).get("measured", {})
    entry = dict(measured.get(model, {}))
    prev = entry.get("rtf_avg")
    entry["rtf_avg"] = round(rtf if prev is None else prev * 0.8 + rtf * 0.2, 3)
    measured[model] = entry
    try:
        from ...db import seed as seed_mod

        state = seed_mod.get_setting("engine_state", {}) or {}
        cur = state.get(engine_id, {})
        cur["measured"] = measured
        state[engine_id] = cur
        seed_mod.put_settings({"engine_state": state})
    except Exception:
        log.debug("could not record rtf")
