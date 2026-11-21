"""moss_scene job: render a block of lines in one pass on a dialogue-native engine (MASTER_PROMPT §8.8).

The engine returns one clip. Turn timings come from the engine when it reports segments, otherwise from a
word-timestamped transcription of the clip aligned to the turns, otherwise from text length. The same
transcription gives the scene's WER for QA.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

from podsmith_engine_sdk.protocol import DialogueRequest, DialogueTurn, TranscribeRequest

from ... import projects, scenes
from ...audio import io as aio
from ...audio.loudness import level_to
from ...audio.qa import QaThresholds, spoken_text, wer
from ...db import seed as settings
from ...engines.tags import map_tags
from ...errors import PodsmithError
from ...events import bus
from ...services import Services
from ...voices import service as voices
from ..scheduler import JobCancelled, JobContext, handler

log = logging.getLogger("podsmith.scene")


def dialogue_model(s: Services, engine_id: str) -> str:
    m = s.registry.manifest(engine_id)
    return next((x.id for x in m.models if x.role == "dialogue"), m.default_model)


def build_request(s: Services, sc: dict[str, Any], out_path: Path) -> tuple[DialogueRequest, list[dict[str, Any]]]:
    block, speakers, _ = scenes.block_context(sc["project_id"], sc["line_ids"])
    if [ln["id"] for ln in block] != sc["line_ids"]:
        raise PodsmithError("SCENE_STALE", "The script changed since this scene was queued; render it again", 409)
    caps = s.registry.manifest(sc["engine"]).capabilities
    if not caps.dialogue_native:
        raise PodsmithError("ENGINE_NO_DIALOGUE", f"{sc['engine']} cannot render scenes", 400)
    keys = scenes.speaker_keys(block)
    refs = {keys[sid]: voices.voice_ref(voices.get_row(speakers[sid]["voice_id"])) for sid in keys}
    turns = [DialogueTurn(speaker_key=keys[ln["speaker_id"]], text=map_tags(ln["text"], caps.nonverbal_tags)[0])
             for ln in block]
    req = DialogueRequest(turns=turns, speakers=refs, seed=int(sc["seed"]), model=sc["model_id"] or dialogue_model(s, sc["engine"]),
                          out_path=str(out_path))
    return req, block


def transcribe(s: Services, engine_id: str, path: Path) -> tuple[str | None, list[dict[str, Any]] | None]:
    tools = s.tools(for_engine=engine_id)
    if tools is None:
        return None, None
    try:
        tid = s.tools_engine_id(engine_id)
        if tid and tid != "mock":
            s.gpu.ensure(tid, "whisper")
        tr = tools.transcribe(TranscribeRequest(path=str(path), language="en", word_timestamps=True))
        return tr.text, [w.model_dump() for w in tr.words]
    except PodsmithError as e:
        log.warning("scene transcription failed: %s", e.message)
        return None, None


def turn_spans(texts: list[str], engine_segments: list[dict[str, Any]] | None, words: list[dict[str, Any]] | None,
               duration_ms: int) -> tuple[list[tuple[int, int]], str]:
    if engine_segments and len(engine_segments) == len(texts):
        segs = sorted(engine_segments, key=lambda g: g["turn_index"])
        return [(min(int(g["start_ms"]), duration_ms), min(int(g["end_ms"]), duration_ms)) for g in segs], "engine"
    if words:
        spans = scenes.align_turns(texts, words, duration_ms)
        if spans:
            return spans, "transcript"
    return scenes.estimate_segments(texts, duration_ms), "estimate"


@handler("moss_scene")
def render_scene(ctx: JobContext) -> dict[str, Any]:
    s = ctx.services
    sc = scenes.get(ctx.payload["scene_id"])
    pid = sc["project_id"]
    scenes.update(sc["id"], status="rendering", error=None)
    bus.publish("scene.status", project_id=pid, scene_id=sc["id"], status="rendering")
    try:
        result = _render(s, sc, ctx)
    except JobCancelled:
        scenes.update(sc["id"], status="error", error="Cancelled")
        bus.publish("scene.status", project_id=pid, scene_id=sc["id"], status="error")
        raise
    except Exception as e:
        msg = e.message if isinstance(e, PodsmithError) else str(e)
        scenes.update(sc["id"], status="error", error=msg)
        bus.publish("scene.status", project_id=pid, scene_id=sc["id"], status="error", error=msg)
        raise
    bus.publish("scene.status", project_id=pid, scene_id=sc["id"], status="ready")
    return result


def _render(s: Services, sc: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    pid = sc["project_id"]
    out_dir = projects.project_dir(s.cfg.data_dir, pid, "scenes")
    raw = out_dir / f".{sc['id']}_raw.wav"
    final = out_dir / f"{sc['id']}.wav"
    req, block = build_request(s, sc, raw)
    ctx.progress(0.05, f"Rendering scene ({len(block)} lines)…")
    client = s.gpu.ensure(sc["engine"], req.model)
    t0 = time.time()
    res = client.dialogue(req)
    elapsed = time.time() - t0
    ctx.check_cancelled()

    aio.ingest(raw, final)
    side = Path(str(raw) + ".mock.json")  # mock engine: spoken text for the mock transcriber
    if side.exists():
        side.replace(Path(str(final) + ".mock.json"))
    raw.unlink(missing_ok=True)
    x, _ = aio.read(final)
    x, gain = level_to(x, aio.SR, -20.0, 6.0)
    aio.write(final, x)
    duration_ms = int(len(x) * 1000 / aio.SR)

    ctx.progress(0.75, "Checking the scene (transcription)…")
    transcript, words = transcribe(s, sc["engine"], final)
    texts = [ln["text"] for ln in block]
    spans, source = turn_spans(texts, res.segments, words, duration_ms)
    per_turn = scenes.words_by_turn(words, spans) if words and source != "estimate" else [None] * len(block)
    segments = [{"line_id": ln["id"], "start_ms": a, "end_ms": b, "words": tw}
                for ln, (a, b), tw in zip(block, spans, per_turn, strict=True)]

    th = QaThresholds.from_settings(settings.get_setting("qa", {}))
    script = " ".join(spoken_text(t) for t in texts)
    scene_wer = round(wer(script, transcript), 3) if transcript is not None else None
    qa = {"wer": scene_wer, "passed": scene_wer is None or scene_wer <= th.wer_max, "transcript": transcript,
          "rtf": round(elapsed / max(0.001, duration_ms / 1000), 3), "gain_db": round(gain, 2),
          "warnings": list(res.warnings)}
    scenes.update(sc["id"], status="ready", path=str(final), duration_ms=duration_ms, segments=segments,
                  segments_source=source, qa=qa, error=None)
    ctx.progress(1.0, "Scene ready")
    return {"scene_id": sc["id"], "duration_ms": duration_ms, "segments_source": source, "qa": qa}
