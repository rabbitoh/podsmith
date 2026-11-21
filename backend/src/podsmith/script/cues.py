"""Inline delivery cues in square brackets: ``[slower, deliberate]``, ``[very excited]``, ``[pause]``.

A cue is any bracket that isn't a non-verbal tag (``[laugh]``, ``[sigh]`` … ``[whisper]…[/whisper]``). It is never
spoken. It sets the delivery of the text *after* it, until the next cue or the end of the line, on top of the line's
own modifiers (``NAME (excited, 0.8): …``):

* pace words (``slower``, ``rushed``, ``very slow``) set the speed — this works on every engine;
* emotion words (``excited``, ``sadly``, ``whispering``), optionally with ``very`` / ``slightly`` / ``a bit``, set the
  emotion and its intensity;
* ``pause`` / ``beat`` / ``long pause`` / ``pause 1.5s`` insert silence (and keep the current delivery);
* anything else (``deliberate``, ``leaning in``) becomes the free-text direction, which instruct-capable engines
  (VoxCPM2) follow. A few words both set a pace and stay as direction (``deliberate``, ``urgent``).

Several cues can sit in one bracket, separated by commas (or "and").
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..engines.tags import UNIFIED_TAGS

BRACKET_RE = re.compile(r"\[([^\[\]]*)\]")
NONVERBAL = set(UNIFIED_TAGS)

PACE: dict[str, float] = {
    "very slow": 0.8, "very slowly": 0.8, "much slower": 0.8, "drawn out": 0.85,
    "slow": 0.88, "slower": 0.88, "slowly": 0.88, "unhurried": 0.9, "a bit slower": 0.93, "slightly slower": 0.94,
    "normal pace": 1.0, "normal speed": 1.0,
    "a bit faster": 1.07, "slightly faster": 1.06, "fast": 1.12, "faster": 1.12, "quick": 1.12, "quickly": 1.12,
    "hurried": 1.18, "rushed": 1.2, "rapid": 1.2, "rapidly": 1.2, "very fast": 1.25, "much faster": 1.25,
}
# Style words that imply a pace but say more than speed: they set the pace and stay in the direction.
PACED_STYLE: dict[str, float] = {"deliberate": 0.92, "deliberately": 0.92, "measured": 0.92, "thoughtful": 0.94,
                                 "urgent": 1.1, "urgently": 1.1, "breathless": 1.12, "excitedly fast": 1.15}
EMOTIONS: dict[str, str] = {
    "happy": "happy", "happily": "happy", "cheerful": "happy", "cheerfully": "happy", "joyful": "happy",
    "excited": "excited", "excitedly": "excited", "enthusiastic": "excited", "enthusiastically": "excited",
    "sad": "sad", "sadly": "sad", "melancholy": "sad", "downcast": "sad",
    "angry": "angry", "angrily": "angry", "furious": "angry", "annoyed": "angry", "irritated": "angry",
    "fearful": "fearful", "scared": "fearful", "afraid": "fearful", "nervous": "fearful", "nervously": "fearful",
    "surprised": "surprised", "shocked": "surprised", "amazed": "surprised",
    "calm": "calm", "calmly": "calm", "relaxed": "calm", "soothing": "calm",
    "serious": "serious", "seriously": "serious", "grave": "serious", "solemn": "serious",
    "sarcastic": "sarcastic", "sarcastically": "sarcastic", "wry": "sarcastic",
    "whispering": "whisper", "whispered": "whisper", "whispers": "whisper", "hushed": "whisper",
    "warm": "warm", "warmly": "warm", "kind": "warm", "gentle": "warm", "gently": "warm",
    "playful": "playful", "playfully": "playful", "teasing": "playful", "cheeky": "playful",
    "neutral": "neutral", "flat": "neutral",
}
# Emotion words that carry their own strength.
EMOTION_STRENGTH: dict[str, float] = {"furious": 0.95, "annoyed": 0.35, "irritated": 0.4, "nervous": 0.35,
                                      "nervously": 0.35, "shocked": 0.85, "amazed": 0.7, "joyful": 0.75}
INTENSIFIERS: dict[str, float] = {"very": 0.85, "really": 0.8, "extremely": 0.95, "super": 0.85, "so": 0.8,
                                  "slightly": 0.3, "a bit": 0.35, "a little": 0.3, "somewhat": 0.4, "mildly": 0.3,
                                  "quite": 0.65}
PAUSES: dict[str, int] = {"pause": 500, "beat": 400, "short pause": 300, "brief pause": 300, "long pause": 1200,
                          "longer pause": 1200, "dramatic pause": 1500}
_PAUSE_TIMED = re.compile(r"^(?:pause|beat|silence)\s*(?:of\s*)?(\d+(?:\.\d+)?)\s*(ms|s|sec|secs|seconds?)?$")
_SPEED = re.compile(r"^speed\s*[=:]?\s*(\d+(?:\.\d+)?)x?$")
_SPLIT = re.compile(r"\s*(?:,|;|\band\b)\s*")


@dataclass
class Cue:
    patch: dict[str, Any] = field(default_factory=dict)  # delivery fields: speed / emotion / intensity / direction
    pause_ms: int = 0


@dataclass
class Segment:
    text: str
    patch: dict[str, Any]
    pause_before_ms: int = 0


def is_nonverbal(inner: str) -> bool:
    name = inner.strip().lower().lstrip("/")
    return name in NONVERBAL


def parse_cue(inner: str) -> Cue:
    cue = Cue()
    direction: list[str] = []
    explicit_pace = False  # "slower" beats the gentler pace implied by "deliberate" in the same cue
    for raw in _SPLIT.split(inner.strip()):
        tok = raw.strip()
        low = " ".join(tok.lower().split())
        if not low:
            continue
        if low in PAUSES:
            cue.pause_ms += PAUSES[low]
            continue
        if m := _PAUSE_TIMED.match(low):
            value = float(m.group(1))
            cue.pause_ms += int(value if (m.group(2) or "ms") == "ms" else value * 1000)
            continue
        if m := _SPEED.match(low):
            cue.patch["speed"] = float(m.group(1))
            explicit_pace = True
            continue
        if low in PACE:
            cue.patch["speed"] = PACE[low]
            explicit_pace = True
            continue
        if low in PACED_STYLE:
            if not explicit_pace:
                cue.patch["speed"] = PACED_STYLE[low]
            direction.append(tok)
            continue
        strength, word = None, low
        for adv in sorted(INTENSIFIERS, key=len, reverse=True):
            if low.startswith(adv + " "):
                strength, word = INTENSIFIERS[adv], low[len(adv) + 1:].strip()
                break
        if word in EMOTIONS:
            cue.patch["emotion"] = EMOTIONS[word]
            cue.patch["intensity"] = strength if strength is not None else EMOTION_STRENGTH.get(word, 0.6)
            continue
        if strength is not None and word in PACE:  # "very slow" style combinations not in the table
            base = PACE[word]
            cue.patch["speed"] = round(1 + (base - 1) * (1.6 if strength > 0.5 else 0.5), 3)
            explicit_pace = True
            continue
        direction.append(tok)
    if direction:
        cue.patch["direction"] = ", ".join(direction)
    return cue


def has_cues(text: str) -> bool:
    return any(not is_nonverbal(m.group(1)) for m in BRACKET_RE.finditer(text))


def strip_cues(text: str) -> str:
    """The line without cues (non-verbal tags kept) — what the engine should say."""
    out = BRACKET_RE.sub(lambda m: m.group(0) if is_nonverbal(m.group(1)) else " ", text)
    return " ".join(out.split())


def segments(text: str) -> list[Segment]:
    """Split a line at its cues. Each segment carries the delivery patch of the cue before it (empty = the line's
    own delivery) and any silence to insert before it. Empty trailing segments are dropped."""
    segs: list[Segment] = []
    patch: dict[str, Any] = {}
    pause = 0
    buf: list[str] = []
    pos = 0

    def flush() -> None:
        nonlocal buf, pause
        chunk = " ".join("".join(buf).split())
        if chunk:
            segs.append(Segment(chunk, dict(patch), pause))
            pause = 0
        buf = []

    for m in BRACKET_RE.finditer(text):
        if is_nonverbal(m.group(1)):
            continue
        buf.append(text[pos:m.start()])
        pos = m.end()
        cue = parse_cue(m.group(1))
        if cue.patch or cue.pause_ms:
            flush()
        if cue.patch:
            patch = cue.patch  # a new cue replaces the previous one for the rest of the line
        pause += cue.pause_ms
    buf.append(text[pos:])
    flush()
    return segs


def first_patch(text: str) -> dict[str, Any]:
    """Merged delivery of all cues in a line (later cues win) — for summaries such as engine routing."""
    merged: dict[str, Any] = {}
    for seg in segments(text):
        merged.update(seg.patch)
    return merged
