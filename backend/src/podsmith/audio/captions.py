"""Subtitles, chapters and transcripts built from the layout (MASTER_PROMPT §8.5 F). Pure functions."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

MAX_ROW = 42
MAX_ROWS = 2
MIN_CUE_MS = 1000
MAX_CUE_MS = 7000


@dataclass
class TimedWord:
    word: str
    start_ms: int
    end_ms: int
    speaker: str | None = None


@dataclass
class Cue:
    start_ms: int
    end_ms: int
    text: str
    speaker: str | None = None


def words_for_clip(text: str, start_ms: int, end_ms: int, word_timings: list[dict[str, Any]] | None,
                   trim_start_ms: int = 0, speaker: str | None = None) -> list[TimedWord]:
    """Absolute word timings: from QA transcription when available, else spread evenly over the clip."""
    from .qa import spoken_text

    if word_timings:
        out = []
        for w in word_timings:
            s = int(w["start"] * 1000) - trim_start_ms + start_ms
            e = int(w["end"] * 1000) - trim_start_ms + start_ms
            if e <= start_ms or s >= end_ms:
                continue
            out.append(TimedWord(w["word"], max(start_ms, s), min(end_ms, max(s + 40, e)), speaker))
        if out:
            # prefer the script's words (correct spelling) when counts match
            script_words = spoken_text(text).split()
            if len(script_words) == len(out):
                for tw, sw in zip(out, script_words, strict=True):
                    tw.word = sw
            return out
    words = spoken_text(text).split()
    if not words:
        return []
    total = max(1, end_ms - start_ms)
    weights = [max(1, len(w)) for w in words]
    acc = 0
    out = []
    scale = total / sum(weights)
    for w, wt in zip(words, weights, strict=True):
        s = start_ms + int(acc * scale)
        acc += wt
        out.append(TimedWord(w, s, start_ms + int(acc * scale), speaker))
    return out


def build_cues(words: list[TimedWord], speaker_labels: bool = False) -> list[Cue]:
    cues: list[Cue] = []
    cur: list[TimedWord] = []

    def flush() -> None:
        if not cur:
            return
        text = _wrap(" ".join(w.word for w in cur))
        spk = cur[0].speaker
        if speaker_labels and spk:
            text = f"[{spk}] " + text
        start, end = cur[0].start_ms, cur[-1].end_ms
        if end - start < MIN_CUE_MS:
            end = start + MIN_CUE_MS
        cues.append(Cue(start, end, text, spk))
        cur.clear()

    for i, w in enumerate(words):
        if cur and (w.speaker != cur[-1].speaker or w.start_ms - cur[-1].end_ms > 1200):
            flush()
        candidate = " ".join(x.word for x in cur + [w])
        if cur and (len(candidate) > MAX_ROW * MAX_ROWS or w.end_ms - cur[0].start_ms > MAX_CUE_MS):
            # avoid a 1-2 word orphan cue: if the sentence ends within 2 words, carry 2 words forward
            remaining = 0
            for nxt in words[i:]:
                if nxt.speaker != w.speaker:
                    break
                remaining += 1
                if nxt.word.endswith((".", "?", "!")):
                    break
            if remaining <= 2 and len(cur) > 4:
                carry = cur[-2:]
                del cur[-2:]
                flush()
                cur.extend(carry)
            else:
                flush()
        cur.append(w)
        if w.word.endswith((".", "?", "!")) and len(" ".join(x.word for x in cur)) > MAX_ROW * 0.8:
            flush()
    flush()
    cues = _merge_orphans(cues, speaker_labels)
    for a, b in zip(cues, cues[1:], strict=False):
        if a.end_ms > b.start_ms:
            a.end_ms = max(a.start_ms + 200, b.start_ms - 1)
    return cues


def _merge_orphans(cues: list[Cue], speaker_labels: bool) -> list[Cue]:
    """Fold 1-2 word cues into the previous cue of the same speaker when it still fits on screen."""
    out: list[Cue] = []
    for c in cues:
        body = c.text.split("] ", 1)[1] if speaker_labels and c.text.startswith("[") else c.text
        prev = out[-1] if out else None
        if prev and prev.speaker == c.speaker and len(body.split()) <= 2:
            prev_body = prev.text.split("] ", 1)[1] if speaker_labels and prev.text.startswith("[") else prev.text
            merged = (prev_body.replace("\n", " ") + " " + body).strip()
            wrapped = _wrap(merged)
            fits = len(merged) <= MAX_ROW or ("\n" in wrapped and all(len(r) <= MAX_ROW + 6 for r in wrapped.split("\n")))
            if fits and c.end_ms - prev.start_ms <= MAX_CUE_MS + 1500:
                prev.text = (f"[{prev.speaker}] " if speaker_labels and prev.speaker else "") + wrapped
                prev.end_ms = c.end_ms
                continue
        out.append(c)
    return out


def _wrap(text: str) -> str:
    if len(text) <= MAX_ROW:
        return text
    words = text.split()
    best, best_diff = text, 10**9
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        if len(a) <= MAX_ROW and len(b) <= MAX_ROW + 6:
            diff = abs(len(a) - len(b))
            if diff < best_diff:
                best, best_diff = f"{a}\n{b}", diff
    return best


def _ts(ms: int, sep: str) -> str:
    h, rem = divmod(max(0, ms), 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms_ = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms_:03d}"


def to_srt(cues: list[Cue]) -> str:
    return "\n".join(f"{i}\n{_ts(c.start_ms, ',')} --> {_ts(c.end_ms, ',')}\n{c.text}\n" for i, c in enumerate(cues, 1))


def to_vtt(cues: list[Cue]) -> str:
    body = "\n".join(f"{_ts(c.start_ms, '.')} --> {_ts(c.end_ms, '.')}\n{c.text}\n" for c in cues)
    return "WEBVTT\n\n" + body


def chapters_ffmetadata(chapters: list[dict[str, Any]], total_ms: int, title: str | None = None) -> str:
    lines = [";FFMETADATA1"]
    if title:
        lines.append(f"title={_esc(title)}")
    for i, ch in enumerate(chapters):
        end = chapters[i + 1]["start_ms"] if i + 1 < len(chapters) else total_ms
        lines += ["[CHAPTER]", "TIMEBASE=1/1000", f"START={int(ch['start_ms'])}", f"END={int(max(end, ch['start_ms'] + 1))}",
                  f"title={_esc(ch['title'])}"]
    return "\n".join(lines) + "\n"


def _esc(s: str) -> str:
    return "".join("\\" + c if c in "=;#\\\n" else c for c in s)


def chapters_json(chapters: list[dict[str, Any]]) -> str:
    return json.dumps({"version": "1.2.0", "chapters": [{"startTime": round(c["start_ms"] / 1000, 3), "title": c["title"]}
                                                       for c in chapters]}, indent=2, ensure_ascii=False)


def transcript_text(entries: list[dict[str, Any]], timestamps: bool = False, markdown: bool = False) -> str:
    out = []
    for e in entries:
        if e["kind"] == "chapter":
            out.append(f"\n## {e['text']}\n" if markdown else f"\n=== {e['text']} ===\n")
            continue
        ts = f"[{_ts(e['start_ms'], '.')[:8]}] " if timestamps else ""
        name = f"**{e['speaker']}:**" if markdown else f"{e['speaker']}:"
        out.append(f"{ts}{name} {e['text']}")
    return "\n".join(out).strip() + "\n"
