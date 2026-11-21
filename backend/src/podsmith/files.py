"""Opaque file IDs so the renderer never handles raw filesystem paths (MASTER_PROMPT §10.1)."""

from __future__ import annotations

import mimetypes
from pathlib import Path

from .db import database
from .db.database import now_iso
from .errors import not_found
from .util.ids import new_id

mimetypes.add_type("audio/wav", ".wav")
mimetypes.add_type("audio/mpeg", ".mp3")
mimetypes.add_type("audio/flac", ".flac")
mimetypes.add_type("audio/mp4", ".m4a")
mimetypes.add_type("text/vtt", ".vtt")
mimetypes.add_type("application/x-subrip", ".srt")


def register(path: Path | str) -> str:
    p = str(Path(path).resolve())
    with database.connect() as conn:
        row = conn.execute("SELECT id FROM files WHERE path = ?", (p,)).fetchone()
    if row:
        return str(row["id"])
    fid = new_id()
    mime = mimetypes.guess_type(p)[0] or "application/octet-stream"
    with database.transaction() as conn:
        conn.execute("INSERT OR IGNORE INTO files(id, path, mime, created_at) VALUES (?, ?, ?, ?)",
                     (fid, p, mime, now_iso()))
        row = conn.execute("SELECT id FROM files WHERE path = ?", (p,)).fetchone()
    return str(row["id"])


def url_for(path: Path | str | None) -> str | None:
    if not path:
        return None
    return f"/api/v1/files/{register(path)}"


def resolve(file_id: str) -> tuple[Path, str]:
    with database.connect() as conn:
        row = conn.execute("SELECT path, mime FROM files WHERE id = ?", (file_id,)).fetchone()
    if row is None or not Path(row["path"]).exists():
        raise not_found("file", file_id)
    return Path(row["path"]), str(row["mime"])
