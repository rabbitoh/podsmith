"""Mixdown and mastering (MASTER_PROMPT §8.5 E).

Speakers are placed from the computed layout, processed per speaker bus with FFmpeg, music/SFX are placed
and ducked with a deterministic speech-activity envelope, then two-pass loudnorm + limiter master.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from .. import projects
from ..db import seed as settings
from . import ffmpeg
from . import io as aio
from .loudness import integrated_lufs, true_peak_db

log = logging.getLogger("podsmith.mixer")

SR = aio.SR
DUCK_DB = -12.0
DUCK_ATTACK_MS = 250
DUCK_RELEASE_MS = 600
DUCK_LOOKAHEAD_MS = 150
ROOM_TONE_DBFS = -60.0
MEMMAP_THRESHOLD_S = 30 * 60

Progress = Callable[[float, str], None]


@dataclass
class MixResult:
    master_path: Path
    duration_ms: int
    lufs: float
    true_peak: float
    stems: dict[str, Path] = field(default_factory=dict)
    preset: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def report(self) -> dict[str, Any]:
        return {"duration_ms": self.duration_ms, "lufs": round(self.lufs, 2), "true_peak": round(self.true_peak, 2),
                "target_lufs": self.preset.get("lufs"), "target_tp": self.preset.get("true_peak"),
                "warnings": self.warnings}


class Buffers:
    """Allocates track buffers in RAM or as memmaps for long projects."""

    def __init__(self, work: Path, n: int):
        self.work = work
        self.n = n
        self.use_memmap = n / SR > MEMMAP_THRESHOLD_S
        self._maps: list[Path] = []

    def new(self, channels: int = 1) -> np.ndarray:
        shape = (self.n,) if channels == 1 else (self.n, channels)
        if not self.use_memmap:
            return np.zeros(shape, dtype=np.float32)
        p = self.work / f"buf_{len(self._maps)}.f32"
        self._maps.append(p)
        return np.memmap(p, dtype=np.float32, mode="w+", shape=shape)

    def cleanup(self) -> None:
        for p in self._maps:
            try:
                p.unlink(missing_ok=True)
            except PermissionError:
                pass


def _place(buf: np.ndarray, audio: np.ndarray, start: int, gain: float = 1.0) -> None:
    if start >= len(buf) or audio.size == 0:
        return
    if start < 0:
        audio = audio[-start:]
        start = 0
    end = min(len(buf), start + len(audio))
    buf[start:end] += audio[: end - start] * gain


def speech_envelope(n: int, intervals: list[tuple[int, int]], frame: int = 480) -> np.ndarray:
    """Per-sample 0..1 'speech active' envelope (10 ms frames) with look-ahead, attack and release smoothing."""
    frames = n // frame + 1
    active = np.zeros(frames, dtype=np.float32)
    look = int(DUCK_LOOKAHEAD_MS * SR / 1000) // frame
    for s, e in intervals:
        a = max(0, s // frame - look)
        b = min(frames, e // frame + 1)
        active[a:b] = 1.0
    att = max(1, int(DUCK_ATTACK_MS * SR / 1000) // frame)
    rel = max(1, int(DUCK_RELEASE_MS * SR / 1000) // frame)
    env = np.zeros_like(active)
    cur = 0.0
    for i, target in enumerate(active):
        step = 1.0 / att if target > cur else 1.0 / rel
        cur = min(target, cur + step) if target > cur else max(target, cur - step)
        env[i] = cur
    return np.repeat(env, frame)[:n]


def _pan_gains(pan: float) -> tuple[float, float]:
    angle = (max(-1.0, min(1.0, pan)) + 1) * np.pi / 4
    return float(np.cos(angle)), float(np.sin(angle))


def _bus_filters(bus: dict[str, Any]) -> list[str]:
    f = []
    if bus.get("highpass", True):
        f.append("highpass=f=70")
    if bus.get("deesser", True):
        f.append("deesser=i=0.4")
    if bus.get("compressor", True):
        f.append("acompressor=threshold=0.1:ratio=2.5:attack=10:release=150:makeup=1")
    return f


def _process_track(work: Path, name: str, x: np.ndarray, filters: list[str]) -> np.ndarray:
    if not filters or not np.any(x):
        return x
    src = work / f"{name}_dry.wav"
    dst = work / f"{name}_bus.wav"
    aio.write(src, np.asarray(x))
    ffmpeg.run(["-i", str(src), "-af", ",".join(filters), "-c:a", "pcm_f32le", "-ar", str(SR), str(dst)])
    y, _ = aio.read(dst)
    src.unlink(missing_ok=True)
    if len(y) < len(x):
        y = np.pad(y, (0, len(x) - len(y)))
    out = np.asarray(x)
    out[:] = y[: len(x)]
    dst.unlink(missing_ok=True)
    return out


def _load_asset(path: str, cache: dict[str, np.ndarray]) -> np.ndarray:
    if path not in cache:
        tmp = Path(path).with_suffix(".mixcache.wav")
        if not tmp.exists():
            ffmpeg.to_wav(path, tmp, SR, 2)
        data, _ = aio.read(tmp, mono=False)
        cache[path] = data if data.ndim == 2 else np.stack([data, data], axis=1)
    return cache[path]


def _resolve_music_items(pid: str, lay: Any, total_ms: int) -> tuple[list[dict[str, Any]], list[str]]:
    """Timeline items + cue lines resolved to assets by name."""
    items = [dict(i, asset_path=projects.get_asset(i["asset_id"])["path"]) for i in projects.list_timeline_items(pid)]
    warnings = []
    music_cues = [c for c in lay.cues if c.kind == "music_cue"]
    for idx, c in enumerate(lay.cues):
        name = (c.cue or {}).get("asset", "")
        if not name or name.lower() == "stop":
            continue
        asset = projects.find_asset_by_name(pid, name)
        if asset is None:
            warnings.append(f"Cue asset '{name}' not found in the asset library")
            continue
        end = None
        if c.kind == "music_cue" and (c.cue or {}).get("loop"):
            later = [m for m in music_cues if m.start_ms > c.start_ms]
            end = later[0].start_ms if later else total_ms
        items.append({"asset_path": asset["path"], "track": "music" if c.kind == "music_cue" else "sfx",
                      "start_ms": c.start_ms, "end_ms": end, "offset_ms": 0,
                      "gain_db": float((c.cue or {}).get("gain_db", 0.0)), "fade_in_ms": int((c.cue or {}).get("fade_ms", 0)),
                      "fade_out_ms": int((c.cue or {}).get("fade_ms", 0)) or (800 if end else 0),
                      "duck": bool((c.cue or {}).get("duck", c.kind == "music_cue")), "loop": bool((c.cue or {}).get("loop"))})
        del idx
    return items, warnings


def mix_project(pid: str, data_dir: Path, out_path: Path, preset_key: str | None = None,
                progress: Progress | None = None, want_stems: bool = False, mono: bool | None = None,
                range_ms: tuple[int, int] | None = None, check: Callable[[], None] | None = None) -> MixResult:
    progress = progress or (lambda f, m: None)
    check = check or (lambda: None)
    p = projects.get_project(pid)
    ps = p["settings"]
    presets = settings.get_setting("mastering_presets", {})
    preset = dict(presets.get(preset_key or ps.get("mastering", "podcast")) or presets.get("podcast"))
    if mono is not None:
        preset["channels"] = 1 if mono else 2
    lay, lines = projects.layout(pid)
    by_id = {ln["id"]: ln for ln in lines}
    speakers = {s["id"]: s for s in projects.list_speakers(pid)}
    warnings: list[str] = []
    unrendered = [c for c in lay.clips if c.estimated]
    if unrendered:
        warnings.append(f"{len(unrendered)} line(s) are not rendered yet and were left silent")

    total_ms = lay.duration_ms + 600
    items, w2 = _resolve_music_items(pid, lay, total_ms)
    warnings += w2
    for it in items:
        if it.get("end_ms"):
            total_ms = max(total_ms, int(it["end_ms"]))
        else:
            total_ms = max(total_ms, int(it["start_ms"]) + int(ffmpeg.duration_s(it["asset_path"]) * 1000))
    n = int(total_ms * SR / 1000)
    work = out_path.parent / ".mixwork"
    work.mkdir(parents=True, exist_ok=True)
    bufs = Buffers(work, n)
    try:
        tracks: dict[str, np.ndarray] = {}
        intervals: list[tuple[int, int]] = []
        progress(0.05, "Placing voices…")
        for i, c in enumerate(lay.clips):
            if i % 50 == 0:
                check()
                progress(0.05 + 0.35 * i / max(1, len(lay.clips)), f"Placing voices ({i}/{len(lay.clips)})")
            ln = by_id[c.line_id]
            take = ln.get("take")
            if not take or c.estimated:
                continue
            raw = projects.get_take(take["id"])
            if raw is None or not Path(raw["path"]).exists():
                continue
            x, _ = aio.read(raw["path"])
            ts = int(raw["trim_start_ms"] * SR / 1000)
            te = len(x) - int(raw["trim_end_ms"] * SR / 1000)
            x = aio.fade(x[ts:te], SR, 3, 8)
            key = c.speaker_id or "unassigned"
            if key not in tracks:
                tracks[key] = bufs.new(1)
            spk = speakers.get(key, {})
            gain = aio.db_to_gain(c.gain_db + float(raw.get("gain_db") or 0) + float(spk.get("gain_db") or 0))
            start = int(c.start_ms * SR / 1000)
            _place(tracks[key], x, start, gain)
            intervals.append((start, start + len(x)))

        progress(0.45, "Processing speaker buses…")
        bus = ps.get("bus", {})
        for key in list(tracks):
            check()
            tracks[key] = _process_track(work, f"spk_{key}", tracks[key], _bus_filters(bus))

        progress(0.6, "Music & effects…")
        music = bufs.new(2) if items else None
        sfx = bufs.new(2) if any(i["track"] == "sfx" for i in items) else None
        env = speech_envelope(n, intervals) if items else None
        cache: dict[str, np.ndarray] = {}
        for it in items:
            check()
            a = _load_asset(it["asset_path"], cache)
            off = int(int(it.get("offset_ms") or 0) * SR / 1000)
            a = a[off:]
            start = int(int(it["start_ms"]) * SR / 1000)
            end_ms = it.get("end_ms")
            length = int((int(end_ms) - int(it["start_ms"])) * SR / 1000) if end_ms else len(a)
            if it.get("loop") and length > len(a) > 0:
                reps = length // len(a) + 1
                a = np.tile(a, (reps, 1))
            a = a[:length].copy()
            fi = int(int(it.get("fade_in_ms") or 0) * SR / 1000)
            fo = int(int(it.get("fade_out_ms") or 0) * SR / 1000)
            if fi:
                a[: min(fi, len(a))] *= np.linspace(0, 1, min(fi, len(a)), dtype=np.float32)[:, None]
            if fo:
                k = min(fo, len(a))
                a[-k:] *= np.linspace(1, 0, k, dtype=np.float32)[:, None]
            g = aio.db_to_gain(float(it.get("gain_db") or 0))
            target = sfx if it["track"] == "sfx" and sfx is not None else music
            assert target is not None
            seg_end = min(n, start + len(a))
            if seg_end <= start:
                continue
            seg = a[: seg_end - start] * g
            if it.get("duck", True) and env is not None:
                duck = 1.0 - env[start:seg_end] * (1.0 - aio.db_to_gain(DUCK_DB))
                seg = seg * duck[:, None]
            target[start:seg_end] += seg

        progress(0.7, "Summing…")
        stereo = bufs.new(2)
        for key, tr in tracks.items():
            spk = speakers.get(key, {})
            pan = float(spk.get("pan") or 0)
            if ps.get("stereo_hosts") and not pan and len(tracks) == 2:
                pan = -0.15 if key == list(tracks)[0] else 0.15
            lg, rg = _pan_gains(pan)
            stereo[:, 0] += tr * lg * np.sqrt(2)
            stereo[:, 1] += tr * rg * np.sqrt(2)
        if music is not None:
            stereo += music
        if sfx is not None:
            stereo += sfx
        if ps.get("room_tone"):
            rng = np.random.default_rng(7)
            white = rng.standard_normal(n).astype(np.float32)
            pink = np.convolve(white, np.array([0.049922035, -0.095993537, 0.050612699, -0.004408786], np.float32), "same")
            pink *= aio.db_to_gain(ROOM_TONE_DBFS) / (np.sqrt(np.mean(pink**2)) + 1e-9)
            stereo += pink[:, None]
        if range_ms:
            a, b = int(range_ms[0] * SR / 1000), int(range_ms[1] * SR / 1000)
            stereo = stereo[a:b]
        premaster = work / "premaster.wav"
        aio.write(premaster, np.asarray(stereo))

        stems: dict[str, Path] = {}
        if want_stems:
            progress(0.75, "Writing stems…")
            stem_dir = out_path.parent / "stems"
            stem_dir.mkdir(exist_ok=True)
            for key, tr in tracks.items():
                name = speakers.get(key, {}).get("name", key)
                stems[name] = aio.write(stem_dir / f"{_safe(name)}.wav", np.asarray(tr), SR, subtype="PCM_24")
            if music is not None:
                stems["Music"] = aio.write(stem_dir / "Music.wav", np.asarray(music), SR, subtype="PCM_24")
            if sfx is not None:
                stems["SFX"] = aio.write(stem_dir / "SFX.wav", np.asarray(sfx), SR, subtype="PCM_24")

        progress(0.8, "Mastering…")
        check()
        lufs, tp = master(premaster, out_path, preset)
        if abs(lufs - preset["lufs"]) > 1.0:
            warnings.append(f"Final loudness {lufs:.1f} LUFS differs from target {preset['lufs']} LUFS")
        progress(1.0, "Mix complete")
        return MixResult(master_path=out_path, duration_ms=int(len(stereo) * 1000 / SR), lufs=lufs, true_peak=tp,
                         stems=stems, preset=preset, warnings=warnings)
    finally:
        bufs.cleanup()
        for leftover in work.glob("*"):
            try:
                leftover.unlink()
            except (PermissionError, IsADirectoryError):
                pass


def _safe(name: str) -> str:
    return "".join(c if c.isalnum() or c in "-_ " else "_" for c in name).strip() or "track"


def master(src: Path, dst: Path, preset: dict[str, Any]) -> tuple[float, float]:
    """Two-pass loudnorm (linear) + true-peak limiter; returns measured (LUFS, dBTP) of the result."""
    target, tp = float(preset["lufs"]), float(preset["true_peak"])
    channels = int(preset.get("channels", 2))
    x, sr = aio.read(src, mono=False)
    if not np.any(x):
        aio.write(dst, x if channels == 2 else x.mean(axis=1), sr)
        return -70.0, -120.0
    measured = ffmpeg.loudnorm_measure(src, target, tp)
    limit = 10 ** ((tp - 0.3) / 20)
    filters = [ffmpeg.loudnorm_filter(measured, target, tp), f"aresample={SR}",
               f"alimiter=limit={limit:.4f}:attack=5:release=50:level=disabled"]
    tmp = dst.with_name(f".tmp-{os.getpid()}-{dst.name}")
    ffmpeg.run(["-i", str(src), "-af", ",".join(filters), "-ac", str(channels), "-c:a", "pcm_f32le", "-ar", str(SR), str(tmp)])
    y, _ = aio.read(tmp, mono=False)
    lufs = integrated_lufs(y, SR)
    # small linear correction if loudnorm fell back to dynamic mode or the limiter pulled level down
    if lufs > -69 and abs(lufs - target) > 0.4:
        y = y * aio.db_to_gain(target - lufs)
        peak_lim = 10 ** ((tp - 0.3) / 20)
        peak = float(np.max(np.abs(y)))
        if peak > peak_lim:
            y = np.tanh(y / peak_lim) * peak_lim  # gentle soft-clip guard
        lufs = integrated_lufs(y, SR)
    aio.write(tmp, y, SR)
    os.replace(tmp, dst)
    return lufs, true_peak_db(y if y.ndim == 1 else y, SR)
