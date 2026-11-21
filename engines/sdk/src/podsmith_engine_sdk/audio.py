"""Small audio helpers shared by adapters."""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import soundfile as sf


def write_wav(path: str | Path, samples: np.ndarray, sample_rate: int) -> int:
    """Atomically write mono float32 WAV; returns duration in ms."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = np.asarray(samples, dtype=np.float32).reshape(-1)
    data = np.clip(data, -1.0, 1.0)
    tmp = path.with_name(f".tmp-{os.getpid()}-{path.name}")
    sf.write(str(tmp), data, sample_rate, subtype="FLOAT", format="WAV")
    os.replace(tmp, path)
    return int(round(len(data) * 1000 / sample_rate))


def read_mono(path: str | Path) -> tuple[np.ndarray, int]:
    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    return data.mean(axis=1), sr


def to_numpy(audio: object) -> np.ndarray:
    """Accept torch tensors / lists / numpy and return a flat float32 numpy array."""
    if hasattr(audio, "detach"):
        audio = audio.detach().float().cpu().numpy()  # type: ignore[attr-defined]
    return np.asarray(audio, dtype=np.float32).reshape(-1)
