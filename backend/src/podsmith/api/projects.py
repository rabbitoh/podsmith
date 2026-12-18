"""Project, speaker, script import/export and timeline routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, File, Form, UploadFile
from fastapi.responses import PlainTextResponse, Response

from .. import projects
from ..errors import PodsmithError
from ..script import format as sfmt
from ..script import importers
from ..util.paths import safe_filename
from .deps import ok, services

router = APIRouter(prefix="/projects")


@router.get("")
def list_projects() -> list[dict[str, Any]]:
    return projects.list_projects()


@router.post("")
def create_project(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    p = projects.create_project(body.get("name", "Untitled"), body.get("type", "podcast"), body.get("settings"))
    for spk in body.get("speakers") or []:
        projects.create_speaker(p["id"], spk.get("name", ""), spk.get("voice_id"), spk.get("engine"),
                                persona=spk.get("persona"))
    return p


@router.get("/{pid}")
def get_project(pid: str) -> dict[str, Any]:
    p = projects.get_project(pid)
    p["speakers"] = projects.list_speakers(pid)
    return p


@router.patch("/{pid}")
def patch_project(pid: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return projects.update_project(pid, body)


@router.delete("/{pid}")
def delete_project(pid: str) -> dict[str, Any]:
    projects.delete_project(pid, services().cfg.data_dir)
    return ok()


@router.post("/{pid}/duplicate")
def duplicate(pid: str) -> dict[str, Any]:
    return projects.duplicate_project(pid)


@router.post("/{pid}/backup")
def backup_project(pid: str) -> dict[str, Any]:
    from .. import backup, files
    from .deps import services

    out = backup.backup(services().cfg.data_dir, pid)
    return {"path": str(out), "url": files.url_for(out), "filename": out.name}


@router.post("/restore")
async def restore_project(file: UploadFile = File(...)) -> dict[str, Any]:
    import shutil as _sh

    from .. import backup
    from ..util.ids import new_id
    from .deps import services

    s = services()
    tmp = s.cfg.sub("tmp") / f"upload-{new_id()}.podsmith"
    with open(tmp, "wb") as out:
        _sh.copyfileobj(file.file, out)
    try:
        return backup.restore(s.cfg.data_dir, tmp)
    finally:
        tmp.unlink(missing_ok=True)


# ---- speakers -----------------------------------------------------------------------------------


@router.get("/{pid}/speakers")
def list_speakers(pid: str) -> list[dict[str, Any]]:
    return projects.list_speakers(pid)


@router.post("/{pid}/speakers")
def create_speaker(pid: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return projects.create_speaker(pid, body.get("name", ""), body.get("voice_id"), body.get("engine"),
                                   color=body.get("color"), persona=body.get("persona"))


@router.patch("/{pid}/speakers/{sid}")
def patch_speaker(pid: str, sid: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return projects.update_speaker(sid, body)


@router.delete("/{pid}/speakers/{sid}")
def delete_speaker(pid: str, sid: str) -> dict[str, Any]:
    projects.delete_speaker(sid)
    return ok()


# ---- script import / export --------------------------------------------------------------------


def _preview(res: sfmt.ParseResult, pid: str) -> dict[str, Any]:
    cast = {s["name"].lower() for s in projects.list_speakers(pid)}
    return {
        "speakers_detected": res.speakers,
        "mapping_needed": [n for n in res.speakers if n.lower() not in cast],
        "lines": [{"kind": e.kind, "speaker": e.speaker, "text": e.text or (e.cue or {}).get("asset", "")}
                  for e in res.elements[:500]],
        "line_total": len(res.elements),
        "warnings": [{"line": w.line, "message": w.message} for w in res.warnings],
    }


def _commit(pid: str, res: sfmt.ParseResult, mapping: dict[str, Any], replace: bool, after_id: str | None) -> dict[str, Any]:
    speakers = {s["name"].lower(): s for s in projects.list_speakers(pid)}
    name_to_id: dict[str, str] = {}
    for name in res.speakers:
        m = mapping.get(name) or {}
        if m.get("speaker_id"):
            name_to_id[name] = m["speaker_id"]
        elif name.lower() in speakers:
            name_to_id[name] = speakers[name.lower()]["id"]
        else:
            created = projects.create_speaker(pid, m.get("name") or name, m.get("voice_id"), m.get("engine"))
            speakers[created["name"].lower()] = created
            name_to_id[name] = created["id"]
    ops: list[dict[str, Any]] = []
    if replace:
        ops += [{"op": "delete", "id": ln["id"]} for ln in projects.list_lines(pid, with_takes=False)]
    prev_main: str | None = None
    from ..util.ids import new_id

    first = True
    for e in res.elements:
        lid = new_id()
        op: dict[str, Any] = {"op": "insert", "id": lid, "kind": e.kind, "text": e.text,
                              "speaker_id": name_to_id.get(e.speaker or "") if e.speaker else None,
                              "delivery": e.delivery or {}, "gap_ms": e.gap_ms, "anchor_ratio": e.anchor_ratio,
                              "cue": e.cue}
        if after_id and first and not replace:
            op["after_id"] = after_id
        elif not first:
            op["after_id"] = ops[-1]["id"]
        if e.kind == "backchannel":
            op["parent_line_id"] = prev_main
        elif e.kind == "speech":
            prev_main = lid
        ops.append(op)
        first = False
    result = projects.batch(pid, ops)
    return {"inserted": len([o for o in ops if o["op"] == "insert"]), "ids": result["ids"]}


@router.post("/{pid}/import-script")
async def import_script(pid: str, content: str | None = Form(None), file: UploadFile | None = File(None),
                        commit: bool = Form(False), mapping: str | None = Form(None), replace: bool = Form(False),
                        after_id: str | None = Form(None)) -> dict[str, Any]:
    projects.get_project(pid)
    if file is not None:
        data = await file.read()
        res = importers.parse_any(file.filename, data)
    elif content is not None:
        res = importers.parse_any(None, content)
    else:
        raise PodsmithError("VALIDATION_ERROR", "Provide script text or a file", 422)
    if not commit:
        return _preview(res, pid)
    import json

    return _commit(pid, res, json.loads(mapping) if mapping else {}, replace, after_id)


@router.post("/{pid}/import-script/json")
def import_script_json(pid: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """JSON variant: {content, filename?, commit, mapping, replace, after_id}."""
    projects.get_project(pid)
    res = importers.parse_any(body.get("filename"), body.get("content", ""))
    if not body.get("commit"):
        return _preview(res, pid)
    return _commit(pid, res, body.get("mapping") or {}, bool(body.get("replace")), body.get("after_id"))


def elements_for(pid: str) -> list[sfmt.Element]:
    speakers = {s["id"]: s["name"] for s in projects.list_speakers(pid)}
    out = []
    for ln in projects.list_lines(pid, with_takes=False):
        out.append(sfmt.Element(kind=ln["kind"], speaker=speakers.get(ln["speaker_id"] or "") if ln["kind"] in ("speech", "backchannel") else None,
                                text=ln["text"] if ln["kind"] in ("speech", "backchannel", "chapter") else "",
                                delivery={k: v for k, v in (ln.get("delivery") or {}).items() if v is not None},
                                gap_ms=ln["gap_ms"], anchor_ratio=ln["anchor_ratio"] if ln["kind"] == "backchannel" else None,
                                cue=ln.get("cue") if ln["kind"] in ("music_cue", "sfx_cue", "pause") else None))
    return out


@router.get("/{pid}/export-script", response_model=None)
def export_script(pid: str, format: str = "txt") -> Response:  # noqa: A002
    p = projects.get_project(pid)
    text = sfmt.serialize(elements_for(pid))
    name = safe_filename(p["name"], "script")
    if format == "docx":
        data = importers.to_docx(text, p["name"])
        return Response(data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Content-Disposition": f'attachment; filename="{name}.docx"'})
    return PlainTextResponse(text, headers={"Content-Disposition": f'attachment; filename="{name}.{format}"'})


@router.get("/{pid}/timeline")
def timeline(pid: str) -> dict[str, Any]:
    return projects.timeline_api(pid)
