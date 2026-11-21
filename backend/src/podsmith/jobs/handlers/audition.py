"""audition job: render one line on several engines side by side (MASTER_PROMPT §12 Phase 5.5)."""

from __future__ import annotations

from typing import Any

from ... import files, projects
from ...errors import PodsmithError
from ...voices import service as voices
from ..scheduler import JobContext, handler
from .synthesize import default_seed, run_qa, synthesize_text


@handler("audition")
def audition(ctx: JobContext) -> dict[str, Any]:
    s = ctx.services
    line = projects.get_line(ctx.payload["line_id"])
    speaker = projects.get_speaker(line["speaker_id"]) if line.get("speaker_id") else None
    if not speaker or not speaker.get("voice_id"):
        raise PodsmithError("NO_VOICE", "Assign a voice to this speaker first", 400)
    voice = voices.get_row(speaker["voice_id"])
    ref = voices.voice_ref(voice)
    engines = [e for e in ctx.payload.get("engines") or [] if s.registry.available(e)]
    if not engines:
        engines = [e["id"] for e in s.registry.list()
                   if e["kind"] == "tts" and e["status"] in ("available", "running") and (e.get("capabilities") or {}).get("clone")]
    out_dir = s.cfg.sub("cache", "audition", ctx.id)
    results = []
    seed = int(line["seed"] if line.get("seed") is not None else default_seed(line["id"]))
    for i, engine_id in enumerate(engines):
        ctx.check_cancelled()
        ctx.progress(i / max(1, len(engines)), f"Rendering on {engine_id}…")
        out = out_dir / f"{engine_id}.wav"
        try:
            res = synthesize_text(s, engine_id, ref, line["text"], line.get("delivery"), seed, out,
                                  check=ctx.check_cancelled, defaults=voice.get("default_delivery"))
            qa, words = run_qa(s, engine_id, line["text"], res["audio"], out, res["post_speed"])
            results.append({"engine": engine_id, "path": str(out), "url": files.url_for(out), "duration_ms": res["duration_ms"],
                            "rtf": round(res["rtf"], 3), "qa": qa.to_dict(), "warnings": res["warnings"], "words": words,
                            "model": res["model"], "engine_version": res["engine_version"], "seed": seed})
        except PodsmithError as e:
            results.append({"engine": engine_id, "error": e.message})
    return {"line_id": line["id"], "results": results}
