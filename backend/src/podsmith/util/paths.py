"""Safe path helpers and atomic writes."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from ..errors import PodsmithError


def ensure_within(base: Path, candidate: Path) -> Path:
    base_r = base.resolve()
    cand_r = candidate.resolve()
    if base_r != cand_r and base_r not in cand_r.parents:
        raise PodsmithError("PATH_OUTSIDE_DATA_DIR", "Path escapes the data directory", 400)
    return cand_r


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=path.suffix)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def atomic_write_text(path: Path, text: str) -> None:
    atomic_write_bytes(path, text.encode("utf-8"))


def tmp_path_for(path: Path) -> Path:
    """A temp path next to `path` (same suffix) for write-then-rename."""
    path.parent.mkdir(parents=True, exist_ok=True)
    return path.with_name(f".tmp-{os.getpid()}-{path.stem}{path.suffix}")


def safe_filename(name: str, default: str = "file") -> str:
    keep = "".join(c if c.isalnum() or c in "-_. " else "_" for c in name).strip(" .")
    return keep[:120] or default
