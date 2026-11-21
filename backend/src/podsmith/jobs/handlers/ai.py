"""AI writer jobs: ingest_source, ai_outline, ai_script."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from ...ai import ingest, writer
from ...errors import PodsmithError
from ...events import bus
from ..scheduler import JobContext, handler


@handler("ingest_source")
def ingest_source(ctx: JobContext) -> dict[str, Any]:
    sid = ctx.payload["source_id"]
    src = writer.get_source(sid)
    try:
        title, text = ingest.fetch_url(src["uri"])
        writer.update_source(sid, title=title, text=text, status="ok", error=None)
    except PodsmithError as e:
        writer.update_source(sid, status="error", error=e.message)
        raise
    finally:
        bus.publish("ai.sources", project_id=src["project_id"])
    return {"source_id": sid}


def _provider(ctx: JobContext, run: dict[str, Any]) -> Any:
    cfg = ctx.services.cfg
    key = cfg.unsloth_api_key if run["provider"] == "unsloth" else cfg.anthropic_api_key
    return writer.make_provider(run["provider"], run["model"], key)


@contextmanager
def _gpu_guard(ctx: JobContext, run: dict[str, Any]) -> Iterator[None]:
    """Local LLMs share the GPU: stop the speech engines (models and CUDA contexts) and hold the GPU meanwhile."""
    if run["provider"] not in writer.LOCAL_PROVIDERS:
        yield
        return
    with ctx.services.gpu.exclusive():
        ctx.services.gpu.eject()
        yield


@handler("ai_outline")
def ai_outline(ctx: JobContext) -> dict[str, Any]:
    run = writer.get_run(ctx.payload["run_id"])
    try:
        with _gpu_guard(ctx, run):
            res = writer.run_outline(run["id"], _provider(ctx, run), ctx.services.registry, ctx.progress)
    except PodsmithError as e:
        writer.update_run(run["id"], status="error", error=e.message)
        raise
    bus.publish("ai.run", project_id=run["project_id"], run_id=run["id"])
    return res


@handler("ai_script")
def ai_script(ctx: JobContext) -> dict[str, Any]:
    run = writer.get_run(ctx.payload["run_id"])

    def on_segment(seg_id: str, n: int) -> None:
        bus.publish("line.status", project_id=run["project_id"], line_id=None, status="inserted")
        bus.publish("ai.segment", project_id=run["project_id"], run_id=run["id"], segment_id=seg_id, lines=n)

    try:
        with _gpu_guard(ctx, run):
            res = writer.run_script(run["id"], _provider(ctx, run), ctx.services.registry, ctx.progress,
                                    ctx.check_cancelled, ctx.payload.get("segment_ids"), ctx.payload.get("instruction"),
                                    on_segment)
    except PodsmithError as e:
        writer.update_run(run["id"], status="error", error=e.message)
        raise
    bus.publish("ai.run", project_id=run["project_id"], run_id=run["id"])
    return res
