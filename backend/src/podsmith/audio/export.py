"""Encode masters to delivery formats with tags, chapters and cover art (MASTER_PROMPT §8.5 F)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import ffmpeg

CODECS = {
    "wav": ["-c:a", "pcm_s24le"],
    "flac": ["-c:a", "flac", "-sample_fmt", "s32"],
    "mp3": ["-c:a", "libmp3lame"],
    "m4a": ["-c:a", "aac", "-b:a", "160k"],
}


def metadata_args(meta: dict[str, Any]) -> list[str]:
    mapping = {"title": "title", "show": "album", "artist": "artist", "year": "date", "comment": "comment",
               "episode": "track", "genre": "genre"}
    args: list[str] = []
    for k, tag in mapping.items():
        v = meta.get(k)
        if v not in (None, ""):
            args += ["-metadata", f"{tag}={v}"]
    return args


def encode(master: Path, out: Path, fmt: str, *, mp3_kbps: int = 192, mono: bool = False,
           meta: dict[str, Any] | None = None, chapters_file: Path | None = None, cover: Path | None = None) -> Path:
    fmt = fmt.lower()
    if fmt not in CODECS:
        raise ValueError(f"unsupported format {fmt}")
    args = ["-i", str(master)]
    inputs = 1
    chap_idx = cover_idx = None
    if chapters_file is not None and fmt in ("mp3", "m4a", "flac"):
        args += ["-i", str(chapters_file)]
        chap_idx = inputs
        inputs += 1
    if cover is not None and cover.exists() and fmt in ("mp3", "m4a", "flac"):
        args += ["-i", str(cover)]
        cover_idx = inputs
        inputs += 1
    args += ["-map", "0:a"]
    if cover_idx is not None:
        args += ["-map", f"{cover_idx}:v", "-c:v", "mjpeg" if fmt != "m4a" else "copy", "-disposition:v", "attached_pic"]
    if chap_idx is not None:
        args += ["-map_metadata", str(chap_idx), "-map_chapters", str(chap_idx)]
    args += CODECS[fmt]
    if fmt == "mp3":
        args += ["-b:a", f"{mp3_kbps}k", "-id3v2_version", "3", "-write_id3v1", "1"]
    if mono:
        args += ["-ac", "1"]
    args += ["-ar", "48000" if fmt != "mp3" else "44100"]
    args += metadata_args(meta or {})
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f".tmp-{out.name}")
    ffmpeg.run([*args, "-f", {"m4a": "mp4"}.get(fmt, fmt), str(tmp)])
    tmp.replace(out)
    return out
