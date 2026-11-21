"""video_render job: talking-head episode video through ComfyUI (see podsmith.video.render)."""

from __future__ import annotations

from typing import Any

from ... import files, projects
from ...audio.mixer import mix_project
from ...db import database
from ...db.database import dumps, now_iso
from ...util.ids import new_id
from ...util.paths import safe_filename
from ...video import render
from ..scheduler import JobContext, handler
from .export import caption_words, clear_dir, clip_range, job_stamp


@handler("video_render")
def video_render(ctx: JobContext) -> dict[str, Any]:
    s = ctx.services
    pid = ctx.payload["project_id"]
    p = projects.get_project(pid)
    vs = render.video_settings(p)
    lay, _ = projects.layout(pid)
    range_ms = clip_range(ctx.payload["range_ms"], lay.duration_ms) if ctx.payload.get("range_ms") else None
    base = safe_filename(p["name"], "episode")
    out_dir = projects.project_dir(s.cfg.data_dir, pid, "exports", f"{job_stamp(ctx.job)}-{base}-video-{ctx.id[-6:]}")
    clear_dir(out_dir)
    master = out_dir / ".master.wav"
    mix_project(pid, s.cfg.data_dir, master, None, progress=lambda f, m: ctx.progress(0.02 * f, f"Mixing: {m}"),
                range_ms=range_ms, check=ctx.check_cancelled)
    background = vs["mode"] == "background"
    out = out_dir / f"{base}.{'background' if background else 'video'}.mp4"
    # ComfyUI and Podsmith's speech engines share the GPU: stop ours and keep TTS jobs waiting until we're done
    try:
        with s.gpu.exclusive():
            s.gpu.eject()
            rc = render.RenderContext(s.cfg.data_dir, lambda f, m: ctx.progress(0.02 + 0.97 * f, m), ctx.check_cancelled)
            if background:
                res = render.render_background(pid, master, out, vs, rc, caption_words(pid, range_ms), p["name"])
            else:
                res = render.render(pid, master, out, vs, rc, range_ms)
    finally:
        master.unlink(missing_ok=True)
    w, h, _ = render.SIZES[vs["size"]]
    label = "Background video" if background else f"Talking video {w}×{h}"
    outputs = [{"kind": "video", "label": label, "path": str(out), "url": files.url_for(out),
                "filename": out.name}]
    with database.transaction() as conn:
        conn.execute("INSERT INTO exports(id, project_id, preset_json, outputs_json, created_at) VALUES (?,?,?,?,?)",
                     (new_id(), pid, dumps({"video": vs, "range_ms": range_ms}), dumps(outputs), now_iso()))
    ctx.progress(1.0, "Video complete")
    return {"outputs": outputs, "folder": str(out_dir), **res}
