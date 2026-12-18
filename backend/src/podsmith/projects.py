"""Projects, speakers, lines and takes: data access (MASTER_PROMPT §7)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import files
from .audio import timeline as tl
from .db import database
from .db import seed as settings
from .db.database import dumps, now_iso, row_to_dict
from .errors import PodsmithError, not_found
from .util.ids import new_id

PALETTE = ["var(--spk-1)", "var(--spk-2)", "var(--spk-3)", "var(--spk-4)", "var(--spk-5)", "var(--spk-6)",
           "var(--spk-7)", "var(--spk-8)"]
PROJECT_TYPES = ("podcast", "dialogue", "narration", "social")
RENDER_FIELDS = {"text", "delivery", "speaker_id", "engine_override", "seed", "kind"}
LINE_FIELDS = {"kind", "speaker_id", "text", "delivery", "gap_ms", "parent_line_id", "anchor_ratio",
               "pinned_start_ms", "engine_override", "seed", "cue"}
SORT_STEP = 1024.0

# ---- projects -----------------------------------------------------------------------------------


def _project_api(p: dict[str, Any]) -> dict[str, Any]:
    out = dict(p)
    out["cover_url"] = files.url_for(p.get("cover_path")) if p.get("cover_path") else None
    out.pop("cover_path", None)
    return out


def create_project(name: str, type_: str, settings_patch: dict[str, Any] | None = None) -> dict[str, Any]:
    if type_ not in PROJECT_TYPES:
        raise PodsmithError("VALIDATION_ERROR", f"Unknown project type '{type_}'", 422)
    defaults = settings.get_setting("project_type_defaults", {}).get(type_, {})
    pid = new_id()
    now = now_iso()
    with database.transaction() as conn:
        conn.execute(
            "INSERT INTO projects(id, name, type, settings_json, created_at, updated_at) VALUES (?,?,?,?,?,?)",
            (pid, name.strip() or "Untitled", type_, dumps({**defaults, **(settings_patch or {})}), now, now),
        )
    return get_project(pid)


def get_project(pid: str) -> dict[str, Any]:
    with database.connect() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
    p = row_to_dict(row)
    if p is None or p.get("deleted_at"):
        raise not_found("project", pid)
    return _project_api(p)


def list_projects() -> list[dict[str, Any]]:
    with database.connect() as conn:
        rows = conn.execute(
            "SELECT p.*, (SELECT COUNT(*) FROM lines l WHERE l.project_id=p.id AND l.kind IN ('speech','backchannel')) AS line_count,"
            " (SELECT COUNT(*) FROM speakers s WHERE s.project_id=p.id) AS speaker_count"
            " FROM projects p WHERE p.deleted_at IS NULL ORDER BY p.updated_at DESC"
        ).fetchall()
    return [_project_api(row_to_dict(r) or {}) for r in rows]


def update_project(pid: str, patch: dict[str, Any]) -> dict[str, Any]:
    p = get_project(pid)
    sets, args = [], []
    if "name" in patch:
        sets.append("name=?")
        args.append(str(patch["name"]).strip() or p["name"])
    if "settings" in patch:
        merged = {**p["settings"], **(patch["settings"] or {})}
        sets.append("settings_json=?")
        args.append(dumps(merged))
    if "cover_path" in patch:
        sets.append("cover_path=?")
        args.append(patch["cover_path"])
    if sets:
        sets.append("updated_at=?")
        args.append(now_iso())
        with database.transaction() as conn:
            conn.execute(f"UPDATE projects SET {','.join(sets)} WHERE id=?", (*args, pid))
    return get_project(pid)


def touch(pid: str) -> None:
    with database.transaction() as conn:
        conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (now_iso(), pid))


def delete_project(pid: str, data_dir: Path) -> None:
    """Delete a project permanently: its rows, its jobs and its folder (takes, renders, exports, assets, video)."""
    get_project(pid)
    purge_project(pid, data_dir)


def purge_project(pid: str, data_dir: Path) -> None:
    """Remove a project for good, whether live or left in the old trash (``deleted_at`` set by earlier versions)."""
    import shutil

    folder = (data_dir / "projects" / pid).resolve()
    with database.transaction() as conn:
        # queued and finished jobs go with the project; a running one is cancelled (its row stays so the worker can
        # still report on it) and stops at its next check
        conn.execute("DELETE FROM jobs WHERE project_id=? AND status<>'running'", (pid,))
        conn.execute("UPDATE jobs SET status='cancelled', finished_at=? WHERE project_id=? AND status='running'",
                     (now_iso(), pid))
        # takes have no foreign key (lines point back at them), so they go first; the rest cascade from projects
        conn.execute("DELETE FROM takes WHERE line_id IN (SELECT id FROM lines WHERE project_id=?)", (pid,))
        conn.execute("DELETE FROM projects WHERE id=?", (pid,))
        conn.execute("DELETE FROM files WHERE path LIKE ? ESCAPE '\\'",
                     (str(folder).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%",))
    shutil.rmtree(folder, ignore_errors=True)


def duplicate_project(pid: str) -> dict[str, Any]:
    p = get_project(pid)
    new = create_project(f"{p['name']} (copy)", p["type"], p["settings"])
    spk_map: dict[str, str] = {}
    for s in list_speakers(pid):
        ns = create_speaker(new["id"], s["name"], s["voice_id"], s["engine"], color=s["color"], persona=s["persona"])
        spk_map[s["id"]] = ns["id"]
    line_map: dict[str, str] = {}
    lines = list_lines(pid, with_takes=False)
    ops = []
    for ln in lines:
        nid = new_id()
        line_map[ln["id"]] = nid
        ops.append({"op": "insert", "id": nid, "sort": ln["sort"], **{k: ln[k] for k in LINE_FIELDS if k in ln},
                    "speaker_id": spk_map.get(ln["speaker_id"] or "")})
    for o in ops:
        if o.get("parent_line_id"):
            o["parent_line_id"] = line_map.get(o["parent_line_id"])
    batch(new["id"], ops)
    return get_project(new["id"])


# ---- speakers -----------------------------------------------------------------------------------


def list_speakers(pid: str) -> list[dict[str, Any]]:
    with database.connect() as conn:
        rows = conn.execute("SELECT * FROM speakers WHERE project_id=? ORDER BY sort, rowid", (pid,)).fetchall()
    return [row_to_dict(r) for r in rows]  # type: ignore[misc]


def get_speaker(sid: str) -> dict[str, Any]:
    with database.connect() as conn:
        row = conn.execute("SELECT * FROM speakers WHERE id=?", (sid,)).fetchone()
    s = row_to_dict(row)
    if s is None:
        raise not_found("speaker", sid)
    return s


def create_speaker(pid: str, name: str, voice_id: str | None = None, engine: str | None = None,
                   color: str | None = None, persona: str | None = None) -> dict[str, Any]:
    get_project(pid)
    existing = list_speakers(pid)
    name = name.strip() or f"Speaker {len(existing) + 1}"
    if any(s["name"].lower() == name.lower() for s in existing):
        raise PodsmithError("SPEAKER_EXISTS", f"A speaker named '{name}' already exists", 409)
    sid = new_id()
    with database.transaction() as conn:
        conn.execute(
            "INSERT INTO speakers(id, project_id, name, color, voice_id, engine, sort, persona) VALUES (?,?,?,?,?,?,?,?)",
            (sid, pid, name, color or PALETTE[len(existing) % len(PALETTE)], voice_id, engine, len(existing), persona),
        )
    touch(pid)
    return get_speaker(sid)


def update_speaker(sid: str, patch: dict[str, Any]) -> dict[str, Any]:
    s = get_speaker(sid)
    allowed = {"name", "color", "voice_id", "engine", "pan", "gain_db", "sort", "persona", "engine_params"}
    sets, args = [], []
    for k, v in patch.items():
        if k not in allowed:
            continue
        if k == "engine_params":
            sets.append("engine_params_json=?")
            args.append(dumps(v or {}))
        else:
            sets.append(f"{k}=?")
            args.append(v)
    if not sets:
        return s
    with database.transaction() as conn:
        conn.execute(f"UPDATE speakers SET {','.join(sets)} WHERE id=?", (*args, sid))
        if any(k in patch for k in ("voice_id", "engine", "engine_params")):
            conn.execute(
                "UPDATE lines SET status='stale', updated_at=? WHERE speaker_id=? AND status IN ('ready','qa_failed','error')",
                (now_iso(), sid),
            )
    touch(s["project_id"])
    return get_speaker(sid)


def delete_speaker(sid: str) -> None:
    s = get_speaker(sid)
    with database.transaction() as conn:
        conn.execute("DELETE FROM speakers WHERE id=?", (sid,))
    touch(s["project_id"])


# ---- takes --------------------------------------------------------------------------------------


def speaker_effects(conn: Any, pid: str) -> dict[str, Any]:
    """speaker id -> active voice Effects, for the project's speakers whose voice has effects."""
    from .audio import effects as fxmod

    out = {}
    for r in conn.execute("SELECT s.id, v.effects_json FROM speakers s JOIN voices v ON v.id = s.voice_id"
                          " WHERE s.project_id = ? AND v.effects_json IS NOT NULL", (pid,)).fetchall():
        fx = fxmod.from_dict(json.loads(r["effects_json"]))
        if fx.is_active():
            out[r["id"]] = fx
    return out


