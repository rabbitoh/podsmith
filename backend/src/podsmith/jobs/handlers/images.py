"""image_generate job: make pictures for the Images page with Qwen Image 2.1 or NoctQ V4 in ComfyUI (see
podsmith.video.images)."""

from __future__ import annotations

from typing import Any

from ...video import images
from ..scheduler import JobContext, handler


@handler("image_generate")
def image_generate(ctx: JobContext) -> dict[str, Any]:
    s = ctx.services
    # ComfyUI and Podsmith's speech engines share the GPU: stop ours and keep TTS jobs waiting until we're done
    with s.gpu.exclusive():
        s.gpu.eject()
        res = images.generate(ctx.payload, s.cfg.data_dir, ctx.check_cancelled, ctx.progress)
    n = len(res["images"])
    ctx.progress(1.0, f"{n} picture{'s' if n != 1 else ''} ready")
    return res
