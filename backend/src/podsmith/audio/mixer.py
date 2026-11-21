"""Mixdown and mastering (MASTER_PROMPT §8.5 E), streaming in fixed windows so memory stays bounded for
multi-hour projects.

Pipeline:
1. Speaker tracks are rendered window-by-window (30 s) from the computed layout into dry WAV files.
2. Each speaker bus (low-cut, de-esser, compressor) is processed file-to-file by FFmpeg.
3. Music/SFX are rendered window-by-window with a deterministic speech-activity ducking envelope.
4. A windowed stereo sum (pan, room tone) writes the premaster.
5. Two-pass loudnorm + true-peak limiter (FFmpeg, streaming); final LUFS/TP read from FFmpeg's measurement.
"""

from __future__ import annotations

import logging
import os
import shutil
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

from .. import projects
from ..db import database
from ..db import seed as settings
from . import effects, ffmpeg
from . import io as aio
from .loudness import StreamingMeter, measure_file

log = logging.getLogger("podsmith.mixer")

SR = aio.SR
WINDOW = SR * 30
DUCK_DB = -12.0
DUCK_ATTACK_MS = 250
DUCK_RELEASE_MS = 600
DUCK_LOOKAHEAD_MS = 150
ROOM_TONE_DBFS = -60.0
FRAME = 480  # 10 ms envelope frames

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


# ---- pure helpers (unit-tested) -----------------------------------------------------------------


