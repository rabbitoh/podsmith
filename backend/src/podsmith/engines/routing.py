"""Engine choice per line (MASTER_PROMPT §6.5 decision 2).

Default: one engine per speaker (speaker.engine or voice.default_engine). With the project's opt-in
"smart routing", lines with non-verbal tags go to an engine that supports them (Chatterbox Turbo) and
strongly emotional lines go to an engine with emotion control (VoxCPM2). An explicit per-line override
always wins.
"""

from __future__ import annotations

from typing import Any

from .tags import find_tags


def base_engine(line: dict[str, Any], speaker: dict[str, Any] | None, voice: dict[str, Any] | None,
                project_settings: dict[str, Any] | None = None) -> str | None:
    """Line override > the project's "render every line with" engine > the speaker's engine > the voice's default."""
    if line.get("engine_override"):
        return line["engine_override"]
    if project_settings and project_settings.get("render_engine"):
        return str(project_settings["render_engine"])
    if speaker and speaker.get("engine"):
        return speaker["engine"]
    return voice["default_engine"] if voice else None


def pick_engine(line: dict[str, Any], speaker: dict[str, Any] | None, voice: dict[str, Any] | None,
                project_settings: dict[str, Any], registry: Any) -> str | None:
    base = base_engine(line, speaker, voice, project_settings)
    # an explicit choice (per line, or one engine for the whole project) beats smart routing
    if line.get("engine_override") or project_settings.get("render_engine") or not project_settings.get("smart_routing"):
        return base
    from ..script.cues import first_patch

    tags = set(find_tags(line.get("text", "")))
    delivery = {**(line.get("delivery") or {}), **first_patch(line.get("text", ""))}
    expressive = (delivery.get("emotion") or "neutral") != "neutral" and float(delivery.get("intensity", 0.5)) >= 0.5

    def supports(engine_id: str, need_tags: set[str], need_emotion: bool) -> bool:
        if not registry.available(engine_id):
            return False
        try:
            caps = registry.manifest(engine_id).capabilities
        except Exception:
            return False
        if need_tags and not need_tags.issubset(set(caps.nonverbal_tags)):
            return False
        return not (need_emotion and not (caps.instruct or caps.emotion_tags))

    if tags and base and not supports(base, tags, False):
        for candidate in ("chatterbox", "voxcpm2"):
            if supports(candidate, tags, False):
                return candidate
    if expressive and base and not supports(base, set(), True):
        for candidate in ("voxcpm2", "chatterbox"):
            if supports(candidate, set(), True):
                return candidate
    return base
