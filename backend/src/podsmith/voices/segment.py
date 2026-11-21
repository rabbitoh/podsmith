"""Best reference-segment selection for voice anchors (MASTER_PROMPT §8.5 A step 7). Pure."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class WordT:
    word: str
    start: float
    end: float


@dataclass
class Window:
    start: float
    end: float
    score: float
    text: str


def _ends_sentence(w: str) -> bool:
    return w.rstrip("\"')”’").endswith((".", "!", "?"))


def best_window(words: list[WordT], duration: float, min_s: float = 8.0, max_s: float = 12.0,
                target_s: float = 10.0) -> Window:
    """Pick a contiguous stretch of speech ~8–12 s long that ideally starts/ends on sentence boundaries."""
    if duration <= max_s or not words:
        text = " ".join(w.word for w in words)
        return Window(0.0, duration, 1.0, text.strip())
    best: Window | None = None
    for i, w0 in enumerate(words):
        starts_sentence = i == 0 or _ends_sentence(words[i - 1].word)
        speech = 0.0
        for j in range(i, len(words)):
            wj = words[j]
            speech += max(0.0, wj.end - wj.start)
            span = wj.end - w0.start
            if span > max_s:
                break
            if span < min_s:
                continue
            coverage = speech / span if span else 0
            score = coverage
            score += 0.25 if _ends_sentence(wj.word) else 0.0
            score += 0.1 if starts_sentence else 0.0
            score -= abs(span - target_s) * 0.02
            if best is None or score > best.score:
                pad_start = max(0.0, w0.start - 0.15)
                pad_end = min(duration, wj.end + 0.25)
                best = Window(pad_start, pad_end, score, " ".join(w.word for w in words[i : j + 1]).strip())
    if best is None:
        text = " ".join(w.word for w in words)
        return Window(0.0, min(duration, max_s), 0.0, text.strip())
    return best


def energy_window(x: np.ndarray, sr: int, length_s: float = 10.0) -> tuple[float, float]:
    """Fallback without transcripts: the loudest-on-average window (most continuous speech)."""
    total = len(x) / sr
    if total <= length_s:
        return 0.0, total
    hop = int(sr * 0.5)
    win = int(sr * length_s)
    energy = np.square(x.astype(np.float64))
    csum = np.concatenate([[0.0], np.cumsum(energy)])
    best_i, best_e = 0, -1.0
    for i in range(0, len(x) - win, hop):
        e = csum[i + win] - csum[i]
        if e > best_e:
            best_i, best_e = i, e
    return best_i / sr, (best_i + win) / sr


def split_sentences(text: str, max_chars: int) -> list[str]:
    """Split long text into chunks <= max_chars on sentence (then comma, then word) boundaries."""
    import re

    text = " ".join(text.split())
    if len(text) <= max_chars:
        return [text] if text else []
    sentences = re.split(r"(?<=[.!?…])\s+", text)
    chunks: list[str] = []
    cur = ""
    for s in sentences:
        pieces = [s]
        if len(s) > max_chars:
            pieces = re.split(r"(?<=[,;:—])\s+", s)
        for p in pieces:
            while len(p) > max_chars:
                cut = p.rfind(" ", 0, max_chars)
                cut = cut if cut > 0 else max_chars
                if cur:
                    chunks.append(cur)
                    cur = ""
                chunks.append(p[:cut].strip())
                p = p[cut:].strip()
            if not cur:
                cur = p
            elif len(cur) + 1 + len(p) <= max_chars:
                cur = f"{cur} {p}"
            else:
                chunks.append(cur)
                cur = p
    if cur:
        chunks.append(cur)
    return [c for c in chunks if c]
