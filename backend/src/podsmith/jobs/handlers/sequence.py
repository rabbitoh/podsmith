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


@handler("sequence_picture")
def sequence_picture(ctx: JobContext) -> dict[str, Any]:
    """Make a shot's starting picture with Qwen Image (see podsmith.video.sequence.make_picture)."""
    s = ctx.services
    with s.gpu.exclusive():
        s.gpu.eject()
        ctx.progress(0.1, "Making the picture…")
        res = sq.make_picture(ctx.payload["sequence_id"], ctx.payload["segment_id"], s.cfg.data_dir, ctx.check_cancelled)
    ctx.progress(1.0, "Picture ready")
    return res
