"""Line synthesis (MASTER_PROMPT §8.5 B/C): delivery + tag mapping, chunking, ingest, QA, retries, takes."""

from __future__ import annotations

import hashlib
import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
from podsmith_engine_sdk.protocol import SynthRequest, TranscribeRequest, VoiceRef

from ... import files, projects
from ...audio import io as aio
from ...audio.loudness import level_to
from ...audio.qa import QaReport, QaThresholds, evaluate
from ...db import seed as settings
from ...engines import delivery as dmod
from ...engines.routing import pick_engine
from ...engines.tags import map_tags
from ...errors import PodsmithError
from ...events import bus
from ...services import Services
from ...util.hashing import sha256_obj
from ...util.ids import new_id
from ...voices import service as voices
from ...voices.segment import split_sentences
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
    d = dmod.normalize(delivery_raw, defaults)
    d_engine, post_speed = dmod.split_speed(d, caps)
    engine_text, dropped = map_tags(text, caps.nonverbal_tags)
    warnings = [f"tag [{t}] not supported by {manifest.name}; dropped" for t in dropped]
    warnings += dmod.delivery_warnings(d, caps)
    model = clone_model(s, engine_id)
    client = s.gpu.ensure(engine_id, model)
    tmp_dir = out_path.parent / ".raw"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    chunks = split_sentences(engine_text, caps.max_chars) or [engine_text]
    pieces: list[np.ndarray] = []
    t0 = time.time()
    engine_warnings: list[str] = []
    for i, chunk in enumerate(chunks):
        if check:
            check()
        raw = tmp_dir / f"{out_path.stem}_{i}.wav"
        res = client.synthesize(SynthRequest(text=chunk, voice=voice, delivery=d_engine, seed=seed + i, model=model,
                                             params=params or {}, out_path=str(raw)))
        engine_warnings += res.warnings
        ingested = tmp_dir / f"{out_path.stem}_{i}_48k.wav"
        aio.ingest(raw, ingested, speed=post_speed)
        x, _ = aio.read(ingested)
        x, _, _ = aio.trim_silence(x, aio.SR, 40)
        pieces.append(x)
        _move_mock_sidecar(raw, ingested)
        raw.unlink(missing_ok=True)
    elapsed = time.time() - t0
    audio = aio.crossfade_concat(pieces, aio.SR, 60) if len(pieces) > 1 else pieces[0]
    audio = aio.fade(audio, aio.SR, 5, 5)
    audio, gain = level_to(audio, aio.SR, -20.0, 6.0)
    aio.write(out_path, audio)
    _merge_mock_sidecars(tmp_dir, out_path, len(chunks))
    for p in tmp_dir.glob(f"{out_path.stem}_*"):
        p.unlink(missing_ok=True)
    dur_ms = int(len(audio) * 1000 / aio.SR)
    for w in engine_warnings:
        if w not in warnings:
            warnings.append(w)
    return {"duration_ms": dur_ms, "warnings": warnings, "model": model, "engine_version": manifest.version,
            "delivery": d.model_dump(), "post_speed": post_speed, "elapsed_s": elapsed,
            "rtf": elapsed / max(0.001, dur_ms / 1000), "audio": audio, "gain_db": gain}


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


@handler("synthesize")
def synthesize_line(ctx: JobContext) -> dict[str, Any]:
    s: Services = ctx.services
    line_id = ctx.payload["line_id"]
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
    model = clone_model(s, engine_id)
    params = {**(speaker.get("engine_params") or {}), **(ctx.payload.get("params") or {})}

    base_seed = ctx.payload.get("seed")
    if base_seed is None:
        base_seed = line["seed"] if line.get("seed") is not None else default_seed(line_id)
    base_seed = int(base_seed)
    d = dmod.normalize(line.get("delivery"), voice.get("default_delivery")).model_dump()
    h = input_hash(engine_id, manifest.version, model, ref.anchor_sha, line["text"], d, base_seed, params)

    if not ctx.payload.get("force"):
        existing = projects.find_take_by_hash(line_id, h)
        if existing:
            qa = existing.get("qa") or {}
            projects.select_take(line_id, existing["id"], status="ready" if qa.get("passed", True) else "qa_failed")
            bus.publish("line.status", project_id=project_id, line_id=line_id, status="ready", take_id=existing["id"])
            return {"take_id": existing["id"], "cached": True}

    projects.set_line_status(line_id, "rendering")
    bus.publish("line.status", project_id=project_id, line_id=line_id, status="rendering")
    qa_cfg = settings.get_setting("qa", {})
    retries = int(qa_cfg.get("max_retries", 2)) if qa_cfg.get("enabled", True) else 0
    take_dir = s.cfg.sub("projects", project_id, "takes", line_id)

    best: dict[str, Any] | None = None
    attempts_log: list[dict[str, Any]] = []
    for attempt in range(retries + 1):
        ctx.check_cancelled()
        seed_i = base_seed + attempt * 7919
        take_id = new_id()
        path = take_dir / f"{take_id}.wav"
        ctx.progress(0.1 + 0.8 * attempt / (retries + 1), f"Rendering ({engine_id})" + (f" retry {attempt}" if attempt else ""))
        res = synthesize_text(s, engine_id, ref, line["text"], line.get("delivery"), seed_i, path, params,
                              check=ctx.check_cancelled, defaults=voice.get("default_delivery"))
        qa, words = run_qa(s, engine_id, line["text"], res["audio"], path, res["post_speed"])
        attempts_log.append({"seed": seed_i, "passed": qa.passed, "reasons": qa.reasons})
        cand = {"take_id": take_id, "path": path, "seed": seed_i, "res": res, "qa": qa, "words": words}
        if best is None or qa.score() < best["qa"].score():
            if best is not None:
                Path(best["path"]).unlink(missing_ok=True)
            best = cand
        else:
            path.unlink(missing_ok=True)
        if qa.passed:
            break
    assert best is not None
    for leftover in take_dir.glob("*.mock.json"):
        if not Path(str(leftover)[: -len(".mock.json")]).exists():
            leftover.unlink(missing_ok=True)

    res = best["res"]
    qa: QaReport = best["qa"]
    qa_dict = qa.to_dict()
    qa_dict["attempts"] = attempts_log
    take = {
        "id": best["take_id"], "line_id": line_id, "input_hash": h, "engine": engine_id, "model_id": res["model"],
        "engine_version": res["engine_version"], "seed": best["seed"],
        "params_json": {"params": params, "delivery": res["delivery"], "warnings": res["warnings"],
                        "post_speed": res["post_speed"], "rtf": round(res["rtf"], 3)},
        "path": str(best["path"]), "duration_ms": res["duration_ms"], "sample_rate": aio.SR,
        "qa_json": qa_dict, "word_timings_json": best["words"],
    }
    projects.insert_take(take)
    prev = projects.get_take(line["selected_take_id"]) if line.get("selected_take_id") else None
    prev_passed = bool(prev and (prev.get("qa") or {}).get("passed", True))
    select = qa.passed or not prev or not prev_passed or bool(ctx.payload.get("force"))
    status = "ready" if qa.passed else "qa_failed"
    if select:
        projects.select_take(line_id, take["id"], status=status, warnings=res["warnings"])
    else:
        projects.set_line_status(line_id, "ready")
    bus.publish("line.status", project_id=project_id, line_id=line_id, status=status if select else "ready",
                take_id=take["id"])
    _record_rtf(s, engine_id, res["model"], res["rtf"])
    return {"take_id": take["id"], "qa": qa_dict, "url": files.url_for(take["path"]), "selected": select}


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
