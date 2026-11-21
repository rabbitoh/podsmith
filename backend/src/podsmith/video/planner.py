"""Shot and chunk planning for talking-head video (pure functions, no I/O).

Shots follow the conversation: the camera is on whoever is speaking. A shot starts when a different speaker's speech
starts and lasts until the next shot, so pauses, music and backchannels stay on the current speaker. Shots shorter
than ``min_shot_ms`` (quick interjections) are folded into the previous shot so the edit doesn't flicker.

Each shot is split into chunks the video model can generate in one go. LTX lengths are 8k + 1 frames: chunk i
generates ``frames`` frames from an audio slice starting at its first frame, keeps the first ``keep`` and, inside a
shot, hands frame ``keep`` (its last frame) to the next chunk as the start image. Every chunk except a shot's last
keeps a multiple of 8 frames, so that hand-off frame is exactly the next chunk's first frame and motion is continuous.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any

FRAME_STEP = 8


@dataclass
class Segment:
    speaker_id: str
    start_ms: int
    end_ms: int


@dataclass
class Shot:
    speaker_id: str
    start_ms: int
    end_ms: int


@dataclass
class Chunk:
    index: int
    shot: int
    speaker_id: str
    start_frame: int  # position in the final video
    keep: int  # frames this chunk contributes
    frames: int  # frames generated (8k + 1, >= keep + 1)
    start_from: str  # "previous" (same shot), "speaker" (that speaker's last frame) or "portrait"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def speech_segments(clips: list[Any], speakers: set[str], range_ms: tuple[int, int] | None = None) -> list[Segment]:
    """Speech clips by speakers that have a portrait, shifted/clipped to the export range."""
    out = []
    for c in clips:
        if c.kind != "speech" or c.speaker_id not in speakers:
            continue
        a, b = c.start_ms, c.end_ms
        if range_ms:
            a, b = max(a, range_ms[0]) - range_ms[0], min(b, range_ms[1]) - range_ms[0]
            if b <= a:
                continue
        out.append(Segment(c.speaker_id, a, b))
    out.sort(key=lambda s: s.start_ms)
    return out


def plan_shots(segments: list[Segment], duration_ms: int, min_shot_ms: int = 2000,
               fallback_speaker: str | None = None) -> list[Shot]:
    if duration_ms <= 0:
        return []
    if not segments:
        return [Shot(fallback_speaker, 0, duration_ms)] if fallback_speaker else []
    starts: list[tuple[int, str]] = []
    for seg in segments:
        if not starts or starts[-1][1] != seg.speaker_id:
            starts.append((seg.start_ms, seg.speaker_id))
    shots = [Shot(spk, 0 if i == 0 else st, starts[i + 1][0] if i + 1 < len(starts) else duration_ms)
             for i, (st, spk) in enumerate(starts)]
    shots = [s for s in shots if s.end_ms > s.start_ms]
    changed = True
    while changed and len(shots) > 1:
        changed = False
        for i, s in enumerate(shots):
            if s.end_ms - s.start_ms >= min_shot_ms:
                continue
            if i == 0:
                shots[1].start_ms = s.start_ms
            else:
                shots[i - 1].end_ms = s.end_ms
            del shots[i]
            changed = True
            break
        merged: list[Shot] = []
        for s in shots:
            if merged and merged[-1].speaker_id == s.speaker_id:
                merged[-1].end_ms = s.end_ms
            else:
                merged.append(s)
        shots = merged
    return shots


def split_frames(n: int, max_keep: int) -> list[int]:
    """Split ``n`` frames into near-equal pieces of at most ``max_keep``; all but the last are multiples of 8."""
    if n <= max_keep:
        return [n]
    count = math.ceil(n / max_keep)
    while True:
        base = (n // count) // FRAME_STEP * FRAME_STEP
        rest = n - base * (count - 1)
        if base > 0 and rest <= max_keep:
            return [base] * (count - 1) + [rest]
        count += 1


def plan_chunks(shots: list[Shot], fps: int, max_chunk_s: float, continuity: str = "speaker") -> list[Chunk]:
    max_keep = max(FRAME_STEP, int(max_chunk_s * fps) // FRAME_STEP * FRAME_STEP)
    chunks: list[Chunk] = []
    seen: set[str] = set()
    for si, shot in enumerate(shots):
        f0 = round(shot.start_ms * fps / 1000)
        f1 = round(shot.end_ms * fps / 1000)
        if f1 <= f0:
            continue
        pos = f0
        for j, keep in enumerate(split_frames(f1 - f0, max_keep)):
            if j > 0:
                start_from = "previous"
            elif continuity == "speaker" and shot.speaker_id in seen:
                start_from = "speaker"
            else:
                start_from = "portrait"
            frames = math.ceil(keep / FRAME_STEP) * FRAME_STEP + 1
            chunks.append(Chunk(len(chunks), si, shot.speaker_id, pos, keep, frames, start_from))
            pos += keep
        seen.add(shot.speaker_id)
    return chunks


def total_frames(chunks: list[Chunk]) -> int:
    return sum(c.keep for c in chunks)
