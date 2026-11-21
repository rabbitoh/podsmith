"""Structured outputs for the AI script writer (MASTER_PROMPT §8.6)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Emotion = Literal["neutral", "happy", "excited", "sad", "angry", "fearful", "surprised", "calm", "serious", "sarcastic",
                  "whisper", "warm", "playful"]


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


class ScriptSegment(BaseModel):
    segment_id: str
    lines: list[ScriptLine]
    summary_for_next: str = Field(description="2-3 sentence recap so the next segment continues naturally")
