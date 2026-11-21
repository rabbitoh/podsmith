"""Unified delivery model -> engine-specific parameters (MASTER_PROMPT §8.7).

Engines receive the unified ``Delivery`` in every request and translate it themselves (each adapter
knows its own syntax). The backend decides *whether* emotion is supported so it can warn the user and
handle speed in post when the engine has no native speed control.
"""

from __future__ import annotations

from typing import Any

from podsmith_engine_sdk.protocol import Capabilities, Delivery

EMOTIONS = ["neutral", "happy", "excited", "sad", "angry", "fearful", "surprised", "calm", "serious", "sarcastic",
            "whisper", "warm", "playful"]


def normalize(raw: dict[str, Any] | None, defaults: dict[str, Any] | None = None) -> Delivery:
    merged = {**(defaults or {}), **{k: v for k, v in (raw or {}).items() if v is not None}}
    emotion = str(merged.get("emotion") or "neutral").lower()
    if emotion not in EMOTIONS:
        emotion = "neutral"
    return Delivery(
        emotion=emotion,
        intensity=float(min(1.0, max(0.0, merged.get("intensity", 0.5)))),
        speed=float(min(1.6, max(0.6, merged.get("speed", 1.0)))),
        direction=(str(merged["direction"]).strip() or None) if merged.get("direction") else None,
    )


def intensity_word(intensity: float) -> str:
    if intensity < 0.34:
        return "slightly"
    if intensity < 0.7:
        return "clearly"
    return "very"


def instruct_text(d: Delivery) -> str | None:
    """Natural-language instruction (Qwen3-style). None for plain neutral delivery."""
    parts: list[str] = []
    if d.emotion != "neutral":
        word = intensity_word(d.intensity)
        parts.append(f"Speak in a {word} {d.emotion} tone" if d.emotion != "whisper" else "Speak in a soft whisper")
    if d.direction:
        parts.append(d.direction.rstrip("."))
    return ". ".join(parts) + "." if parts else None


def split_speed(d: Delivery, caps: Capabilities) -> tuple[Delivery, float]:
    """If the engine lacks native speed control, synthesize at 1.0 and return the post-processing tempo."""
    if caps.speed_native or abs(d.speed - 1.0) < 1e-3:
        return d, 1.0
    return d.model_copy(update={"speed": 1.0}), d.speed


NO_EMOTION_WARNING = ("this engine can't do emotion or direction, so it was read neutrally — "
                      "pick VoxCPM2 from the Render menu to hear it")


def delivery_warnings(d: Delivery, caps: Capabilities, is_clone: bool = True) -> list[str]:
    warnings: list[str] = []
    expressive = d.emotion != "neutral" or bool(d.direction)
    if expressive and not (caps.instruct or caps.emotion_tags):
        warnings.append(NO_EMOTION_WARNING)
    return warnings
