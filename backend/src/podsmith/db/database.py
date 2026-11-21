"""SQLite access: connections, migrations, JSON helpers.

Schema lives in numbered SQL files under ./migrations; `migrate()` applies pending ones
inside a transaction after backing up the database file.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

MIGRATIONS_DIR = Path(__file__).parent / "migrations"

_db_path: Path | None = None
_write_lock = threading.RLock()


def now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def init(path: Path) -> None:
    global _db_path
    _db_path = path
    path.parent.mkdir(parents=True, exist_ok=True)
    migrate()


def _connect() -> sqlite3.Connection:
    if _db_path is None:
        raise RuntimeError("database not initialised")
    conn = sqlite3.connect(_db_path, timeout=30, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """Read connection (autocommit)."""
    conn = _connect()
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    """Serialized write transaction."""
    with _write_lock:
        conn = _connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()


def migrate() -> int:
    assert _db_path is not None
    files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    with _write_lock:
        conn = _connect()
        try:
            conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER PRIMARY KEY, applied_at TEXT)")
            current = conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_version").fetchone()[0]
            pending = [f for f in files if int(f.name.split("_")[0]) > current]
            if pending and current > 0 and _db_path.exists():
                shutil.copy2(_db_path, _db_path.with_name(f"{_db_path.name}.bak-{current}"))
            for f in pending:
                version = int(f.name.split("_")[0])
                conn.execute("BEGIN IMMEDIATE")
                try:
                    for stmt in _split_sql(f.read_text(encoding="utf-8")):
                        conn.execute(stmt)
                    conn.execute("INSERT INTO schema_version VALUES (?, ?)", (version, now_iso()))
                    conn.execute("COMMIT")
                except BaseException:
                    conn.execute("ROLLBACK")
                    raise
            return len(pending)
        finally:
            conn.close()


def _split_sql(sql: str) -> list[str]:
    lines = [ln for ln in sql.splitlines() if not ln.strip().startswith("--")]
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]


def row_to_dict(row: sqlite3.Row | None, json_fields: tuple[str, ...] = ()) -> dict[str, Any] | None:
    if row is None:
        return None
    d = dict(row)
    for key in list(d.keys()):
        if key.endswith("_json"):
            raw = d.pop(key)
            d[key[:-5]] = json.loads(raw) if raw else None
    for key in json_fields:
        if key in d and isinstance(d[key], str):
            d[key] = json.loads(d[key])
    return d


def rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [row_to_dict(r) for r in rows]  # type: ignore[misc]


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)