def speech_envelope_frames(n_frames: int, intervals: list[tuple[int, int]]) -> np.ndarray:
    """0..1 'speech active' per 10 ms frame with look-ahead, attack and release smoothing."""
    active = np.zeros(n_frames, dtype=np.float32)
    look = int(DUCK_LOOKAHEAD_MS * SR / 1000) // FRAME
    for s, e in intervals:
        a = max(0, s // FRAME - look)
        b = min(n_frames, e // FRAME + 1)
        active[a:b] = 1.0
    att = 1.0 / max(1, int(DUCK_ATTACK_MS * SR / 1000) // FRAME)
    rel = 1.0 / max(1, int(DUCK_RELEASE_MS * SR / 1000) // FRAME)
    env = np.empty_like(active)
    cur = 0.0
    for i, target in enumerate(active):
        cur = min(target, cur + att) if target > cur else max(target, cur - rel)
        env[i] = cur
    return env


def speech_envelope(n: int, intervals: list[tuple[int, int]], frame: int = FRAME) -> np.ndarray:
    """Per-sample envelope (convenience for short mixes/tests)."""
    return np.repeat(speech_envelope_frames(n // frame + 1, intervals), frame)[:n]


def _pan_gains(pan: float) -> tuple[float, float]:
    angle = (max(-1.0, min(1.0, pan)) + 1) * np.pi / 4
    return float(np.cos(angle)) * np.sqrt(2), float(np.sin(angle)) * np.sqrt(2)


def _bus_filters(bus: dict[str, Any]) -> list[str]:
    f = []
    if bus.get("highpass", True):
        f.append("highpass=f=70")
    if bus.get("deesser", True):
        f.append("deesser=i=0.4")
    if bus.get("compressor", True):
        f.append("acompressor=threshold=0.1:ratio=2.5:attack=10:release=150:makeup=1")
    return f


def _safe(name: str) -> str:
    return "".join(c if c.isalnum() or c in "-_ " else "_" for c in name).strip() or "track"


class _AudioCache:
    """Small LRU of decoded clips/assets (takes are short; music files are read once)."""

    def __init__(self, limit: int = 64):
        self.limit = limit
        self.data: OrderedDict[str, np.ndarray] = OrderedDict()

    def get(self, key: str, loader: Callable[[], np.ndarray]) -> np.ndarray:
        if key in self.data:
            self.data.move_to_end(key)
            return self.data[key]
        arr = loader()
        self.data[key] = arr
        if len(self.data) > self.limit:
            self.data.popitem(last=False)
        return arr


# ---- placement -------------------------------------------------------------------------------


@dataclass
class _Placed:
    start: int  # sample
    key: str  # cache key / path
    trim_start: int
    length: int
    gain: float


def _resolve_items(pid: str, lay: Any, total_ms: int) -> tuple[list[dict[str, Any]], list[str]]:
    """Timeline items + cue lines resolved to assets by name."""
    items = [dict(i, asset_path=projects.get_asset(i["asset_id"])["path"]) for i in projects.list_timeline_items(pid)]
    warnings = []
    music_cues = [c for c in lay.cues if c.kind == "music_cue"]
    for c in lay.cues:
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
        cue = c.cue or {}
        items.append({"asset_path": asset["path"], "track": "music" if c.kind == "music_cue" else "sfx",
                      "start_ms": c.start_ms, "end_ms": end, "offset_ms": 0, "gain_db": float(cue.get("gain_db", 0.0)),
                      "fade_in_ms": int(cue.get("fade_ms", 0)), "fade_out_ms": int(cue.get("fade_ms", 0)) or (800 if end else 0),
                      "duck": bool(cue.get("duck", c.kind == "music_cue")), "loop": bool(cue.get("loop"))})
    return items, warnings


SCENE_BUS = "Scene"  # scenes mix on their own centred bus (and stem), since one clip holds several speakers


def _scene_placements(lay: Any) -> list[_Placed]:
    from .. import scenes

    out = []
    for sc in getattr(lay, "scenes", []):
        row = scenes.get(sc.scene_id)
        if row.get("path") and Path(row["path"]).exists():
            out.append(_Placed(int(sc.start_ms * SR / 1000), row["path"], 0,
                               int((sc.end_ms - sc.start_ms) * SR / 1000), 1.0))
    return out


def _process_buses(dry: dict[str, Path], work: Path, filters: list[str]) -> dict[str, Path]:
    """Run the speaker-bus chain on each dry track, in parallel FFmpeg processes (each is single-threaded)."""
    if not filters:
        return dict(dry)

    def one(i: int, path: Path) -> Path:
        outp = work / f"bus_{i}.wav"
        ffmpeg.run(["-i", str(path), "-af", ",".join(filters), "-c:a", "pcm_f32le", "-ar", str(SR), str(outp)])
        path.unlink(missing_ok=True)
        return outp

    workers = max(1, min(len(dry), (os.cpu_count() or 2) // 2))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {key: pool.submit(one, i, path) for i, (key, path) in enumerate(dry.items())}
        return {key: f.result() for key, f in futures.items()}


def _stereo_asset(path: str, work: Path) -> np.ndarray:
    tmp = work / f"asset_{abs(hash(path))}.wav"
    if not tmp.exists():
        ffmpeg.to_wav(path, tmp, SR, 2)
    data, _ = aio.read(tmp, mono=False)
    return data if data.ndim == 2 else np.stack([data, data], axis=1)


def _render_items_window(items: list[dict[str, Any]], track: str, w0: int, w1: int, env: np.ndarray | None,
                         cache: _AudioCache, work: Path) -> np.ndarray | None:
    out: np.ndarray | None = None
    for it in items:
        if it["track"] != track:
            continue
        start = int(int(it["start_ms"]) * SR / 1000)
        a = cache.get(f"asset:{it['asset_path']}", lambda p=it["asset_path"]: _stereo_asset(p, work))
        off = int(int(it.get("offset_ms") or 0) * SR / 1000)
        src_len = max(0, len(a) - off)
        end_ms = it.get("end_ms")
        length = int((int(end_ms) - int(it["start_ms"])) * SR / 1000) if end_ms else src_len
        if not it.get("loop"):
            length = min(length, src_len)
        if length <= 0 or start >= w1 or start + length <= w0:
            continue
        s0, s1 = max(w0, start), min(w1, start + length)
        rel = np.arange(s0 - start, s1 - start)  # positions within the item
        if src_len == 0:
            continue
        idx = off + (rel % src_len if it.get("loop") else rel)
        seg = a[idx].copy()
        fi = int(int(it.get("fade_in_ms") or 0) * SR / 1000)
        fo = int(int(it.get("fade_out_ms") or 0) * SR / 1000)
        g = np.ones(len(rel), dtype=np.float32)
        if fi:
            g *= np.clip(rel / fi, 0, 1)
        if fo:
            g *= np.clip((length - rel) / fo, 0, 1)
        g *= aio.db_to_gain(float(it.get("gain_db") or 0))
        if it.get("duck", True) and env is not None:
            fr = env[(np.arange(s0, s1) // FRAME).clip(0, len(env) - 1)]
            g *= 1.0 - fr * (1.0 - aio.db_to_gain(DUCK_DB))
        seg *= g[:, None]
        if out is None:
            out = np.zeros((w1 - w0, 2), dtype=np.float32)
        out[s0 - w0 : s1 - w0] += seg
    return out


# ---- main entry -------------------------------------------------------------------------------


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
    items, w2 = _resolve_items(pid, lay, total_ms)
    warnings += w2
    for it in items:
        if it.get("end_ms"):
            total_ms = max(total_ms, int(it["end_ms"]))
        else:
            total_ms = max(total_ms, int(it["start_ms"]) + int(ffmpeg.duration_s(it["asset_path"]) * 1000))
    n = int(total_ms * SR / 1000)
    work = out_path.parent / ".mixwork"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    try:
        # -- placements per track
        placed: dict[str, list[_Placed]] = {}
        intervals: list[tuple[int, int]] = []
        with database.connect() as conn:
            fx_by_speaker = projects.speaker_effects(conn, pid)  # voice effects, rendered here if not yet cached
        for c in lay.clips:
            if c.scene_id:  # voiced by its scene's audio (placed below), not by the line's own take
                continue
            take = by_id[c.line_id].get("take")
            if not take or c.estimated:
                continue
            raw = projects.get_take(take["id"])
            if raw is None or not Path(raw["path"]).exists():
                continue
            trim_s = int(raw["trim_start_ms"] * SR / 1000)
            length = int((raw["duration_ms"] - raw["trim_start_ms"] - raw["trim_end_ms"]) * SR / 1000)
            key = c.speaker_id or "unassigned"
            spk = speakers.get(key, {})
            gain = aio.db_to_gain(c.gain_db + float(raw.get("gain_db") or 0) + float(spk.get("gain_db") or 0))
            start = int(c.start_ms * SR / 1000)
            path = str(effects.ensure_fx(Path(raw["path"]), fx_by_speaker[key])) if key in fx_by_speaker else raw["path"]
            placed.setdefault(key, []).append(_Placed(start, path, trim_s, max(0, length), gain))
            intervals.append((start, start + max(0, length)))
        for sp in _scene_placements(lay):
            placed.setdefault(SCENE_BUS, []).append(sp)
            intervals.append((sp.start, sp.start + sp.length))
        for lst in placed.values():
            lst.sort(key=lambda x: x.start)

        # -- 1. dry speaker tracks, windowed
        progress(0.05, "Placing voices…")
        cache = _AudioCache(96)
        dry: dict[str, Path] = {k: work / f"dry_{i}.wav" for i, k in enumerate(placed)}
        writers = {k: sf.SoundFile(str(dry[k]), "w", SR, 1, "FLOAT") for k in placed}
        try:
            ptr = dict.fromkeys(placed, 0)
            for w0 in range(0, n, WINDOW):
                check()
                w1 = min(n, w0 + WINDOW)
                for key, lst in placed.items():
                    buf = np.zeros(w1 - w0, dtype=np.float32)
                    i = ptr[key]
                    while i < len(lst) and lst[i].start + lst[i].length <= w0:
                        i += 1
                    ptr[key] = i
                    j = i
                    while j < len(lst) and lst[j].start < w1:
                        pc = lst[j]
                        clip = cache.get(pc.key, lambda path=pc.key, ts=pc.trim_start, ln=pc.length: aio.fade(aio.read(path)[0][ts : ts + ln], SR, 3, 8))
                        s0, s1 = max(w0, pc.start), min(w1, pc.start + len(clip))
                        if s1 > s0:
                            buf[s0 - w0 : s1 - w0] += clip[s0 - pc.start : s1 - pc.start] * pc.gain
                        j += 1
                    writers[key].write(buf)
                progress(0.05 + 0.25 * w1 / n, f"Placing voices ({int(w1 / SR / 60)}/{int(n / SR / 60)} min)")
        finally:
            for wr in writers.values():
                wr.close()

        # -- 2. bus processing (FFmpeg, streaming; one process per speaker, run in parallel)
        progress(0.32, "Processing speaker buses…")
        check()
        bus_files = _process_buses(dry, work, _bus_filters(ps.get("bus", {})))

        # -- 3/4. music/sfx + windowed stereo sum
        progress(0.45, "Music, effects and summing…")
        env = speech_envelope_frames(n // FRAME + 1, intervals) if items else None
        has_music = any(i["track"] == "music" for i in items)
        has_sfx = any(i["track"] == "sfx" for i in items)
        premaster = work / "premaster.wav"
        stem_writers: dict[str, sf.SoundFile] = {}
        stem_paths: dict[str, Path] = {}
        if want_stems:
            stem_dir = out_path.parent / "stems"
            stem_dir.mkdir(exist_ok=True)
            for key in bus_files:
                name = speakers.get(key, {}).get("name", key)
                stem_paths[name] = stem_dir / f"{_safe(name)}.wav"
            if has_music:
                stem_paths["Music"] = stem_dir / "Music.wav"
            if has_sfx:
                stem_paths["SFX"] = stem_dir / "SFX.wav"
        readers = {k: sf.SoundFile(str(pth), "r") for k, pth in bus_files.items()}
        pans: dict[str, tuple[float, float]] = {}
        for idx_k, key in enumerate(bus_files):
            pan = float(speakers.get(key, {}).get("pan") or 0)
            if ps.get("stereo_hosts") and not pan and len(bus_files) == 2:
                pan = -0.15 if idx_k == 0 else 0.15
            pans[key] = _pan_gains(pan)
        rng = np.random.default_rng(7)
        a0, a1 = (int(range_ms[0] * SR / 1000), int(range_ms[1] * SR / 1000)) if range_ms else (0, n)
        out_w = sf.SoundFile(str(premaster), "w", SR, 2, "FLOAT")
        meter = StreamingMeter(SR, 2)
        try:
            for name, pth in stem_paths.items():
                ch = 2 if name in ("Music", "SFX") else 1
                stem_writers[name] = sf.SoundFile(str(pth), "w", SR, ch, "PCM_24")
            asset_cache = _AudioCache(16)
            for w0 in range(0, n, WINDOW):
                check()
                w1 = min(n, w0 + WINDOW)
                mix = np.zeros((w1 - w0, 2), dtype=np.float32)
                for key, rd in readers.items():
                    x = rd.read(w1 - w0, dtype="float32")
                    if len(x) < w1 - w0:
                        x = np.pad(x, (0, w1 - w0 - len(x)))
                    lg, rg = pans[key]
                    mix[:, 0] += x * lg
                    mix[:, 1] += x * rg
                    if want_stems:
                        stem_writers[speakers.get(key, {}).get("name", key)].write(x)
                for track in ("music", "sfx"):
                    if (track == "music" and has_music) or (track == "sfx" and has_sfx):
                        part = _render_items_window(items, track, w0, w1, env, asset_cache, work)
                        if part is None:
                            part = np.zeros((w1 - w0, 2), dtype=np.float32)
                        mix += part
                        if want_stems:
                            stem_writers["Music" if track == "music" else "SFX"].write(part)
                if ps.get("room_tone"):
                    white = rng.standard_normal(w1 - w0).astype(np.float32)
                    pink = np.convolve(white, np.array([0.049922035, -0.095993537, 0.050612699, -0.004408786], np.float32), "same")
                    pink *= aio.db_to_gain(ROOM_TONE_DBFS) / (np.sqrt(np.mean(pink**2)) + 1e-9)
                    mix += pink[:, None]
                s0, s1 = max(w0, a0), min(w1, a1)
                if s1 > s0:
                    out_w.write(mix[s0 - w0 : s1 - w0])
                    meter.feed(mix[s0 - w0 : s1 - w0])
                progress(0.45 + 0.3 * w1 / n, f"Summing ({int(w1 / SR / 60)}/{int(n / SR / 60)} min)")
        finally:
            out_w.close()
            for rd in readers.values():
                rd.close()
            for wr in stem_writers.values():
                wr.close()

        # -- 5. mastering
        progress(0.78, "Mastering…")
        check()
        lufs, tp = master(premaster, out_path, preset, measured=(meter.integrated(), meter.true_peak_db()))
        if abs(lufs - preset["lufs"]) > 1.0:
            warnings.append(f"Final loudness {lufs:.1f} LUFS differs from target {preset['lufs']} LUFS")
        dur_ms = int(sf.info(str(out_path)).frames * 1000 / SR)
        progress(1.0, "Mix complete")
        return MixResult(master_path=out_path, duration_ms=dur_ms, lufs=lufs, true_peak=tp, stems=stem_paths,
                         preset=preset, warnings=warnings)
    finally:
        shutil.rmtree(work, ignore_errors=True)


MAX_GAIN_PASSES = 3


def master(src: Path, dst: Path, preset: dict[str, Any], measured: tuple[float, float] | None = None) -> tuple[float, float]:
    """Linear gain to the loudness target + true-peak limiter (FFmpeg, streaming).

    Loudness is measured in Python with a streaming BS.1770 meter (`measured` may be passed in when the caller
    already metered `src` while writing it). FFmpeg's loudnorm is avoided: it resamples to 192 kHz internally
    and took ~3 minutes per pass on a 2.8-hour episode. Returns the measured (LUFS, dBTP) of the final file."""
    target, tp = float(preset["lufs"]), float(preset["true_peak"])
    channels = int(preset.get("channels", 2))
    lufs, _ = measured or measure_file(src)
    if lufs <= -69:
        shutil.copyfile(src, dst)
        return -70.0, -120.0
    limiter = f"alimiter=limit={10 ** ((tp - 0.3) / 20):.4f}:attack=5:release=50:level=disabled"
    cur, peak = src, 0.0
    for i in range(MAX_GAIN_PASSES):
        tmp = dst.with_name(f".tmp{i}-{os.getpid()}-{dst.name}")
        args = ["-i", str(cur), "-af", f"volume={target - lufs:.3f}dB,{limiter}"]
        if i == 0:
            args += ["-ac", str(channels)]
        ffmpeg.run([*args, "-c:a", "pcm_f32le", "-ar", str(SR), str(tmp)])
        if cur != src:
            cur.unlink(missing_ok=True)
        cur = tmp
        lufs, peak = measure_file(cur)
        # the limiter (or a mono downmix) can pull the level below target: correct with another linear pass
        if abs(lufs - target) <= 0.3:
            break
    os.replace(cur, dst)
    return lufs, peak


__all__ = ["MixResult", "master", "mix_project", "speech_envelope", "speech_envelope_frames"]
