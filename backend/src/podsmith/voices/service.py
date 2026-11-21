"""Voice library data access and helpers."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from podsmith_engine_sdk.protocol import VoiceRef

from .. import files
from ..db import database
from ..db.database import dumps, now_iso, row_to_dict
from ..errors import PodsmithError, not_found
from ..events import bus
from ..util.hashing import sha256_file
from ..util.ids import new_id

VOICE_FIELDS = {"name", "description", "accent", "gender", "age_range", "tags", "default_engine", "default_delivery",
                "anchor_transcript", "consent_subject", "consent_note", "language", "effects"}


def voices_root(data_dir: Path) -> Path:
    p = data_dir / "voices"
    p.mkdir(parents=True, exist_ok=True)
    return p


def to_api(v: dict[str, Any], with_clips: bool = False) -> dict[str, Any]:
    out = dict(v)
    out["anchor_url"] = files.url_for(v.get("anchor_path"))
    out["preview_url"] = files.url_for(v.get("preview_path")) if v.get("preview_path") and Path(v["preview_path"]).exists() else None
    out.pop("anchor_path", None)
    out.pop("preview_path", None)
    if with_clips:
        with database.connect() as conn:
            rows = conn.execute("SELECT * FROM voice_clips WHERE voice_id=? ORDER BY created_at", (v["id"],)).fetchall()
        out["clips"] = []
        for r in rows:
            c = row_to_dict(r) or {}
            out["clips"].append({"id": c["id"], "role": c["role"], "url": files.url_for(c["path"]),
                                 "duration_ms": c["duration_ms"], "transcript": c["transcript"],
                                 "clean_steps": c.get("clean_steps")})
    return out


def get_row(voice_id: str, include_deleted: bool = False) -> dict[str, Any]:
    with database.connect() as conn:
        row = conn.execute("SELECT * FROM voices WHERE id=?", (voice_id,)).fetchone()
    v = row_to_dict(row)
    if v is None or (v.get("deleted_at") and not include_deleted):
        raise not_found("voice", voice_id)
    return v


def list_rows(include_deleted: bool = False) -> list[dict[str, Any]]:
    sql = "SELECT * FROM voices" + ("" if include_deleted else " WHERE deleted_at IS NULL") + " ORDER BY updated_at DESC"
    with database.connect() as conn:
        return [row_to_dict(r) for r in conn.execute(sql).fetchall()]  # type: ignore[misc]


def voice_ref(v: dict[str, Any]) -> VoiceRef:
    path = Path(v["anchor_path"])
    if not path.exists():
        raise PodsmithError("VOICE_ANCHOR_MISSING", f"Voice '{v['name']}' reference audio is missing", 409)
    return VoiceRef(anchor_path=str(path), anchor_transcript=v.get("anchor_transcript") or "",
                    anchor_sha=v["anchor_sha"], description=v.get("description"))


def create(data_dir: Path, *, name: str, kind: str, anchor_src: Path, anchor_transcript: str, default_engine: str,
           consent_source: str, consent_subject: str | None = None, consent_note: str | None = None,
           description: str | None = None, accent: str | None = None, gender: str | None = None,
           age_range: str | None = None, tags: list[str] | None = None, design_engine: str | None = None,
           design_seed: int | None = None, extra_clips: list[tuple[str, Path, str | None, dict[str, Any] | None]] | None = None,
           language: str = "en") -> dict[str, Any]:
    if not name.strip():
        raise PodsmithError("VALIDATION_ERROR", "Voice name is required", 422)
    if kind == "cloned" and consent_source not in ("self", "consented", "licensed"):
        raise PodsmithError("CONSENT_REQUIRED", "A consent record is required to save a cloned voice", 422)
    vid = new_id()
    vdir = voices_root(data_dir) / vid
    vdir.mkdir(parents=True, exist_ok=True)
    anchor = vdir / "anchor.wav"
    shutil.copyfile(anchor_src, anchor)
    from ..audio.io import duration_ms

    now = now_iso()
    row = {
        "id": vid, "name": name.strip(), "kind": kind, "description": description, "language": language,
        "accent": accent, "gender": gender, "age_range": age_range, "tags_json": dumps(tags or []),
        "anchor_path": str(anchor), "anchor_sha": sha256_file(anchor), "anchor_transcript": anchor_transcript or "",
        "anchor_duration_ms": duration_ms(anchor), "preview_path": None, "default_engine": default_engine,
        "default_delivery_json": "{}", "consent_source": consent_source, "consent_subject": consent_subject,
        "consent_note": consent_note, "consent_at": now, "design_engine": design_engine, "design_seed": design_seed,
        "created_at": now, "updated_at": now, "deleted_at": None,
    }
    clips: list[dict[str, Any]] = []
    for role, src, transcript, steps in extra_clips or []:
        if not src.exists():
            continue
        dst = vdir / f"{role}{'' if role != 'original' else ''}{src.suffix or '.wav'}"
        if dst.exists():
            dst = vdir / f"{role}-{new_id()[-6:]}{src.suffix or '.wav'}"
        shutil.copyfile(src, dst)
        clips.append({"id": new_id(), "voice_id": vid, "role": role, "path": str(dst), "sha": sha256_file(dst),
                      "duration_ms": duration_ms(dst) if dst.suffix == ".wav" else None, "transcript": transcript,
                      "clean_steps_json": dumps(steps) if steps else None, "created_at": now})
    with database.transaction() as conn:
        cols = ",".join(row)
        conn.execute(f"INSERT INTO voices({cols}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))
        for c in clips:
            conn.execute(f"INSERT INTO voice_clips({','.join(c)}) VALUES ({','.join('?' * len(c))})", tuple(c.values()))
    write_mirror(vid)
    bus.publish("voices.changed", voice_id=vid)
    return get_row(vid)


def update(voice_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    get_row(voice_id)
    sets, args = [], []
    for k, v in patch.items():
        if k not in VOICE_FIELDS:
            continue
        if k == "effects":
            from ..audio import effects as fxmod

            fx = fxmod.from_dict(v)
            sets.append("effects_json=?")
            args.append(dumps(fxmod.to_dict(fx)) if fx.is_active() else None)
        elif k in ("tags", "default_delivery"):
            sets.append(f"{k}_json=?")
            args.append(dumps(v))
        else:
            sets.append(f"{k}=?")
            args.append(v)
    if sets:
        sets.append("updated_at=?")
        args.append(now_iso())
        with database.transaction() as conn:
            conn.execute(f"UPDATE voices SET {','.join(sets)} WHERE id=?", (*args, voice_id))
        if "anchor_transcript" in patch:
            mark_dependent_lines_stale(voice_id)
        if "effects" in patch:  # build effected copies of this voice's takes in the background
            from ..jobs import queue

            queue.enqueue("apply_effects", {"voice_id": voice_id}, ref_id=voice_id, priority=3)
    write_mirror(voice_id)
    bus.publish("voices.changed", voice_id=voice_id)
    return get_row(voice_id)


def set_preview(voice_id: str, path: Path) -> None:
    with database.transaction() as conn:
        conn.execute("UPDATE voices SET preview_path=?, updated_at=? WHERE id=?", (str(path), now_iso(), voice_id))
    bus.publish("voices.changed", voice_id=voice_id)


def soft_delete(voice_id: str) -> None:
    get_row(voice_id)
    with database.transaction() as conn:
        conn.execute("UPDATE voices SET deleted_at=? WHERE id=?", (now_iso(), voice_id))
    bus.publish("voices.changed", voice_id=voice_id)


def restore(voice_id: str) -> dict[str, Any]:
    with database.transaction() as conn:
        conn.execute("UPDATE voices SET deleted_at=NULL WHERE id=?", (voice_id,))
    return get_row(voice_id)


def duplicate(data_dir: Path, voice_id: str) -> dict[str, Any]:
    v = get_row(voice_id)
    return create(data_dir, name=f"{v['name']} (copy)", kind=v["kind"], anchor_src=Path(v["anchor_path"]),
                  anchor_transcript=v["anchor_transcript"], default_engine=v["default_engine"],
                  consent_source=v["consent_source"], consent_subject=v.get("consent_subject"),
                  consent_note=v.get("consent_note"), description=v.get("description"), accent=v.get("accent"),
                  gender=v.get("gender"), age_range=v.get("age_range"), tags=v.get("tags"),
                  design_engine=v.get("design_engine"), design_seed=v.get("design_seed"))


def mark_dependent_lines_stale(voice_id: str) -> None:
    with database.transaction() as conn:
        conn.execute(
            "UPDATE lines SET status='stale', updated_at=? WHERE status IN ('ready','qa_failed') AND speaker_id IN "
            "(SELECT id FROM speakers WHERE voice_id=?)",
            (now_iso(), voice_id),
        )


def write_mirror(voice_id: str) -> None:
    """voice.json next to the audio so a voice folder is self-describing (backup/recovery)."""
    v = get_row(voice_id, include_deleted=True)
    path = Path(v["anchor_path"]).parent / "voice.json"
    data = {k: v[k] for k in v if k not in ("anchor_path", "preview_path")}
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def purge_deleted(older_than_iso: str) -> int:
    with database.connect() as conn:
        rows = conn.execute("SELECT id, anchor_path FROM voices WHERE deleted_at IS NOT NULL AND deleted_at < ?",
                            (older_than_iso,)).fetchall()
    for r in rows:
        shutil.rmtree(Path(r["anchor_path"]).parent, ignore_errors=True)
        with database.transaction() as conn:
            conn.execute("UPDATE speakers SET voice_id=NULL WHERE voice_id=?", (r["id"],))
            conn.execute("DELETE FROM voices WHERE id=?", (r["id"],))
    return len(rows)
