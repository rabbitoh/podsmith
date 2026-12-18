"""Structured outputs for the AI script writer (MASTER_PROMPT §8.6)."""

from __future__ import annotations

from typing import Any, Literal, get_args

from pydantic import BaseModel, Field, model_validator

Emotion = Literal["neutral", "happy", "excited", "sad", "angry", "fearful", "surprised", "calm", "serious", "sarcastic",
                  "whisper", "warm", "playful"]
EMOTIONS = set(get_args(Emotion))


class OutlineSegment(BaseModel):
    id: str = Field(description="Short stable id like 'seg1'")
    title: str
    goal: str = Field(description="What this segment achieves for the listener")
    key_points: list[str]
    target_minutes: float
    speakers: list[str] = Field(description="Cast keys featured in this segment")


class Outline(BaseModel):
    title: str
    summary: str
    segments: list[OutlineSegment]


class ScriptLine(BaseModel):
    kind: Literal["speech", "backchannel", "chapter", "music_cue", "sfx_cue", "pause"]
    speaker: str | None = Field(default=None, description="Cast key for speech/backchannel lines, else null")
    text: str = Field(description="Words to speak (may include allowed non-verbal tags), chapter title, or cue asset name")
    emotion: Emotion = "neutral"
    intensity: float = Field(default=0.5, ge=0.0, le=1.0)
    direction: str | None = None
    overlap_ms: int | None = Field(default=None, description="Negative value: start this many ms before the previous line ends")

    @model_validator(mode="before")
    @classmethod
    def _lenient(cls, data: Any) -> Any:
        """Accept the near-misses local models make instead of failing the segment (each retry of a local model costs
        minutes): an intensity on a 0–10 or 0–100 scale (LM Studio sent 2), or an emotion outside the list."""
        if not isinstance(data, dict):
            return data
        data = dict(data)
        raw = data.get("intensity")
        if raw is None:
            data.pop("intensity", None)
        elif not isinstance(raw, bool):
            try:
                v = float(str(raw).strip().rstrip("%"))
            except ValueError:
                data.pop("intensity")
            else:
                if 1 < v <= 10:
                    v /= 10
                elif 10 < v <= 100:
                    v /= 100
                data["intensity"] = min(1.0, max(0.0, v))
        emotion = data.get("emotion")
        if emotion is None:
            data.pop("emotion", None)
        elif isinstance(emotion, str) and emotion.strip().lower() not in EMOTIONS:
            from ..script.cues import EMOTIONS as SYNONYMS  # "excitedly", "cheerful", "nervous" …

            word = emotion.strip().lower()
            data["emotion"] = SYNONYMS.get(word, "neutral")
            if word not in SYNONYMS and word:  # keep what the writer meant as a direction
                direction = (data.get("direction") or "").strip()
                data["direction"] = f"{direction}, {word}" if direction else word
        elif isinstance(emotion, str):
            data["emotion"] = emotion.strip().lower()
        return data


class ScriptSegment(BaseModel):
    segment_id: str
    lines: list[ScriptLine]
    summary_for_next: str = Field(description="2-3 sentence recap so the next segment continues naturally")
