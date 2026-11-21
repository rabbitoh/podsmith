"""Project backup/restore as a self-contained `.podsmith` zip (MASTER_PROMPT §3, §12 Phase 10.5)."""

from __future__ import annotations

import json
import shutil
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from . import projects
from .db import database
from .db.database import dumps, now_iso
from .errors import PodsmithError
from .util.hashing import sha256_file
from .util.ids import new_id
from .util.paths import safe_filename
from .voices import service as voices

FORMAT = "podsmith-project/1"


def backup(data_dir: Path, pid: str) -> Path:
    p = projects.get_project(pid)
    speakers = projects.list_speakers(pid)
    lines = projects.list_lines(pid, with_takes=False)
    items = projects.list_timeline_items(pid)
    out_dir = data_dir / "exports" / "backups"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{safe_filename(p['name'], 'project')}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.podsmith"
    with database.connect() as conn:
        cover = conn.execute("SELECT cover_path FROM projects WHERE id=?", (pid,)).fetchone()["cover_path"]
    manifest: dict[str, Any] = {"format": FORMAT, "project": {k: p[k] for k in ("name", "type", "settings")},
                                "speakers": speakers, "lines": [], "voices": [], "assets": [], "items": items}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for vid in {s["voice_id"] for s in speakers if s.get("voice_id")}:
            try:
                v = voices.get_row(vid, include_deleted=True)
            except PodsmithError:
                continue
            meta = {k: v[k] for k in v if k not in ("anchor_path", "preview_path", "deleted_at")}
            manifest["voices"].append(meta)
            z.write(v["anchor_path"], f"voices/{vid}/anchor.wav")
        for ln in lines:
            entry = {k: ln.get(k) for k in ("id", "sort", "kind", "speaker_id", "text", "delivery", "gap_ms",
                                             "parent_line_id", "anchor_ratio", "pinned_start_ms", "engine_override",
                                             "seed", "cue")}
            t = projects.get_take(ln["selected_take_id"]) if ln.get("selected_take_id") else None
            if t and Path(t["path"]).exists():
                z.write(t["path"], f"takes/{t['id']}.wav")
                entry["take"] = {k: t[k] for k in ("id", "input_hash", "engine", "model_id", "engine_version", "seed",
                                                    "duration_ms", "sample_rate", "trim_start_ms", "trim_end_ms", "gain_db")}
                entry["take"]["params"] = t.get("params")
                entry["take"]["qa"] = t.get("qa")
                entry["take"]["word_timings"] = t.get("word_timings")
            manifest["lines"].append(entry)
        for a in projects.list_assets(pid):
            raw = projects.get_asset(a["id"])
            if Path(raw["path"]).exists():
                z.write(raw["path"], f"assets/{a['id']}{Path(raw['path']).suffix}")
                manifest["assets"].append({k: raw[k] for k in ("id", "project_id", "kind", "name", "duration_ms", "loudness_lufs")}
                                          | {"file": f"assets/{a['id']}{Path(raw['path']).suffix}"})
        if cover and Path(cover).exists():
            z.write(cover, f"cover{Path(cover).suffix}")
            manifest["cover"] = f"cover{Path(cover).suffix}"
        z.writestr("project.json", json.dumps(manifest, indent=2, ensure_ascii=False))
    return out


