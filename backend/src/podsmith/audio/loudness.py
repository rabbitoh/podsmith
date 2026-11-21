"""Loudness measurement and leveling (ITU-R BS.1770 via pyloudnorm)."""

from __future__ import annotations

from pathlib import Path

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


class StreamingMeter:
    """BS.1770-4 integrated loudness and 4x-oversampled true peak, fed window by window.

    Memory is one float per 100 ms per channel, so multi-hour files can be measured without loading them.
    K-weighting coefficients come from pyloudnorm (same filters as `integrated_lufs`)."""

    TP_HEADROOM_DB = 3.5  # 4x-oversampled peaks rarely exceed the sample peak by more than this

    def __init__(self, sr: int, channels: int):
        from scipy.signal import lfilter_zi

        self.sr, self.channels = sr, channels
        self.step = int(round(sr * 0.1))
        self.filters = [(f.b, f.a) for f in pyln.Meter(sr)._filters.values()]
        self.zi = [np.zeros((channels, len(lfilter_zi(b, a)))) for b, a in self.filters]
        self.pending = np.zeros((0, channels))
        self.sub: list[np.ndarray] = []  # per-100 ms sums of squares, shape (channels,)
        self.tail = np.zeros((0, channels))  # previous samples so oversampling has context at window edges
        self.tp_lin = 0.0

    def feed(self, x: np.ndarray) -> None:
        from scipy.signal import lfilter

        data = np.asarray(x, dtype=np.float64)
        if data.ndim == 1:
            data = data[:, None]
        if data.size == 0:
            return
        self._feed_peak(data)
        y = data.T.copy()
        for k, (b, a) in enumerate(self.filters):
            y, self.zi[k] = lfilter(b, a, y, axis=1, zi=self.zi[k])
        buf = np.concatenate([self.pending, y.T]) if len(self.pending) else y.T
        n = len(buf) // self.step * self.step
        if n:
            self.sub.extend(np.square(buf[:n]).reshape(-1, self.step, self.channels).sum(axis=1))
        self.pending = buf[n:]

    def _feed_peak(self, data: np.ndarray) -> None:
        from scipy.signal import resample_poly

        sample_peak = float(np.max(np.abs(data)))
        self.tp_lin = max(self.tp_lin, sample_peak)
        ctx = 32
        seg = np.concatenate([self.tail, data]) if len(self.tail) else data
        self.tail = data[-ctx:]
        # skip the costly oversampling when this window cannot raise the running true peak
        if sample_peak * db_to_gain(self.TP_HEADROOM_DB) <= self.tp_lin:
            return
        up = resample_poly(seg, 4, 1, axis=0)
        self.tp_lin = max(self.tp_lin, float(np.max(np.abs(up))))

    def integrated(self) -> float:
        if len(self.sub) < 4:
            return -70.0
        sub = np.asarray(self.sub)
        blocks = (sub[:-3] + sub[1:-2] + sub[2:-1] + sub[3:]) / (4 * self.step)  # 400 ms, 75 % overlap
        energy = blocks.sum(axis=1)  # L/R (and mono) channel weight 1.0
        with np.errstate(divide="ignore"):
            loud = -0.691 + 10 * np.log10(energy)
        gated = energy[loud >= -70.0]
        if gated.size == 0:
            return -70.0
        rel = -0.691 + 10 * np.log10(gated.mean()) - 10.0
        final = energy[(loud >= -70.0) & (loud >= rel)]
        if final.size == 0:
            return -70.0
        return float(-0.691 + 10 * np.log10(final.mean()))

    def true_peak_db(self) -> float:
        return float(20 * np.log10(self.tp_lin + 1e-12))


def measure_file(path: str | Path, block_s: float = 30.0) -> tuple[float, float]:
    """(integrated LUFS, true peak dBTP) of an audio file, streamed in blocks."""
    import soundfile as sf

    with sf.SoundFile(str(path)) as f:
        meter = StreamingMeter(f.samplerate, f.channels)
        for block in f.blocks(blocksize=int(f.samplerate * block_s), dtype="float32", always_2d=True):
            meter.feed(block)
    return meter.integrated(), meter.true_peak_db()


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
