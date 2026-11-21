"""Audio array helpers: read/write, mono/resample ingest, silence trim, fades, leveling."""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import soundfile as sf

from . import ffmpeg

SR = 48000  # internal sample rate for takes and mixes (MASTER_PROMPT §6.5.7)


def read(path: Path | str, mono: bool = True) -> tuple[np.ndarray, int]:
    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    if mono:
        return data.mean(axis=1), int(sr)
    return data, int(sr)


def write(path: Path | str, samples: np.ndarray, sr: int = SR, subtype: str = "FLOAT") -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".tmp-{os.getpid()}-{path.name}")
    sf.write(str(tmp), np.asarray(samples, dtype=np.float32), sr, subtype=subtype, format="WAV")
    os.replace(tmp, path)
    return path


def duration_ms(path: Path | str) -> int:
    info = sf.info(str(path))
    return int(round(info.frames * 1000 / info.samplerate))


def resample(x: np.ndarray, sr_in: int, sr_out: int = SR) -> np.ndarray:
    """High-quality polyphase resampling (scipy), avoiding a subprocess per take."""
    if sr_in == sr_out:
        return x.astype(np.float32, copy=False)
    from math import gcd

    from scipy.signal import resample_poly

    g = gcd(sr_in, sr_out)
    return resample_poly(x, sr_out // g, sr_in // g).astype(np.float32)


def ingest(src: Path | str, dst: Path | str, speed: float = 1.0) -> Path:
    """Engine output -> 48 kHz mono float WAV, optional pitch-preserving tempo change (FFmpeg atempo)."""
    if abs(speed - 1.0) > 1e-3:
        return ffmpeg.to_wav(src, dst, SR, 1, extra_filters=ffmpeg.atempo_chain(speed))
    try:
        x, sr = read(src)
    except Exception:
        return ffmpeg.to_wav(src, dst, SR, 1)
    return write(dst, resample(x, sr, SR))


def rms_db(x: np.ndarray) -> float:
    if x.size == 0:
        return -120.0
    return float(20 * np.log10(np.sqrt(np.mean(np.square(x, dtype=np.float64))) + 1e-12))


def frame_energy_db(x: np.ndarray, sr: int, frame_ms: float = 20.0) -> np.ndarray:
    frame = max(1, int(sr * frame_ms / 1000))
    n = len(x) // frame
    if n == 0:
        return np.array([rms_db(x)])
    frames = x[: n * frame].reshape(n, frame).astype(np.float64)
    return 20 * np.log10(np.sqrt(np.mean(frames**2, axis=1)) + 1e-12)


def speech_bounds(x: np.ndarray, sr: int, threshold_db: float | None = None, frame_ms: float = 20.0) -> tuple[int, int]:
    """Sample indices of first/last frame above an adaptive energy threshold."""
    if x.size == 0:
        return 0, 0
    e = frame_energy_db(x, sr, frame_ms)
    peak = float(np.max(e))
    thr = threshold_db if threshold_db is not None else max(peak - 40.0, -60.0)
    active = np.where(e > thr)[0]
    frame = max(1, int(sr * frame_ms / 1000))
    if active.size == 0:
        return 0, len(x)
    return int(active[0] * frame), int(min(len(x), (active[-1] + 1) * frame))


def trim_silence(x: np.ndarray, sr: int, pad_ms: float = 40.0) -> tuple[np.ndarray, int, int]:
    """Trim leading/trailing silence, keep pad_ms; returns (audio, trimmed_start_samples, trimmed_end_samples)."""
    start, end = speech_bounds(x, sr)
    pad = int(sr * pad_ms / 1000)
    s = max(0, start - pad)
    e = min(len(x), end + pad)
    return x[s:e], s, len(x) - e


def longest_internal_silence_ms(x: np.ndarray, sr: int, threshold_db: float | None = None) -> int:
    e = frame_energy_db(x, sr, 20.0)
    if e.size == 0:
        return 0
    thr = threshold_db if threshold_db is not None else max(float(np.max(e)) - 45.0, -65.0)
    active = e > thr
    idx = np.where(active)[0]
    if idx.size < 2:
        return 0
    inner = active[idx[0] : idx[-1] + 1]
    longest = run = 0
    for a in inner:
        run = 0 if a else run + 1
        longest = max(longest, run)
    return int(longest * 20)


def collapse_silences(x: np.ndarray, sr: int, max_ms: int = 700, keep_ms: int = 300) -> np.ndarray:
    """Shorten internal silences longer than max_ms down to keep_ms (voice-clip cleanup)."""
    frame = int(sr * 0.02)
    e = frame_energy_db(x, sr, 20.0)
    thr = max(float(np.max(e)) - 45.0, -65.0) if e.size else -65.0
    active = e > thr
    out: list[np.ndarray] = []
    i = 0
    n = len(active)
    while i < n:
        j = i
        while j < n and active[j] == active[i]:
            j += 1
        seg = x[i * frame : j * frame]
        if not active[i] and (j - i) * 20 > max_ms:
            keep = int(sr * keep_ms / 1000)
            half = keep // 2
            seg = np.concatenate([seg[:half], seg[-half:]]) if len(seg) > keep else seg
        out.append(seg)
        i = j
    tail = x[n * frame :]
    out.append(tail)
    return np.concatenate(out) if out else x


def fade(x: np.ndarray, sr: int, in_ms: float = 5.0, out_ms: float = 5.0) -> np.ndarray:
    y = x.copy()
    ni = min(len(y), int(sr * in_ms / 1000))
    no = min(len(y), int(sr * out_ms / 1000))
    if ni > 0:
        y[:ni] *= np.linspace(0.0, 1.0, ni, dtype=np.float32)
    if no > 0:
        y[-no:] *= np.linspace(1.0, 0.0, no, dtype=np.float32)
    return y


def clipping_ratio(x: np.ndarray) -> float:
    if x.size == 0:
        return 0.0
    return float(np.mean(np.abs(x) >= 0.999))


def crossfade_concat(parts: list[np.ndarray], sr: int, xfade_ms: float = 60.0) -> np.ndarray:
    if not parts:
        return np.zeros(0, np.float32)
    out = parts[0].astype(np.float32)
    n = int(sr * xfade_ms / 1000)
    for p in parts[1:]:
        p = p.astype(np.float32)
        k = min(n, len(out), len(p))
        if k == 0:
            out = np.concatenate([out, p])
            continue
        ramp = np.linspace(0.0, 1.0, k, dtype=np.float32)
        mixed = out[-k:] * (1 - ramp) + p[:k] * ramp
        out = np.concatenate([out[:-k], mixed, p[k:]])
    return out


def db_to_gain(db: float) -> float:
    return float(10 ** (db / 20.0))
