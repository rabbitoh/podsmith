"""Loudness measurement and leveling (ITU-R BS.1770 via pyloudnorm)."""

from __future__ import annotations

import numpy as np
import pyloudnorm as pyln

from .io import db_to_gain


def integrated_lufs(x: np.ndarray, sr: int) -> float:
    """Integrated loudness; returns -70 for silence/too-short input."""
    data = np.asarray(x, dtype=np.float64)
    min_len = int(sr * 0.41)
    if data.shape[0] < min_len:
        data = np.concatenate([data, np.zeros((min_len - data.shape[0],) + data.shape[1:])])
    try:
        val = float(pyln.Meter(sr).integrated_loudness(data))
    except ValueError:
        return -70.0
    if not np.isfinite(val):
        return -70.0
    return val


def level_to(x: np.ndarray, sr: int, target_lufs: float = -20.0, max_gain_db: float = 6.0) -> tuple[np.ndarray, float]:
    """Gain-normalise towards target, clamped to ±max_gain_db. Returns (audio, applied_db)."""
    current = integrated_lufs(x, sr)
    if current <= -69.0:
        return x, 0.0
    gain_db = float(np.clip(target_lufs - current, -max_gain_db, max_gain_db))
    y = x * db_to_gain(gain_db)
    peak = float(np.max(np.abs(y))) if y.size else 0.0
    if peak > 0.98:
        y = y * (0.98 / peak)
        gain_db += float(20 * np.log10(0.98 / peak))
    return y.astype(np.float32), gain_db


def true_peak_db(x: np.ndarray, sr: int, oversample: int = 4) -> float:
    """Approximate true peak via FFT oversampling."""
    from numpy.fft import irfft, rfft

    data = np.asarray(x, dtype=np.float64)
    if data.ndim == 1:
        data = data[:, None]
    peak = 0.0
    block = sr * 10
    for ch in range(data.shape[1]):
        col = data[:, ch]
        for i in range(0, len(col), block):
            seg = col[i : i + block]
            if seg.size < 4:
                continue
            spec = rfft(seg)
            up = irfft(spec, n=len(seg) * oversample) * oversample
            peak = max(peak, float(np.max(np.abs(up))))
    return float(20 * np.log10(peak + 1e-12))
