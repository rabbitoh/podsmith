"""Waveform peaks for the timeline UI (cached JSON beside the audio). MASTER_PROMPT §12 Phase 7.1."""

from __future__ import annotations

import contextlib
import json
from pathlib import Path

import numpy as np

from . import io as aio

PEAKS_PER_SECOND = 100  # 10 ms resolution; the renderer downsamples for display


def peaks_for(path: Path) -> dict[str, object]:
    cache = path.with_suffix(path.suffix + ".peaks.json")
    if cache.exists() and cache.stat().st_mtime >= path.stat().st_mtime:
        return json.loads(cache.read_text(encoding="utf-8"))
    x, sr = aio.read(path)
    hop = max(1, sr // PEAKS_PER_SECOND)
    n = len(x) // hop
    if n == 0:
        data: list[float] = []
    else:
        frames = np.abs(x[: n * hop].reshape(n, hop)).max(axis=1)
        peak = float(frames.max()) or 1.0
        data = [round(float(v / peak), 3) for v in frames]
    out = {"rate": PEAKS_PER_SECOND, "duration_ms": int(len(x) * 1000 / sr), "peaks": data}
    with contextlib.suppress(OSError):
        cache.write_text(json.dumps(out), encoding="utf-8")
    return out
