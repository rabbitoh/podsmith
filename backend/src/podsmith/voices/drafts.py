"""Clone drafts: uploaded audio being cleaned before it becomes a saved voice."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from .. import files
from ..errors import not_found
from ..util.ids import new_id
from ..util.paths import atomic_write_text

DEFAULT_STEPS = {"isolate": "auto", "denoise": True, "trim": True, "normalize": True}


def drafts_root(data_dir: Path) -> Path:
    p = data_dir / "cache" / "drafts"
    p.mkdir(parents=True, exist_ok=True)
    return p


def create(data_dir: Path) -> tuple[str, Path]:
    did = new_id()
    d = drafts_root(data_dir) / did
    (d / "uploads").mkdir(parents=True, exist_ok=True)
    save_state(d, {"draft_id": did, "status": "uploaded", "steps": DEFAULT_STEPS, "warnings": []})
    return did, d


def path(data_dir: Path, draft_id: str) -> Path:
    if not draft_id.isalnum():
        raise not_found("draft", draft_id)
    d = drafts_root(data_dir) / draft_id
    if not d.exists():
        raise not_found("draft", draft_id)
    return d


def load_state(d: Path) -> dict[str, Any]:
    f = d / "state.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def save_state(d: Path, state: dict[str, Any]) -> None:
    atomic_write_text(d / "state.json", json.dumps(state, indent=2, ensure_ascii=False))


def to_api(d: Path) -> dict[str, Any]:
    st = load_state(d)
    out = {k: v for k, v in st.items() if not k.endswith("_path")}
    for key in ("original", "cleaned", "anchor"):
        p = d / f"{key}.wav"
        out[f"{key}_url"] = files.url_for(p) if p.exists() else None
    steps_out = []
    for s in st.get("step_results", []):
        s = dict(s)
        if s.get("path"):
            s["url"] = files.url_for(s.pop("path"))
        steps_out.append(s)
    out["steps"] = steps_out
    out["step_settings"] = st.get("steps", DEFAULT_STEPS)
    return out


def remove(d: Path) -> None:
    shutil.rmtree(d, ignore_errors=True)
