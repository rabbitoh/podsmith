"""Thin, testable wrapper around the FFmpeg/ffprobe CLIs (all DSP + encoding goes through here)."""

from __future__ import annotations

import glob
import json
import logging
import os
import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any

from ..errors import PodsmithError
from ..util.procs import creationflags

log = logging.getLogger("podsmith.ffmpeg")

_override: str | None = None


def set_override(path: str | None) -> None:
    global _override
    _override = path
    find_ffmpeg.cache_clear()


@lru_cache(maxsize=1)
def find_ffmpeg() -> str | None:
    candidates: list[str] = []
    if _override:
        candidates.append(_override)
    if env := os.environ.get("PODSMITH_FFMPEG"):
        candidates.append(env)
    if found := shutil.which("ffmpeg"):
        candidates.append(found)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates += sorted(
            glob.glob(os.path.join(local, "Microsoft", "WinGet", "Packages", "Gyan.FFmpeg*", "*", "bin", "ffmpeg.exe")),
            reverse=True,
        )
        candidates.append(os.path.join(local, "Microsoft", "WinGet", "Links", "ffmpeg.exe"))
    for c in candidates:
        if c and Path(c).exists():
            return str(Path(c))
    return None


def ffmpeg_bin_dir() -> str | None:
    exe = find_ffmpeg()
    return str(Path(exe).parent) if exe else None


def _exe(name: str) -> str:
    ff = find_ffmpeg()
    if not ff:
        raise PodsmithError("FFMPEG_MISSING", "FFmpeg was not found. Install it from Settings → Diagnostics.", 500)
    if name == "ffmpeg":
        return ff
    sibling = Path(ff).with_name(name + (".exe" if ff.endswith(".exe") else ""))
    return str(sibling) if sibling.exists() else name


def run(args: list[str], check: bool = True, cwd: str | Path | None = None) -> subprocess.CompletedProcess[str]:
    cmd = [_exe("ffmpeg"), "-hide_banner", "-nostdin", "-y", *args]
    log.debug("ffmpeg %s", " ".join(args))
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          creationflags=creationflags(), cwd=str(cwd) if cwd else None)
    if check and proc.returncode != 0:
        tail = "\n".join(proc.stderr.strip().splitlines()[-12:])
        raise PodsmithError("FFMPEG_FAILED", f"FFmpeg failed: {tail}", 500, {"args": args})
    return proc


def probe(path: Path | str) -> dict[str, Any]:
    cmd = [_exe("ffprobe"), "-v", "error", "-print_format", "json", "-show_format", "-show_streams",
           "-show_chapters", str(path)]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          creationflags=creationflags())
    if proc.returncode != 0:
        raise PodsmithError("PROBE_FAILED", f"Could not read media file: {proc.stderr.strip()[-300:]}", 400)
    return json.loads(proc.stdout or "{}")


def duration_s(path: Path | str) -> float:
    info = probe(path)
    try:
        return float(info["format"]["duration"])
    except (KeyError, ValueError):
        return 0.0


def to_wav(src: Path | str, dst: Path | str, sample_rate: int = 48000, channels: int = 1,
           extra_filters: list[str] | None = None, sample_fmt: str = "flt") -> Path:
    """Decode any input to WAV (float by default) with soxr resampling."""
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    filters = [f"aresample={sample_rate}:resampler=soxr"] + (extra_filters or [])
    tmp = dst.with_name(f".tmp-{os.getpid()}-{dst.name}")
    codec = {"flt": "pcm_f32le", "s16": "pcm_s16le", "s24": "pcm_s24le"}[sample_fmt]
    run(["-i", str(src), "-vn", "-ac", str(channels), "-af", ",".join(filters), "-c:a", codec, str(tmp)])
    os.replace(tmp, dst)
    return dst


def atempo_chain(speed: float) -> list[str]:
    """atempo supports 0.5..2.0 per instance; chain for values outside."""
    speed = max(0.25, min(4.0, speed))
    parts = []
    while speed > 2.0:
        parts.append("atempo=2.0")
        speed /= 2.0
    while speed < 0.5:
        parts.append("atempo=0.5")
        speed /= 0.5
    parts.append(f"atempo={speed:.4f}")
    return parts


_LOUDNORM_JSON = re.compile(r"\{\s*\"input_i\".*?\}", re.S)


def loudnorm_measure(src: Path | str, target_i: float = -16.0, target_tp: float = -1.0, lra: float = 11.0) -> dict[str, float]:
    proc = run(["-i", str(src), "-af", f"loudnorm=I={target_i}:TP={target_tp}:LRA={lra}:print_format=json",
                "-f", "null", "-"])
    m = _LOUDNORM_JSON.search(proc.stderr)
    if not m:
        raise PodsmithError("LOUDNORM_FAILED", "Could not measure loudness", 500)
    raw = json.loads(m.group(0))
    return {k: float(v) for k, v in raw.items() if k != "normalization_type"}


def loudnorm_filter(measured: dict[str, float], target_i: float, target_tp: float, lra: float = 11.0) -> str:
    return (
        f"loudnorm=I={target_i}:TP={target_tp}:LRA={lra}:"
        f"measured_I={measured['input_i']}:measured_TP={measured['input_tp']}:"
        f"measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}:"
        f"offset={measured['target_offset']}:linear=true:print_format=summary"
    )


def version() -> str | None:
    try:
        proc = run(["-version"], check=False)
        return proc.stdout.splitlines()[0] if proc.stdout else None
    except PodsmithError:
        return None
