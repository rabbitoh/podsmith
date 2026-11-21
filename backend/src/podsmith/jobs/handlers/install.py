"""install_engine job: uv sync + model download for an engine worker."""

from __future__ import annotations

from typing import Any

from ..scheduler import JobContext, handler


@handler("install_engine")
def install_engine(ctx: JobContext) -> dict[str, Any]:
    engine_id = ctx.payload["engine"]
    s = ctx.services
    s.gpu.forget_engine(engine_id)
    s.registry.stop(engine_id)
    s.registry.install(engine_id, ctx.progress)
    return {"engine": s.registry.describe(engine_id)}
