"""mix job: full mixdown preview of a project."""

from __future__ import annotations

from typing import Any

from ... import files, projects
from ...audio.mixer import mix_project
from ..scheduler import JobContext, handler


@handler("mix")
def mix(ctx: JobContext) -> dict[str, Any]:
    s = ctx.services
    pid = ctx.payload["project_id"]
    out = projects.project_dir(s.cfg.data_dir, pid, "renders") / "mix.wav"
    res = mix_project(pid, s.cfg.data_dir, out, ctx.payload.get("mastering"), progress=ctx.progress,
                      check=ctx.check_cancelled)
    return {"url": files.url_for(out), "path": str(out), **res.report()}
