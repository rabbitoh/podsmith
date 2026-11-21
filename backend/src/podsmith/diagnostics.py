"""Debug bundle (MASTER_PROMPT §9.2 Settings → Diagnostics): logs and system state for bug reports.

Contains no audio, voices, scripts or API keys: settings are redacted, and logs are truncated to their tail.
"""

from __future__ import annotations

import json
import platform
import sys
import time
import zipfile
from pathlib import Path
from typing import Any

from .db import database

LOG_TAIL_BYTES = 2 * 1024 * 1024
SECRET_MARKERS = ("key", "token", "secret", "password", "credential")


def redact(value: Any) -> Any:
    """Drop anything that looks like a credential, at any depth."""
    if isinstance(value, dict):
        return {k: ("<redacted>" if any(m in k.lower() for m in SECRET_MARKERS) else redact(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


def _tail(path: Path, limit: int = LOG_TAIL_BYTES) -> bytes:
    size = path.stat().st_size
    with path.open("rb") as f:
        if size > limit:
            f.seek(size - limit)
        return f.read()


def failed_jobs(limit: int = 50) -> list[dict[str, Any]]:
    with database.connect() as conn:
        rows = conn.execute("SELECT id, type, engine, status, error, created_at, finished_at FROM jobs"
                            " WHERE status='failed' ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def write_bundle(data_dir: Path, out_dir: Path, *, health: dict[str, Any], engines: list[dict[str, Any]],
                 gpu: dict[str, Any], settings: dict[str, Any], version: str) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"podsmith-debug-{time.strftime('%Y%m%d-%H%M%S')}.zip"
    system = {"podsmith": version, "python": sys.version, "platform": platform.platform(),
              "machine": platform.machine(), "health": health, "gpu": gpu}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("system.json", json.dumps(redact(system), indent=2, default=str))
        z.writestr("engines.json", json.dumps(redact(engines), indent=2, default=str))
        z.writestr("settings.json", json.dumps(redact(settings), indent=2, default=str))
        z.writestr("failed_jobs.json", json.dumps(failed_jobs(), indent=2, default=str))
        logs = data_dir / "logs"
        if logs.exists():
            for p in sorted(logs.glob("*.log*")):
                if p.is_file():
                    z.writestr(f"logs/{p.name}", _tail(p))
    return out
