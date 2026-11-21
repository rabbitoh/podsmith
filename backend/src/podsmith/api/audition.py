"""Engine audition routes."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body

from .. import projects
from ..audio import io as aio
from ..errors import PodsmithError
from ..events import bus
from ..jobs import queue
from ..util.ids import new_id
from .deps import services

router = APIRouter()


@router.post("/lines/{line_id}/audition")
def start(line_id: str, body: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    line = projects.get_line(line_id)
    job_id = queue.enqueue("audition", {"line_id": line_id, "engines": body.get("engines") or []},
                           project_id=line["project_id"], ref_id=line_id, priority=2)
    return {"job_id": job_id}


@router.post("/lines/{line_id}/audition/use")
def use(line_id: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Adopt an audition result: set the line's engine override and select the rendered audio as a new take."""
    s = services()
    line = projects.get_line(line_id)
    job = queue.get(body["job_id"])
    res = next((r for r in (job.get("result") or {}).get("results", []) if r.get("engine") == body["engine"]), None)
    if res is None or "path" not in res:
        raise PodsmithError("AUDITION_NOT_FOUND", "Audition result not found", 404)
    take_id = new_id()
    dst = s.cfg.sub("projects", line["project_id"], "takes", line_id) / f"{take_id}.wav"
    shutil.copyfile(res["path"], dst)
    projects.batch(line["project_id"], [{"op": "update", "id": line_id, "engine_override": body["engine"]}])
    projects.insert_take({
        "id": take_id, "line_id": line_id, "input_hash": f"audition-{job['id']}-{body['engine']}", "engine": body["engine"],
        "model_id": res.get("model"), "engine_version": res.get("engine_version"), "seed": res.get("seed"),
        "params_json": {"warnings": res.get("warnings", []), "audition": True}, "path": str(dst),
        "duration_ms": aio.duration_ms(Path(dst)), "sample_rate": aio.SR, "qa_json": res.get("qa"),
        "word_timings_json": res.get("words"),
    })
    passed = (res.get("qa") or {}).get("passed", True)
    projects.select_take(line_id, take_id, status="ready" if passed else "qa_failed")
    bus.publish("line.status", project_id=line["project_id"], line_id=line_id, status="ready", take_id=take_id)
    return {"take_id": take_id}
