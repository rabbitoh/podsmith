"""Podsmith script format: parser and canonical serializer (MASTER_PROMPT §8.3).

Must round-trip: ``parse(serialize(elements)).elements == elements`` for canonical elements.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

EMOTIONS = {"neutral", "happy", "excited", "sad", "angry", "fearful", "surprised", "calm", "serious", "sarcastic",
            "whisper", "warm", "playful"}
DEFAULT_BC_RATIO = 0.6
DEFAULT_SPEAKER = "Narrator"

_SPEAKER_RE = re.compile(r"^(?P<name>[A-Za-z][\w .'’\-]{0,40}?)\s*(?:\((?P<mods>[^)]*)\))?\s*:\s*(?P<text>.*)$")
_CUE_RE = re.compile(r"^\{\s*(?P<kind>music|sfx|pause)\s*:\s*(?P<body>[^}]*)\}\s*$", re.I)
_CHAPTER_RE = re.compile(r"^#{1,3}\s*(?:chapter\s*:\s*)?(?P<title>.+?)\s*$", re.I)
_DURATION_RE = re.compile(r"^(-?\d+(?:\.\d+)?)\s*(ms|s)?$", re.I)


@dataclass
class Element:
    kind: str  # speech | backchannel | chapter | music_cue | sfx_cue | pause
    speaker: str | None = None
    text: str = ""
    delivery: dict[str, Any] = field(default_factory=dict)
    gap_ms: int | None = None
    anchor_ratio: float | None = None
    cue: dict[str, Any] | None = None


@dataclass
class ParseWarning:
    line: int
    message: str


@dataclass
class ParseResult:
    elements: list[Element]
    warnings: list[ParseWarning]

    @property
    def speakers(self) -> list[str]:
        seen: list[str] = []
        for e in self.elements:
            if e.speaker and e.speaker not in seen:
                seen.append(e.speaker)
        return seen


def _duration_ms(token: str) -> int | None:
    m = _DURATION_RE.match(token.strip())
    if not m:
        return None
    value = float(m.group(1))
    unit = (m.group(2) or "ms").lower()
    return int(round(value * 1000)) if unit == "s" else int(round(value))


def _split_mods(mods: str) -> list[str]:
    out, buf, quoted = [], "", False
    for ch in mods:
        if ch == '"':
            quoted = not quoted
            buf += ch
        elif ch == "," and not quoted:
            out.append(buf.strip())
            buf = ""
        else:
            buf += ch
    if buf.strip():
        out.append(buf.strip())
    return out


def _apply_mods(el: Element, mods: str, lineno: int, warnings: list[ParseWarning]) -> None:
    for raw in _split_mods(mods):
        tok = raw.strip()
        low = tok.lower()
        if not tok:
            continue
        if tok.startswith('"') and tok.endswith('"') and len(tok) >= 2:
            el.delivery["direction"] = tok[1:-1]
        elif low in EMOTIONS:
            el.delivery["emotion"] = low
        elif re.fullmatch(r"0(\.\d+)?|1(\.0+)?", low):
            el.delivery["intensity"] = float(low)
        elif low.startswith("speed="):
            try:
                el.delivery["speed"] = float(low.split("=", 1)[1])
            except ValueError:
                warnings.append(ParseWarning(lineno, f"bad speed '{tok}'"))
        elif low.startswith("over"):
            ms = _duration_ms(low[4:].strip() or "-300ms")
            if ms is None:
                warnings.append(ParseWarning(lineno, f"bad overlap '{tok}'"))
            else:
                el.gap_ms = -abs(ms)
        elif low.startswith("gap"):
            ms = _duration_ms(low[3:].strip())
            if ms is None:
                warnings.append(ParseWarning(lineno, f"bad gap '{tok}'"))
            else:
                el.gap_ms = ms
        elif low == "bc" or low.startswith("bc "):
            el.kind = "backchannel"
            m = re.search(r"@\s*([01](?:\.\d+)?)", low)
            el.anchor_ratio = float(m.group(1)) if m else DEFAULT_BC_RATIO
        else:
            warnings.append(ParseWarning(lineno, f"unknown direction '{tok}' (kept as free-text direction)"))
            existing = el.delivery.get("direction")
            el.delivery["direction"] = f"{existing}, {tok}" if existing else tok


def _parse_cue(kind: str, body: str, lineno: int, warnings: list[ParseWarning]) -> Element:
    kind = kind.lower()
    parts = body.split()
    if kind == "pause":
        ms = _duration_ms(parts[0]) if parts else None
        if ms is None:
            warnings.append(ParseWarning(lineno, f"bad pause '{body}'"))
            ms = 1000
        return Element(kind="pause", cue={"ms": ms})
    name_tokens, opts = [], {}
    for p in parts:
        if "=" in p:
            k, v = p.split("=", 1)
            opts[k.lower()] = v
        else:
            name_tokens.append(p)
    cue: dict[str, Any] = {"asset": " ".join(name_tokens)}
    for k, v in opts.items():
        if k == "fade":
            cue["fade_ms"] = _duration_ms(v) or 0
        elif k == "duck":
            cue["duck"] = v.lower() not in ("off", "false", "no", "0")
        elif k == "gain":
            try:
                cue["gain_db"] = float(v.lower().removesuffix("db"))
            except ValueError:
                warnings.append(ParseWarning(lineno, f"bad gain '{v}'"))
        elif k == "loop":
            cue["loop"] = v.lower() not in ("off", "false", "no", "0")
        else:
            warnings.append(ParseWarning(lineno, f"unknown cue option '{k}'"))
    return Element(kind="music_cue" if kind == "music" else "sfx_cue", cue=cue)


def parse(text: str) -> ParseResult:
    elements: list[Element] = []
    warnings: list[ParseWarning] = []
    last_speaker: str | None = None
    for lineno, raw in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        line = raw.strip()
        if not line:
            continue
        if m := _CUE_RE.match(line):
            elements.append(_parse_cue(m.group("kind"), m.group("body"), lineno, warnings))
            continue
        if line.startswith("#") and (m := _CHAPTER_RE.match(line)):
            elements.append(Element(kind="chapter", text=m.group("title")))
            continue
        m = _SPEAKER_RE.match(line)
        if m and not m.group("text").startswith("//"):
            name = m.group("name").strip()
            el = Element(kind="speech", speaker=name, text=m.group("text").strip())
            if m.group("mods") is not None:
                _apply_mods(el, m.group("mods"), lineno, warnings)
            last_speaker = name
            elements.append(el)
            continue
        speaker = last_speaker or DEFAULT_SPEAKER
        if last_speaker is None:
            last_speaker = DEFAULT_SPEAKER
        elements.append(Element(kind="speech", speaker=speaker, text=line))
    return ParseResult(elements=elements, warnings=warnings)


def _fmt_num(v: float) -> str:
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return s if s else "0"


def _mods(el: Element) -> list[str]:
    d = el.delivery or {}
    out: list[str] = []
    emotion = d.get("emotion")
    if emotion and emotion != "neutral":
        out.append(emotion)
    intensity = d.get("intensity")
    if intensity is not None and abs(float(intensity) - 0.5) > 1e-9:
        out.append(_fmt_num(float(intensity)))
    speed = d.get("speed")
    if speed is not None and abs(float(speed) - 1.0) > 1e-9:
        out.append(f"speed={_fmt_num(float(speed))}")
    if d.get("direction"):
        out.append(f'"{d["direction"]}"')
    if el.kind == "backchannel":
        ratio = el.anchor_ratio if el.anchor_ratio is not None else DEFAULT_BC_RATIO
        out.append("bc" if abs(ratio - DEFAULT_BC_RATIO) < 1e-9 else f"bc @{_fmt_num(ratio)}")
    if el.gap_ms is not None:
        out.append(f"over {el.gap_ms}ms" if el.gap_ms < 0 else f"gap {el.gap_ms}ms")
    return out


def serialize_element(el: Element) -> str:
    if el.kind == "chapter":
        return f"# Chapter: {el.text}"
    if el.kind == "pause":
        ms = int((el.cue or {}).get("ms", 1000))
        return f"{{pause: {_fmt_num(ms / 1000)}s}}"
    if el.kind in ("music_cue", "sfx_cue"):
        cue = el.cue or {}
        parts = [cue.get("asset", "")]
        if cue.get("fade_ms"):
            parts.append(f"fade={_fmt_num(cue['fade_ms'] / 1000)}s")
        if "duck" in cue and cue["duck"] is False:
            parts.append("duck=off")
        if cue.get("gain_db") is not None:
            parts.append(f"gain={_fmt_num(float(cue['gain_db']))}dB")
        if cue.get("loop"):
            parts.append("loop=on")
        kind = "music" if el.kind == "music_cue" else "sfx"
        return f"{{{kind}: {' '.join(p for p in parts if p)}}}"
    mods = _mods(el)
    head = el.speaker or DEFAULT_SPEAKER
    if mods:
        head += f" ({', '.join(mods)})"
    return f"{head}: {el.text}"


def serialize(elements: list[Element]) -> str:
    return "\n".join(serialize_element(e) for e in elements) + "\n"