def _take_api(t: dict[str, Any], fx: Any = None) -> dict[str, Any]:
    params = t.get("params") or {}
    path = Path(t["path"])
    if fx is not None:  # play the voice's effected copy once it has been rendered
        from .audio import effects as fxmod

        path = fxmod.playback_path(path, fx)
    return {"id": t["id"], "url": files.url_for(path) if path.exists() else None, "effects": fx is not None,
            "duration_ms": t["duration_ms"], "engine": t["engine"], "seed": t["seed"], "qa": t.get("qa"),
            "created_at": t["created_at"], "trim_start_ms": t["trim_start_ms"], "trim_end_ms": t["trim_end_ms"],
            "gain_db": t["gain_db"], "warnings": params.get("warnings", []), "model_id": t.get("model_id")}


def insert_take(take: dict[str, Any]) -> None:
    row = dict(take)
    row["params_json"] = dumps(row.pop("params_json", {}) or {})
    row["qa_json"] = dumps(row.pop("qa_json", None)) if take.get("qa_json") is not None else None
    row["word_timings_json"] = dumps(row.pop("word_timings_json", None)) if take.get("word_timings_json") is not None else None
    row.setdefault("created_at", now_iso())
    with database.transaction() as conn:
        conn.execute(f"INSERT INTO takes({','.join(row)}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))


def get_take(take_id: str) -> dict[str, Any] | None:
    with database.connect() as conn:
        row = conn.execute("SELECT * FROM takes WHERE id=?", (take_id,)).fetchone()
    return row_to_dict(row)


def list_takes(line_id: str) -> list[dict[str, Any]]:
    with database.connect() as conn:
        rows = conn.execute("SELECT * FROM takes WHERE line_id=? ORDER BY created_at DESC", (line_id,)).fetchall()
    return [_take_api(row_to_dict(r) or {}) for r in rows]


def find_take_by_hash(line_id: str, h: str) -> dict[str, Any] | None:
    with database.connect() as conn:
        row = conn.execute("SELECT * FROM takes WHERE line_id=? AND input_hash=? ORDER BY created_at DESC LIMIT 1",
                           (line_id, h)).fetchone()
    t = row_to_dict(row)
    if t and not Path(t["path"]).exists():
        return None
    return t


def update_take(take_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    t = get_take(take_id)
    if t is None:
        raise not_found("take", take_id)
    sets, args = [], []
    for k in ("trim_start_ms", "trim_end_ms", "gain_db"):
        if k in patch:
            sets.append(f"{k}=?")
            args.append(patch[k])
    if sets:
        with database.transaction() as conn:
            conn.execute(f"UPDATE takes SET {','.join(sets)} WHERE id=?", (*args, take_id))
    return _take_api(get_take(take_id) or {})


def select_take(line_id: str, take_id: str, status: str = "ready", warnings: list[str] | None = None) -> None:
    with database.transaction() as conn:
        conn.execute("UPDATE lines SET selected_take_id=?, status=?, updated_at=? WHERE id=?",
                     (take_id, status, now_iso(), line_id))


# ---- lines --------------------------------------------------------------------------------------


def get_line(line_id: str) -> dict[str, Any]:
    with database.connect() as conn:
        row = conn.execute("SELECT * FROM lines WHERE id=?", (line_id,)).fetchone()
    ln = row_to_dict(row)
    if ln is None:
        raise not_found("line", line_id)
    return ln


def set_line_status(line_id: str, status: str, error: str | None = None) -> None:
    with database.transaction() as conn:
        conn.execute("UPDATE lines SET status=?, updated_at=? WHERE id=?", (status, now_iso(), line_id))
    if error is not None:
        _line_errors[line_id] = error
    else:
        _line_errors.pop(line_id, None)


_line_errors: dict[str, str] = {}


def list_lines(pid: str, with_takes: bool = True) -> list[dict[str, Any]]:
    with database.connect() as conn:
        rows = conn.execute("SELECT * FROM lines WHERE project_id=? ORDER BY sort, rowid", (pid,)).fetchall()
        lines = [row_to_dict(r) or {} for r in rows]
        if with_takes and lines:
            takes = {r["id"]: row_to_dict(r) for r in conn.execute(
                "SELECT t.* FROM takes t JOIN lines l ON l.selected_take_id = t.id WHERE l.project_id=?", (pid,)
            ).fetchall()}
            counts = {r["line_id"]: r["n"] for r in conn.execute(
                "SELECT line_id, COUNT(*) AS n FROM takes WHERE line_id IN (SELECT id FROM lines WHERE project_id=?) GROUP BY line_id",
                (pid,),
            ).fetchall()}
            fx_by_speaker = speaker_effects(conn, pid)
            for ln in lines:
                t = takes.get(ln.get("selected_take_id"))
                ln["take"] = _take_api(t, fx_by_speaker.get(ln.get("speaker_id") or "")) if t else None
                ln["take_count"] = counts.get(ln["id"], 0)
                ln["warnings"] = (t.get("params") or {}).get("warnings", []) if t else []
                ln["error"] = _line_errors.get(ln["id"]) if ln["status"] == "error" else None
    return lines


def _neighbour_sort(conn: Any, pid: str, after_id: str | None) -> float:
    if after_id is None:
        row = conn.execute("SELECT MIN(sort) AS s FROM lines WHERE project_id=?", (pid,)).fetchone()
        return (row["s"] - SORT_STEP) if row["s"] is not None else SORT_STEP
    cur = conn.execute("SELECT sort FROM lines WHERE id=? AND project_id=?", (after_id, pid)).fetchone()
    if cur is None:
        raise not_found("line", after_id)
    nxt = conn.execute("SELECT MIN(sort) AS s FROM lines WHERE project_id=? AND sort > ?", (pid, cur["sort"])).fetchone()
    return (cur["sort"] + nxt["s"]) / 2 if nxt["s"] is not None else cur["sort"] + SORT_STEP


def _append_sort(conn: Any, pid: str) -> float:
    row = conn.execute("SELECT MAX(sort) AS s FROM lines WHERE project_id=?", (pid,)).fetchone()
    return (row["s"] + SORT_STEP) if row["s"] is not None else SORT_STEP


def _line_values(fields: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in fields.items():
        if k not in LINE_FIELDS:
            continue
        if k in ("delivery", "cue"):
            out[f"{k}_json"] = dumps(v) if v is not None else ("{}" if k == "delivery" else None)
        else:
            out[k] = v
    return out


def batch(pid: str, ops: list[dict[str, Any]]) -> dict[str, Any]:
    """Atomically apply insert/update/delete/move ops. Returns {'ids': [...], 'stale': [...]}."""
    get_project(pid)
    ids: list[str] = []
    stale: list[str] = []
    now = now_iso()
    with database.transaction() as conn:
        for op in ops:
            kind = op.get("op")
            if kind == "insert":
                lid = op.get("id") or new_id()
                if "sort" in op and op["sort"] is not None:
                    sort = float(op["sort"])
                elif "after_id" in op:
                    sort = _neighbour_sort(conn, pid, op["after_id"])
                else:
                    sort = _append_sort(conn, pid)
                vals = _line_values(op)
                vals.setdefault("kind", "speech")
                vals.setdefault("text", "")
                row = {"id": lid, "project_id": pid, "sort": sort, **vals, "status": "draft",
                       "created_at": now, "updated_at": now}
                conn.execute(f"INSERT INTO lines({','.join(row)}) VALUES ({','.join('?' * len(row))})",
                             tuple(row.values()))
                ids.append(lid)
            elif kind == "update":
                lid = op["id"]
                cur = conn.execute("SELECT * FROM lines WHERE id=? AND project_id=?", (lid, pid)).fetchone()
                if cur is None:
                    raise not_found("line", lid)
                vals = _line_values(op)
                if not vals:
                    continue
                cur_d = row_to_dict(cur) or {}
                changes_render = any(k in op and op[k] != cur_d.get(k) for k in RENDER_FIELDS)
                if changes_render and cur_d["status"] in ("ready", "qa_failed", "error", "queued", "rendering"):
                    vals["status"] = "stale"
                    stale.append(lid)
                vals["updated_at"] = now
                conn.execute(f"UPDATE lines SET {','.join(f'{k}=?' for k in vals)} WHERE id=?", (*vals.values(), lid))
                ids.append(lid)
            elif kind == "delete":
                conn.execute("UPDATE lines SET parent_line_id=NULL WHERE parent_line_id=?", (op["id"],))
                conn.execute("DELETE FROM timeline_items WHERE line_id=?", (op["id"],))
                conn.execute("DELETE FROM lines WHERE id=? AND project_id=?", (op["id"], pid))
                ids.append(op["id"])
            elif kind == "move":
                sort = float(op["sort"]) if op.get("sort") is not None else _neighbour_sort(conn, pid, op.get("after_id"))
                conn.execute("UPDATE lines SET sort=?, updated_at=? WHERE id=? AND project_id=?", (sort, now, op["id"], pid))
                ids.append(op["id"])
            else:
                raise PodsmithError("VALIDATION_ERROR", f"Unknown op '{kind}'", 422)
        conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (now, pid))
    return {"ids": ids, "stale": stale}


def renderable_line_ids(pid: str, line_ids: list[str] | None, only_stale: bool) -> list[str]:
    statuses = ("draft", "stale", "error", "qa_failed") if not only_stale else ("draft", "stale", "error")
    with database.connect() as conn:
        if line_ids:
            q = f"SELECT id, status, kind, text FROM lines WHERE project_id=? AND id IN ({','.join('?' * len(line_ids))}) ORDER BY sort"
            rows = conn.execute(q, (pid, *line_ids)).fetchall()
        else:
            rows = conn.execute("SELECT id, status, kind, text FROM lines WHERE project_id=? ORDER BY sort", (pid,)).fetchall()
    out = []
    for r in rows:
        if r["kind"] not in ("speech", "backchannel") or not r["text"].strip():
            continue
        if line_ids or r["status"] in statuses:
            out.append(r["id"])
    return out


def mark_stale(pid: str, line_ids: list[str]) -> None:
    if not line_ids:
        return
    with database.transaction() as conn:
        conn.executemany("UPDATE lines SET status='stale', updated_at=? WHERE id=?", [(now_iso(), lid) for lid in line_ids])
    from .events import bus

    bus.publish("line.status", project_id=pid, line_id=None, status="stale")


def mark_queued(line_ids: list[str]) -> None:
    if not line_ids:
        return
    with database.transaction() as conn:
        conn.executemany("UPDATE lines SET status='queued' WHERE id=?", [(i,) for i in line_ids])


# ---- timeline -----------------------------------------------------------------------------------


def layout(pid: str) -> tuple[tl.Layout, list[dict[str, Any]]]:
    p = get_project(pid)
    lines = list_lines(pid, with_takes=True)
    ins = []
    for ln in lines:
        t = ln.get("take")
        dur = None
        if t:
            dur = max(50, t["duration_ms"] - t["trim_start_ms"] - t["trim_end_ms"])
        ins.append(tl.LineIn(id=ln["id"], kind=ln["kind"], speaker_id=ln["speaker_id"], text=ln["text"],
                             duration_ms=dur, gap_ms=ln["gap_ms"], pinned_start_ms=ln["pinned_start_ms"],
                             parent_line_id=ln["parent_line_id"], anchor_ratio=ln["anchor_ratio"], cue=ln.get("cue")))
    from . import scenes  # local: scenes imports this module

    ready = scenes.ready_for_layout(pid)
    if ready:
        ins = scenes.collapse(ins, ready)
    return tl.compute(ins, tl.LayoutParams.for_project(p["type"], p["settings"])), lines


def timeline_api(pid: str) -> dict[str, Any]:
    lay, lines = layout(pid)
    by_id = {ln["id"]: ln for ln in lines}
    speakers = list_speakers(pid)
    clips = []
    for c in lay.clips:
        ln = by_id[c.line_id]
        t = None if c.scene_id else ln.get("take")  # inside a scene, the scene's audio voices the line
        clips.append({"line_id": c.line_id, "track": c.speaker_id or "unassigned", "start_ms": c.start_ms,
                      "scene_id": c.scene_id,
                      "end_ms": c.end_ms, "take_id": t["id"] if t else None, "url": t["url"] if t else None,
                      "overlap": c.overlap, "kind": c.kind, "speaker_id": c.speaker_id, "estimated": c.estimated,
                      "trim_start_ms": t["trim_start_ms"] if t else 0, "trim_end_ms": t["trim_end_ms"] if t else 0,
                      "gain_db": c.gain_db + (t["gain_db"] if t else 0),
                      "text": ln["text"], "status": ln["status"]})
    items = list_timeline_items(pid)
    tracks = [{"id": s["id"], "label": s["name"], "color": s["color"], "kind": "speaker"} for s in speakers]
    scene_clips = []
    if lay.scenes:
        from . import scenes

        tracks.append({"id": "scene", "label": "Scenes", "color": "var(--accent)", "kind": "scene"})
        for sc in lay.scenes:
            row = scenes.get(sc.scene_id)
            scene_clips.append({"scene_id": sc.scene_id, "track": "scene", "start_ms": sc.start_ms, "end_ms": sc.end_ms,
                                "line_ids": sc.line_ids, "engine": row["engine"], "url": files.url_for(row["path"]),
                                "qa": row.get("qa"), "segments_source": row.get("segments_source")})
    tracks += [{"id": "music", "label": "Music", "color": "var(--text-faint)", "kind": "music"},
               {"id": "sfx", "label": "SFX", "color": "var(--text-faint)", "kind": "sfx"}]
    end = max([lay.duration_ms] + [(i["end_ms"] or (i["start_ms"] + (i.get("duration_ms") or 0))) for i in items])
    return {"clips": clips, "items": items, "cues": [c.__dict__ for c in lay.cues], "scenes": scene_clips,
            "chapters": [{"title": ch.title, "start_ms": ch.start_ms, "line_id": ch.line_id} for ch in lay.chapters],
            "duration_ms": end, "tracks": tracks}


# ---- assets & timeline items -------------------------------------------------------------------


def _asset_api(a: dict[str, Any]) -> dict[str, Any]:
    out = dict(a)
    out["url"] = files.url_for(a["path"]) if Path(a["path"]).exists() else None
    out.pop("path", None)
    return out


def list_assets(pid: str | None, include_global: bool = True) -> list[dict[str, Any]]:
    with database.connect() as conn:
        if pid and include_global:
            rows = conn.execute("SELECT * FROM assets WHERE project_id=? OR project_id IS NULL ORDER BY name", (pid,)).fetchall()
        elif pid:
            rows = conn.execute("SELECT * FROM assets WHERE project_id=? ORDER BY name", (pid,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM assets WHERE project_id IS NULL ORDER BY name").fetchall()
    return [_asset_api(row_to_dict(r) or {}) for r in rows]


def get_asset(aid: str) -> dict[str, Any]:
    with database.connect() as conn:
        row = conn.execute("SELECT * FROM assets WHERE id=?", (aid,)).fetchone()
    a = row_to_dict(row)
    if a is None:
        raise not_found("asset", aid)
    return a


def find_asset_by_name(pid: str, name: str) -> dict[str, Any] | None:
    name_l = name.strip().lower()
    with database.connect() as conn:
        rows = conn.execute("SELECT * FROM assets WHERE project_id=? OR project_id IS NULL", (pid,)).fetchall()
    best = None
    for r in rows:
        a = row_to_dict(r) or {}
        stem = Path(a["name"]).stem.lower()
        if stem == name_l or a["name"].lower() == name_l:
            return a
        if best is None and name_l and name_l in stem:
            best = a
    return best


def insert_asset(asset: dict[str, Any]) -> dict[str, Any]:
    with database.transaction() as conn:
        conn.execute(f"INSERT INTO assets({','.join(asset)}) VALUES ({','.join('?' * len(asset))})",
                     tuple(asset.values()))
    return _asset_api(get_asset(asset["id"]))


def delete_asset(aid: str) -> None:
    a = get_asset(aid)
    with database.transaction() as conn:
        conn.execute("DELETE FROM assets WHERE id=?", (aid,))
    Path(a["path"]).unlink(missing_ok=True)


def list_timeline_items(pid: str) -> list[dict[str, Any]]:
    with database.connect() as conn:
        rows = conn.execute(
            "SELECT ti.*, a.name AS asset_name, a.path AS asset_path, a.duration_ms AS duration_ms FROM timeline_items ti "
            "JOIN assets a ON a.id = ti.asset_id WHERE ti.project_id=? ORDER BY ti.start_ms", (pid,)
        ).fetchall()
    out = []
    for r in rows:
        d = row_to_dict(r) or {}
        d["duck"] = bool(d["duck"])
        d["loop"] = bool(d["loop"])
        d["url"] = files.url_for(d.pop("asset_path"))
        out.append(d)
    return out


ITEM_FIELDS = {"asset_id", "track", "start_ms", "end_ms", "offset_ms", "gain_db", "fade_in_ms", "fade_out_ms",
               "duck", "loop", "line_id"}


def create_timeline_item(pid: str, data: dict[str, Any]) -> dict[str, Any]:
    get_asset(data["asset_id"])
    row = {"id": new_id(), "project_id": pid,
           **{k: (int(v) if k in ("duck", "loop") else v) for k, v in data.items() if k in ITEM_FIELDS}}
    row.setdefault("track", "music")
    row.setdefault("start_ms", 0)
    with database.transaction() as conn:
        conn.execute(f"INSERT INTO timeline_items({','.join(row)}) VALUES ({','.join('?' * len(row))})",
                     tuple(row.values()))
    touch(pid)
    return next(i for i in list_timeline_items(pid) if i["id"] == row["id"])


def update_timeline_item(item_id: str, data: dict[str, Any]) -> dict[str, Any]:
    vals = {k: (int(v) if k in ("duck", "loop") else v) for k, v in data.items() if k in ITEM_FIELDS - {"asset_id"}}
    with database.connect() as conn:
        row = conn.execute("SELECT project_id FROM timeline_items WHERE id=?", (item_id,)).fetchone()
    if row is None:
        raise not_found("timeline_item", item_id)
    if vals:
        with database.transaction() as conn:
            conn.execute(f"UPDATE timeline_items SET {','.join(f'{k}=?' for k in vals)} WHERE id=?",
                         (*vals.values(), item_id))
    return next(i for i in list_timeline_items(row["project_id"]) if i["id"] == item_id)


def delete_timeline_item(item_id: str) -> None:
    with database.transaction() as conn:
        conn.execute("DELETE FROM timeline_items WHERE id=?", (item_id,))


def project_dir(data_dir: Path, pid: str, *parts: str) -> Path:
    p = data_dir / "projects" / pid
    for part in parts:
        p = p / part
    p.mkdir(parents=True, exist_ok=True)
    return p


def to_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)
