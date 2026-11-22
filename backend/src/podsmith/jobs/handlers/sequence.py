"""sequence_render job: generate video-sequence segments through ComfyUI (see podsmith.video.sequence)."""

from __future__ import annotations

from typing import Any

from ...video import render
from ...video import sequence as sq
from ..scheduler import JobContext, handler


@handler("sequence_render")
def sequence_render(ctx: JobContext) -> dict[str, Any]:
    s = ctx.services
    sid = ctx.payload["sequence_id"]
    # ComfyUI and Podsmith's speech engines share the GPU: stop ours and keep TTS jobs waiting until we're done
    with s.gpu.exclusive():
        s.gpu.eject()
        rc = render.RenderContext(s.cfg.data_dir, ctx.progress, ctx.check_cancelled)
        res = sq.generate(sid, list(ctx.payload.get("segment_ids") or []), s.cfg.data_dir, rc)
    ctx.progress(1.0, "Segments ready")
    return res
