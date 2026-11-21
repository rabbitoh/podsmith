"""selftest job: synthesize a fixed sentence with an engine and record RTF / VRAM."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
from podsmith_engine_sdk.audio import write_wav
from podsmith_engine_sdk.protocol import (
    DesignRequest,
    DialogueRequest,
    DialogueTurn,
    SynthRequest,
    TranscribeRequest,
    VoiceRef,
)

from ... import files
from ...errors import PodsmithError
from ...util.hashing import sha256_file
from ..scheduler import JobContext, handler

SELFTEST_TEXT = "G'day! This is the Podsmith self-test. If you can hear this clearly, the engine is working."
DESIGN_PROMPT = "A friendly Australian woman in her thirties with a warm, clear voice and a natural conversational pace."
# Qwen3 VoiceDesign render of DESIGN_PROMPT / SELFTEST_TEXT (seed 1234); ships with the backend so packaged
# installs self-test with a real voice (anchor_en_au.json records how it was made)
FIXTURE_ANCHOR = Path(__file__).resolve().parents[2] / "fixtures" / "anchor_en_au.wav"
DIALOGUE_TURNS = [("A", "Did the self-test work on your machine?"), ("B", "It did, and the scene sounds clear.")]
MIN_DIALOGUE_MS = 1500


def _fallback_anchor(path: Path) -> VoiceRef:
    sr = 24000
    t = np.arange(int(sr * 2)) / sr
    write_wav(path, 0.05 * np.sin(2 * np.pi * 180 * t), sr)
    return VoiceRef(anchor_path=str(path), anchor_transcript="", anchor_sha=sha256_file(path))


@handler("selftest")
def selftest(ctx: JobContext) -> dict[str, Any]:
    engine_id = ctx.payload["engine"]
    s = ctx.services
    out_dir = s.cfg.sub("cache", "selftest", engine_id)
    manifest = s.registry.manifest(engine_id)
    caps = manifest.capabilities
    result: dict[str, Any] = {"engine": engine_id}

    if caps.tools and not caps.clone:
        result.update(_tools_selftest(ctx, engine_id, out_dir))
        return result

    anchor: VoiceRef | None = None
    design_model = next((m.id for m in manifest.models if m.role == "design"), None)
    if caps.design and design_model:
        ctx.progress(0.1, "Designing a test voice…")
        client = s.gpu.ensure(engine_id, design_model)
        t0 = time.time()
        cands = client.design(DesignRequest(description=DESIGN_PROMPT, text=SELFTEST_TEXT, n=1, seed=1234,
                                            out_dir=str(out_dir / "design"), model=design_model))
        result["design_seconds"] = round(time.time() - t0, 2)
        p = Path(cands[0].out_path)
        anchor = VoiceRef(anchor_path=str(p), anchor_transcript=SELFTEST_TEXT, anchor_sha=sha256_file(p),
                          description=DESIGN_PROMPT)
        result["design_url"] = files.url_for(p)
    if anchor is None:
        fixture = FIXTURE_ANCHOR
        if fixture.exists():
            transcript_file = fixture.with_suffix(".txt")
            anchor = VoiceRef(anchor_path=str(fixture), anchor_sha=sha256_file(fixture),
                              anchor_transcript=transcript_file.read_text(encoding="utf-8").strip()
                              if transcript_file.exists() else "")
        else:
            anchor = _fallback_anchor(out_dir / "tone_anchor.wav")

    if caps.clone:
        ctx.progress(0.5, "Synthesizing test sentence…")
        client = s.gpu.ensure(engine_id, manifest.default_model)
        out = out_dir / "selftest.wav"
        t0 = time.time()
        res = client.synthesize(SynthRequest(text=SELFTEST_TEXT, voice=anchor, seed=42, out_path=str(out),
                                             model=manifest.default_model))
        elapsed = time.time() - t0
        rtf = elapsed / max(0.001, res.duration_ms / 1000)
        result.update({"duration_ms": res.duration_ms, "seconds": round(elapsed, 2), "rtf": round(rtf, 3),
                       "url": files.url_for(out), "warnings": res.warnings})
        measured = s.registry.state(engine_id).get("measured", {})
        entry = dict(measured.get(manifest.default_model, {}))
        entry["rtf"] = round(rtf, 3)
        measured[manifest.default_model] = entry
        s.registry.set_state(engine_id, measured=measured, last_selftest=result)
    elif caps.dialogue_native:
        result.update(_dialogue_selftest(ctx, engine_id, anchor, out_dir))
    elif "design_seconds" in result:  # design-only engine (e.g. Maya1): designing the test voice is the test
        duration_ms = round(sf.info(anchor.anchor_path).duration * 1000)
        if duration_ms < 1000:
            raise PodsmithError("SELFTEST_FAILED", f"designed test voice too short ({duration_ms} ms)", 500)
        result.update({"duration_ms": duration_ms, "url": result["design_url"], "mode": "design"})
        s.registry.set_state(engine_id, last_selftest=result)
    else:
        raise PodsmithError("SELFTEST_UNSUPPORTED", f"{manifest.name} has nothing the self-test can check", 400)
    return result


TOOLS_MAX_WER = 0.3


def _tools_selftest(ctx: JobContext, engine_id: str, out_dir: Path) -> dict[str, Any]:
    """Tools engine: transcribe the shipped fixture voice and check it hears the known sentence."""
    import shutil

    from ...audio.qa import spoken_text, wer

    s = ctx.services
    manifest = s.registry.manifest(engine_id)
    ctx.progress(0.1, "Loading transcription…")
    client = s.gpu.ensure(engine_id, manifest.default_model)
    sample = out_dir / "selftest_anchor.wav"  # a copy, so nothing is ever written beside the shipped fixture
    shutil.copyfile(FIXTURE_ANCHOR, sample)
    ctx.progress(0.5, "Transcribing a test sentence…")
    t0 = time.time()
    tr = client.transcribe(TranscribeRequest(path=str(sample), language="en", word_timestamps=True))
    score = wer(spoken_text(SELFTEST_TEXT), tr.text)
    result = {"transcript": tr.text, "wer": round(score, 3), "seconds": round(time.time() - t0, 2),
              "words": len(tr.words), "health": client.health()}
    if score > TOOLS_MAX_WER or not tr.words:
        raise PodsmithError("SELFTEST_FAILED", f"transcription check failed (WER {score:.2f}): {tr.text!r}", 500)
    s.registry.set_state(engine_id, last_selftest=result)
    return result


def _dialogue_selftest(ctx: JobContext, engine_id: str, anchor: VoiceRef, out_dir: Path) -> dict[str, Any]:
    """Dialogue-only engines (MOSS-TTSD): render a two-turn scene with the fixture voice for both speakers."""
    s = ctx.services
    manifest = s.registry.manifest(engine_id)
    model = next((m.id for m in manifest.models if m.role == "dialogue"), manifest.default_model)
    ctx.progress(0.3, "Rendering a short test scene…")
    client = s.gpu.ensure(engine_id, model)
    out = out_dir / "selftest_scene.wav"
    t0 = time.time()
    res = client.dialogue(DialogueRequest(turns=[DialogueTurn(speaker_key=k, text=t) for k, t in DIALOGUE_TURNS],
                                          speakers={"A": anchor, "B": anchor}, seed=42, model=model, out_path=str(out)))
    elapsed = time.time() - t0
    if res.duration_ms < MIN_DIALOGUE_MS or not out.exists():
        raise PodsmithError("SELFTEST_FAILED", f"test scene too short ({res.duration_ms} ms)", 500)
    rtf = elapsed / max(0.001, res.duration_ms / 1000)
    result = {"duration_ms": res.duration_ms, "seconds": round(elapsed, 2), "rtf": round(rtf, 3),
              "url": files.url_for(out), "warnings": res.warnings, "mode": "dialogue"}
    measured = s.registry.state(engine_id).get("measured", {})
    measured[model] = {**measured.get(model, {}), "rtf": round(rtf, 3)}
    s.registry.set_state(engine_id, measured=measured, last_selftest=result)
    return result