def restore(data_dir: Path, archive: Path) -> dict[str, Any]:
    try:
        z = zipfile.ZipFile(archive)
        manifest = json.loads(z.read("project.json"))
    except (zipfile.BadZipFile, KeyError, json.JSONDecodeError) as e:
        raise PodsmithError("BAD_BACKUP", "Not a valid .podsmith backup", 400) from e
    if manifest.get("format") != FORMAT:
        raise PodsmithError("BAD_BACKUP", "Unsupported backup format", 400)
    work = data_dir / "tmp" / f"restore-{new_id()}"
    for name in z.namelist():
        if ".." in name or name.startswith(("/", "\\")):
            continue
        z.extract(name, work)
    z.close()
    try:
        # voices: reuse an existing voice with the same anchor, else import
        existing = {v["anchor_sha"]: v["id"] for v in voices.list_rows()}
        voice_map: dict[str, str] = {}
        for v in manifest["voices"]:
            anchor = work / "voices" / v["id"] / "anchor.wav"
            sha = sha256_file(anchor)
            if sha in existing:
                voice_map[v["id"]] = existing[sha]
                continue
            nv = voices.create(data_dir, name=v["name"], kind=v["kind"], anchor_src=anchor,
                               anchor_transcript=v.get("anchor_transcript", ""), default_engine=v["default_engine"],
                               consent_source=v["consent_source"], consent_subject=v.get("consent_subject"),
                               consent_note=v.get("consent_note"), description=v.get("description"),
                               accent=v.get("accent"), gender=v.get("gender"), age_range=v.get("age_range"),
                               tags=v.get("tags") or [], design_engine=v.get("design_engine"),
                               design_seed=v.get("design_seed"))
            if v.get("effects"):  # character effects travel with the voice
                voices.update(nv["id"], {"effects": v["effects"]})
            voice_map[v["id"]] = nv["id"]
        pmeta = manifest["project"]
        p = projects.create_project(f"{pmeta['name']} (restored)", pmeta["type"], pmeta.get("settings"))
        pid = p["id"]
        spk_map: dict[str, str] = {}
        for s in manifest["speakers"]:
            ns = projects.create_speaker(pid, s["name"], voice_map.get(s.get("voice_id") or ""), s.get("engine"),
                                         color=s.get("color"), persona=s.get("persona"))
            projects.update_speaker(ns["id"], {"pan": s.get("pan", 0), "gain_db": s.get("gain_db", 0),
                                               "engine_params": s.get("engine_params") or {}})
            spk_map[s["id"]] = ns["id"]
        line_map = {ln["id"]: new_id() for ln in manifest["lines"]}
        ops = []
        for ln in manifest["lines"]:
            op = {"op": "insert", "id": line_map[ln["id"]], "sort": ln["sort"], "kind": ln["kind"], "text": ln["text"],
                  "speaker_id": spk_map.get(ln.get("speaker_id") or ""), "delivery": ln.get("delivery") or {},
                  "gap_ms": ln.get("gap_ms"), "anchor_ratio": ln.get("anchor_ratio"),
                  "pinned_start_ms": ln.get("pinned_start_ms"), "engine_override": ln.get("engine_override"),
                  "seed": ln.get("seed"), "cue": ln.get("cue"),
                  "parent_line_id": line_map.get(ln.get("parent_line_id") or "")}
            ops.append(op)
        projects.batch(pid, ops)
        take_dir_root = data_dir / "projects" / pid / "takes"
        for ln in manifest["lines"]:
            t = ln.get("take")
            if not t:
                continue
            new_line = line_map[ln["id"]]
            src = work / "takes" / f"{t['id']}.wav"
            dst_dir = take_dir_root / new_line
            dst_dir.mkdir(parents=True, exist_ok=True)
            tid = new_id()
            dst = dst_dir / f"{tid}.wav"
            shutil.copyfile(src, dst)
            projects.insert_take({"id": tid, "line_id": new_line, "input_hash": t["input_hash"], "engine": t["engine"],
                                  "model_id": t.get("model_id"), "engine_version": t.get("engine_version"),
                                  "seed": t.get("seed"), "params_json": t.get("params") or {}, "path": str(dst),
                                  "duration_ms": t["duration_ms"], "sample_rate": t["sample_rate"],
                                  "trim_start_ms": t.get("trim_start_ms", 0), "trim_end_ms": t.get("trim_end_ms", 0),
                                  "gain_db": t.get("gain_db", 0), "qa_json": t.get("qa"),
                                  "word_timings_json": t.get("word_timings")})
            passed = (t.get("qa") or {}).get("passed", True)
            projects.select_take(new_line, tid, status="ready" if passed else "qa_failed")
        asset_map: dict[str, str] = {}
        for a in manifest["assets"]:
            aid = new_id()
            src = work / a["file"]
            folder = projects.project_dir(data_dir, pid, "assets") if a.get("project_id") else data_dir / "assets"
            folder.mkdir(parents=True, exist_ok=True)
            dst = folder / f"{aid}{src.suffix}"
            shutil.copyfile(src, dst)
            projects.insert_asset({"id": aid, "project_id": pid if a.get("project_id") else None, "kind": a["kind"],
                                   "name": a["name"], "path": str(dst), "sha": sha256_file(dst),
                                   "duration_ms": a.get("duration_ms"), "loudness_lufs": a.get("loudness_lufs"),
                                   "created_at": now_iso()})
            asset_map[a["id"]] = aid
        for it in manifest["items"]:
            if it["asset_id"] in asset_map:
                projects.create_timeline_item(pid, {**{k: it[k] for k in projects.ITEM_FIELDS if k in it},
                                                    "asset_id": asset_map[it["asset_id"]],
                                                    "line_id": line_map.get(it.get("line_id") or "")})
        if manifest.get("cover"):
            dst = projects.project_dir(data_dir, pid) / Path(manifest["cover"]).name
            shutil.copyfile(work / manifest["cover"], dst)
            projects.update_project(pid, {"cover_path": str(dst)})
        return projects.get_project(pid)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def purge(data_dir: Path, days: int = 30) -> dict[str, int]:
    cutoff = (datetime.now(UTC) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    n_voices = voices.purge_deleted(cutoff)
    with database.connect() as conn:
        rows = conn.execute("SELECT id FROM projects WHERE deleted_at IS NOT NULL AND deleted_at < ?", (cutoff,)).fetchall()
    for r in rows:
        shutil.rmtree(data_dir / "projects" / r["id"], ignore_errors=True)
        with database.transaction() as conn:
            conn.execute("DELETE FROM takes WHERE line_id IN (SELECT id FROM lines WHERE project_id=?)", (r["id"],))
            conn.execute("DELETE FROM projects WHERE id=?", (r["id"],))
    with database.transaction() as conn:
        conn.execute("DELETE FROM jobs WHERE status IN ('done','cancelled','failed') AND finished_at < ?", (cutoff,))
    return {"voices": n_voices, "projects": len(rows)}


__all__ = ["backup", "restore", "purge", "dumps"]
