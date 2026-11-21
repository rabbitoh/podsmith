"""selftest job: synthesize a fixed sentence with an engine and record RTF / VRAM."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import numpy as np
from podsmith_engine_sdk.audio import write_wav
from podsmith_engine_sdk.protocol import DesignRequest, SynthRequest, VoiceRef

from ... import files
from ...util.hashing import sha256_file
from ..scheduler import JobContext, handler

SELFTEST_TEXT = "G'day! This is the Podsmith self-test. If you can hear this clearly, the engine is working."
DESIGN_PROMPT = "A friendly Australian woman in her thirties with a warm, clear voice and a natural conversational pace."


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
        ctx.progress(0.1, "Loading tools…")
        client = s.gpu.ensure(engine_id, manifest.default_model)
        result["health"] = client.health()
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
        fixture = s.cfg.resources / "backend" / "tests" / "fixtures" / "anchor_en_au.wav"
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
    return result
