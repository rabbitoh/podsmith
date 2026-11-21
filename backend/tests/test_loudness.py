"""Streaming BS.1770 meter and FFmpeg-free-loudnorm mastering (MASTER_PROMPT §8.5 E, Phase 10 performance)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

from podsmith.audio.loudness import StreamingMeter, integrated_lufs, measure_file, true_peak_db
from podsmith.audio.mixer import master

SR = 48000


def _programme(seconds: float = 20.0, seed: int = 3) -> np.ndarray:
    """Speech-like stereo test signal: bursts of noise + tones separated by near-silence (exercises gating)."""
    rng = np.random.default_rng(seed)
    n = int(SR * seconds)
    t = np.arange(n) / SR
    x = 0.2 * rng.standard_normal(n) * (np.sin(2 * np.pi * 0.3 * t) > 0)
    x += 0.1 * np.sin(2 * np.pi * 440 * t)
    x[int(SR * 5) : int(SR * 8)] *= 0.001
    return np.stack([x, 0.7 * x + 0.05 * rng.standard_normal(n)], axis=1).astype(np.float32)


def test_streaming_meter_matches_pyloudnorm_with_uneven_chunks() -> None:
    x = _programme()
    meter = StreamingMeter(SR, 2)
    pos = 0
    for size in [1000, 48000, 4799, 123457, 7, 300000]:
        meter.feed(x[pos : pos + size])
        pos += size
    meter.feed(x[pos:])
    assert abs(meter.integrated() - integrated_lufs(x, SR)) < 0.1
    assert abs(meter.true_peak_db() - true_peak_db(x, SR)) < 0.2


def test_streaming_meter_silence_and_short() -> None:
    m = StreamingMeter(SR, 1)
    m.feed(np.zeros(SR, dtype=np.float32))
    assert m.integrated() == -70.0
    short = StreamingMeter(SR, 1)
    short.feed(np.full(1000, 0.5, dtype=np.float32))
    assert short.integrated() == -70.0


def test_measure_file_matches_in_memory(tmp_path: Path) -> None:
    x = _programme(12.0)
    p = tmp_path / "x.wav"
    sf.write(p, x, SR, subtype="FLOAT")
    lufs, _ = measure_file(p, block_s=1.7)
    assert abs(lufs - integrated_lufs(x, SR)) < 0.1


def test_master_hits_target_and_ceiling(tmp_path: Path) -> None:
    src = tmp_path / "pre.wav"
    sf.write(src, _programme() * 0.2, SR, subtype="FLOAT")  # well below target
    dst = tmp_path / "out.wav"
    lufs, tp = master(src, dst, {"lufs": -16.0, "true_peak": -1.0, "channels": 2})
    y, _ = sf.read(dst)
    assert abs(lufs + 16.0) <= 0.5
    assert abs(integrated_lufs(y, SR) + 16.0) <= 0.5
    assert tp <= -0.5


def test_master_mono_downmix_still_on_target(tmp_path: Path) -> None:
    src = tmp_path / "pre.wav"
    sf.write(src, _programme(), SR, subtype="FLOAT")
    dst = tmp_path / "out.wav"
    lufs, _ = master(src, dst, {"lufs": -19.0, "true_peak": -1.0, "channels": 1})
    y, _ = sf.read(dst)
    assert y.ndim == 1
    assert abs(integrated_lufs(y, SR) + 19.0) <= 0.5
