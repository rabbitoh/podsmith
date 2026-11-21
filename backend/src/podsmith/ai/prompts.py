"""Prompt builders. The system prompt and sources form a stable, cacheable prefix (MASTER_PROMPT §8.6)."""

from __future__ import annotations

import json
from typing import Any

from .presets import AU_RULES, PRESETS, WORDS_PER_MINUTE

SYSTEM = """You are Podsmith's script writer. You write scripts that will be performed by text-to-speech voices, so:
- Write for the ear: short sentences, natural contractions, varied rhythm, no stage directions inside spoken text.
- Every speech line belongs to exactly one cast key from the provided cast.
- Numbers, abbreviations and symbols should be written the way they are spoken when ambiguity would hurt delivery.
- Never invent facts beyond the provided sources when sources are given; if sources are thin, stay general.
- Use emotion/intensity fields to direct delivery instead of describing feelings in the text.
- Only use non-verbal tags from the allowed list, inline in the text like [laugh], and only where natural.
- Backchannels are very short reactions ("yeah", "mm-hm", "right") from a listener while someone else speaks.
- Use overlap_ms (negative, -150 to -500) sparingly for natural interruptions.
- Chapters mark major sections (kind "chapter", text is the title, speaker null)."""


def cast_block(cast: list[dict[str, Any]]) -> str:
    rows = [f"- {c['key']}: {c.get('persona') or 'no persona given'}" for c in cast]
    return "Cast (use these exact keys):\n" + "\n".join(rows)


def sources_block(sources: list[dict[str, Any]]) -> str:
    if not sources:
        return "No source documents were provided."
    parts = []
    for i, s in enumerate(sources, 1):
        parts.append(f"<source index=\"{i}\" title=\"{s['title']}\">\n{s['text']}\n</source>")
    return "Source material:\n" + "\n\n".join(parts)


def brief_block(params: dict[str, Any], cast: list[dict[str, Any]], allowed_tags: list[str]) -> str:
    preset = PRESETS.get(params.get("preset", "cohost"), PRESETS["cohost"])
    minutes = float(params.get("minutes", 10))
    lines = [
        f"Format: {preset['label']}. {preset['structure']}",
        f"Target length: about {minutes:g} minutes (~{int(minutes * WORDS_PER_MINUTE)} spoken words).",
        f"Tone: {params.get('tone') or 'warm, engaging and natural'}.",
        f"Audience: {params.get('audience') or 'curious general listeners'}.",
        f"Backchannel density: {preset['backchannels']}. Non-verbal tag usage: {preset['tags']}.",
        f"Allowed non-verbal tags: {', '.join(f'[{t}]' for t in allowed_tags) or 'none — do not use tags'}.",
        cast_block(cast),
    ]
    if params.get("topic"):
        lines.append(f"Topic / brief from the producer: {params['topic']}")
    if params.get("australian"):
        lines.append(AU_RULES)
    if params.get("intro_outro", True) and preset["speakers"] > 1:
        lines.append("Open with a short hook and welcome; close with a natural sign-off.")
    if params.get("extra"):
        lines.append(f"Extra instructions: {params['extra']}")
    return "\n".join(lines)


def outline_task(params: dict[str, Any]) -> str:
    minutes = float(params.get("minutes", 10))
    n = max(1, min(12, round(minutes / 4)))
    return (f"Create an outline for this episode with about {n} segment(s) whose target_minutes sum to {minutes:g}. "
            "Each segment needs an id (seg1, seg2…), a title, a goal, 2-6 key points drawn from the sources, and the cast keys featured.")


def segment_task(outline: dict[str, Any], segment: dict[str, Any], running_summary: str, index: int, total: int) -> str:
    words = int(float(segment["target_minutes"]) * WORDS_PER_MINUTE)
    position = "the opening segment" if index == 0 else ("the final segment" if index == total - 1 else f"segment {index + 1} of {total}")
    return (
        f"Full outline (for context):\n{json.dumps(outline, ensure_ascii=False)}\n\n"
        f"Write the script for {position}: \"{segment['title']}\" (id {segment['id']}).\n"
        f"Goal: {segment['goal']}\nKey points: {'; '.join(segment['key_points'])}\n"
        f"Target: about {words} spoken words (±15%).\n"
        f"{'Start with a chapter line titled ' + json.dumps(segment['title']) + '.' if total > 1 else ''}\n"
        f"Story so far: {running_summary or '(this is the start)'}\n"
        "Return the lines in order and a short summary_for_next."
    )
