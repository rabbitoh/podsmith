"""Timeline gap model (MASTER_PROMPT §8.5 D). Pure functions: lines + durations -> layout.

One source of truth for the timeline UI, mixdown and captions.
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from typing import Any

SAME_SPEAKER_MS = 120
SPEAKER_CHANGE_MS = 280
AFTER_QUESTION_MS = 200
AFTER_TRAIL_MS = 60
AFTER_CHAPTER_MS = 900
JITTER_MS = 70
MIN_OVERLAP_OFFSET_MS = 150
BACKCHANNEL_GAIN_DB = -4.0
EST_CPS = 15.0


@dataclass
class LayoutParams:
    pace: float = 1.0
    same_speaker_ms: int = SAME_SPEAKER_MS
    jitter: bool = True

    @classmethod
    def for_project(cls, project_type: str, settings: dict[str, Any]) -> LayoutParams:
        same = 450 if project_type == "narration" else SAME_SPEAKER_MS
        return cls(pace=float(settings.get("pace", 1.0)), same_speaker_ms=same,
                   jitter=bool(settings.get("jitter", True)))


@dataclass
class LineIn:
    id: str
    kind: str
    speaker_id: str | None = None
    text: str = ""
    duration_ms: int | None = None  # None -> estimated from text
    gap_ms: int | None = None
    pinned_start_ms: int | None = None
    parent_line_id: str | None = None
    anchor_ratio: float | None = None
    cue: dict[str, Any] | None = None
    scene: SceneIn | None = None  # kind == "scene": a rendered block of lines placed as one clip


@dataclass
class SceneSeg:
    """One line inside a scene; times are relative to the scene start."""

    line_id: str
    kind: str
    speaker_id: str | None
    text: str
    start_ms: int
    end_ms: int


@dataclass
class SceneIn:
    scene_id: str
    duration_ms: int
    segments: list[SceneSeg]


@dataclass
class SceneClip:
    scene_id: str
    start_ms: int
    end_ms: int
    line_ids: list[str]


@dataclass
class Clip:
    line_id: str
    kind: str
    speaker_id: str | None
    start_ms: int
    end_ms: int
    estimated: bool
    overlap: bool = False
    gain_db: float = 0.0
    scene_id: str | None = None  # set for lines voiced inside a scene: the mixer plays the scene, not the line


@dataclass
class Cue:
    line_id: str
    kind: str  # music_cue | sfx_cue
    start_ms: int
    cue: dict[str, Any] = field(default_factory=dict)


@dataclass
class Chapter:
    line_id: str
    title: str
    start_ms: int


@dataclass
class Layout:
    clips: list[Clip]
    cues: list[Cue]
    chapters: list[Chapter]
    duration_ms: int
    scenes: list[SceneClip] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def estimate_ms(text: str) -> int:
    from .qa import spoken_text

    chars = len(spoken_text(text).replace(" ", ""))
    return max(400, int(chars / EST_CPS * 1000) + 200)


def jitter_ms(line_id: str) -> int:
    h = hashlib.sha256(line_id.encode()).digest()
    return int.from_bytes(h[:2], "little") % (2 * JITTER_MS + 1) - JITTER_MS


def auto_gap(prev: LineIn | None, line: LineIn, params: LayoutParams, after_chapter: bool) -> int:
    if prev is None:
        base = AFTER_CHAPTER_MS if after_chapter else 0
        return int(base * params.pace)
    if after_chapter:
        base = AFTER_CHAPTER_MS
    elif prev.text.rstrip().endswith(("…", "...", "—", "–", "-")):
        base = AFTER_TRAIL_MS
    elif prev.speaker_id == line.speaker_id:
        base = params.same_speaker_ms
    elif prev.text.rstrip().endswith("?"):
        base = AFTER_QUESTION_MS
    else:
        base = SPEAKER_CHANGE_MS
    gap = base * params.pace
    if params.jitter and not after_chapter:
        gap += jitter_ms(line.id)
    return int(round(max(0.0, gap)))


def compute(lines: list[LineIn], params: LayoutParams | None = None) -> Layout:
    params = params or LayoutParams()
    clips: list[Clip] = []
    cues: list[Cue] = []
    chapters: list[Chapter] = []
    scenes: list[SceneClip] = []
    by_id: dict[str, Clip] = {}
    prev_line: LineIn | None = None
    prev_clip: Clip | None = None
    cursor = 0  # end of the main conversation so far
    pending_chapter = False
    extra_pause = 0

    for ln in lines:
        if ln.kind == "chapter":
            start = cursor + (int(AFTER_CHAPTER_MS * params.pace) if clips else 0)
            chapters.append(Chapter(line_id=ln.id, title=ln.text, start_ms=start))
            pending_chapter = True
            continue
        if ln.kind == "pause":
            extra_pause += int((ln.cue or {}).get("ms", 1000))
            continue
        if ln.kind in ("music_cue", "sfx_cue"):
            at = cursor + extra_pause + (int(AFTER_CHAPTER_MS * params.pace) if pending_chapter and clips else 0)
            cues.append(Cue(line_id=ln.id, kind=ln.kind, start_ms=at, cue=dict(ln.cue or {})))
            continue

        if ln.kind == "scene" and ln.scene is not None and ln.scene.segments:
            sc = ln.scene
            first = sc.segments[0]
            # the scene starts like its first line would: same gap rules, honouring that line's gap/pin
            head = LineIn(id=first.line_id, kind="speech", speaker_id=first.speaker_id, text=first.text,
                          gap_ms=ln.gap_ms, pinned_start_ms=ln.pinned_start_ms)
            start = max(0, _speech_start(head, prev_line, prev_clip, cursor, extra_pause, pending_chapter,
                                         bool(chapters), params))
            for seg in sc.segments:
                clip = Clip(seg.line_id, seg.kind, seg.speaker_id, start + seg.start_ms, start + seg.end_ms, False,
                            overlap=seg.kind == "backchannel", scene_id=sc.scene_id)
                clips.append(clip)
                by_id[seg.line_id] = clip
            scenes.append(SceneClip(sc.scene_id, start, start + sc.duration_ms, [s.line_id for s in sc.segments]))
            cursor = max(cursor, start + sc.duration_ms)
            last = sc.segments[-1]
            prev_line = LineIn(id=last.line_id, kind="speech", speaker_id=last.speaker_id, text=last.text)
            prev_clip = clips[-1]
            pending_chapter = False
            extra_pause = 0
            continue

        estimated = ln.duration_ms is None
        dur = ln.duration_ms if ln.duration_ms is not None else estimate_ms(ln.text)

        if ln.kind == "backchannel":
            parent = by_id.get(ln.parent_line_id or "") or prev_clip
            if parent is None:
                start = cursor
            else:
                ratio = ln.anchor_ratio if ln.anchor_ratio is not None else 0.6
                start = parent.start_ms + int((parent.end_ms - parent.start_ms) * ratio)
            if ln.pinned_start_ms is not None:
                start = ln.pinned_start_ms
            clip = Clip(ln.id, ln.kind, ln.speaker_id, start, start + dur, estimated, overlap=True,
                        gain_db=BACKCHANNEL_GAIN_DB)
            clips.append(clip)
            by_id[ln.id] = clip
            continue

        # speech
        start = _speech_start(ln, prev_line, prev_clip, cursor, extra_pause, pending_chapter, bool(chapters), params)
        overlap = prev_clip is not None and start < cursor
        clip = Clip(ln.id, ln.kind, ln.speaker_id, max(0, start), max(0, start) + dur, estimated, overlap=overlap)
        clips.append(clip)
        by_id[ln.id] = clip
        cursor = max(cursor, clip.end_ms)
        prev_line, prev_clip = ln, clip
        pending_chapter = False
        extra_pause = 0

    ends = [cursor + extra_pause] + [c.end_ms for c in clips] + [c.start_ms for c in cues] + [s.end_ms for s in scenes]
    end = max(ends) if (clips or cues) else 0
    return Layout(clips=clips, cues=cues, chapters=chapters, duration_ms=int(end), scenes=scenes)


def _speech_start(ln: LineIn, prev_line: LineIn | None, prev_clip: Clip | None, cursor: int, extra_pause: int,
                  pending_chapter: bool, has_chapters: bool, params: LayoutParams) -> int:
    """Start time of a main-conversation line (or a scene's first line) from the gap model."""
    if ln.pinned_start_ms is not None:
        return ln.pinned_start_ms
    if prev_clip is None:
        return cursor + extra_pause + auto_gap(None, ln, params, pending_chapter and has_chapters and cursor > 0)
    gap = ln.gap_ms if ln.gap_ms is not None else auto_gap(prev_line, ln, params, pending_chapter)
    if pending_chapter and ln.gap_ms is None:
        gap = max(gap, int(AFTER_CHAPTER_MS * params.pace))
    start = cursor + gap + extra_pause
    if gap < 0:
        start = max(start, prev_clip.start_ms + MIN_OVERLAP_OFFSET_MS)
    return start
