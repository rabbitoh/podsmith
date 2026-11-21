"""Unified non-verbal tag handling (MASTER_PROMPT §8.7)."""

from __future__ import annotations

import re

UNIFIED_TAGS = ["laugh", "chuckle", "sigh", "gasp", "cough", "clears throat", "groan", "sniff", "crying", "shush",
                "breath", "hmm", "whisper"]
TAG_RE = re.compile(r"\[(/?)([a-zA-Z][a-zA-Z ]*)\]")


def find_tags(text: str) -> list[str]:
    """Non-verbal tags in the text (delivery cues such as ``[slow]`` are not tags)."""
    return [n for m in TAG_RE.finditer(text) if not m.group(1) and (n := m.group(2).strip().lower()) in UNIFIED_TAGS]


def map_tags(text: str, native: dict[str, str]) -> tuple[str, list[str]]:
    """Replace unified tags with the engine's native spelling; drop unsupported ones.

    ``native`` maps unified name -> native token. ``[whisper]…[/whisper]`` spans are kept only if the engine
    lists "whisper"; otherwise the markers are removed and the words kept.
    Returns (text_for_engine, dropped_tag_names).
    """
    from ..script.cues import strip_cues  # delivery cues ([slower, deliberate]) are never spoken

    text = strip_cues(text)
    dropped: list[str] = []

    def repl(m: re.Match[str]) -> str:
        closing, name = m.group(1), m.group(2).strip().lower()
        if name in native:
            token = native[name]
            if closing:
                return token.replace("[", "[/", 1) if token.startswith("[") else ""
            return token
        if not closing:
            dropped.append(name)
        return " "

    out = TAG_RE.sub(repl, text)
    out = re.sub(r"\s{2,}", " ", out).strip()
    return out, sorted(set(dropped))
