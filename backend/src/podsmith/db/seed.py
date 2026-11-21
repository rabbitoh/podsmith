"""Default settings and presets (idempotent)."""

from __future__ import annotations

import json
from typing import Any

from . import database

MASTERING_PRESETS: dict[str, dict[str, Any]] = {
    "podcast": {"label": "Podcast (Apple) −16 LUFS", "lufs": -16.0, "true_peak": -1.0, "channels": 2},
    "podcast_mono": {"label": "Podcast mono −19 LUFS", "lufs": -19.0, "true_peak": -1.0, "channels": 1},
    "spotify": {"label": "Spotify / YouTube −14 LUFS", "lufs": -14.0, "true_peak": -1.0, "channels": 2},
    "broadcast": {"label": "Broadcast EBU R128 −23 LUFS", "lufs": -23.0, "true_peak": -1.0, "channels": 2},
}

EXPORT_PRESETS: dict[str, dict[str, Any]] = {
    "podcast_mp3": {"label": "Podcast MP3", "formats": ["mp3"], "mp3_kbps": 192, "chapters": True,
                    "subtitles": [], "transcript": [], "stems": False},
    "master_wav": {"label": "Master WAV (24-bit)", "formats": ["wav"], "chapters": True,
                   "subtitles": [], "transcript": [], "stems": False},
    "full_package": {"label": "Full package", "formats": ["mp3", "wav"], "mp3_kbps": 192, "chapters": True,
                     "subtitles": ["srt", "vtt"], "transcript": ["txt", "md"], "stems": True},
    "stems": {"label": "Stems only", "formats": [], "chapters": False, "subtitles": [], "transcript": [],
              "stems": True},
    "subtitles": {"label": "Subtitles & transcript", "formats": [], "chapters": False,
                  "subtitles": ["srt", "vtt"], "transcript": ["txt", "md", "docx"], "stems": False},
    # a short vertical clip for social media: pick a range in the Export tab (MASTER_PROMPT §8.5 F, §9.2)
    "social_clip": {"label": "Social clip", "formats": [], "chapters": False, "subtitles": [], "transcript": [],
                    "stems": False, "audiogram": {"aspect": "9x16"}},
}
BUILTIN_PRESET_KEYS = ("export_presets", "mastering_presets")

PROJECT_TYPE_DEFAULTS: dict[str, dict[str, Any]] = {
    "podcast": {"pace": 1.0, "mastering": "podcast", "room_tone": False, "smart_routing": False,
                "bus": {"highpass": True, "deesser": True, "compressor": True}, "stereo_hosts": False},
    "dialogue": {"pace": 0.85, "mastering": "podcast", "room_tone": True, "smart_routing": False,
                 "bus": {"highpass": True, "deesser": True, "compressor": True}, "stereo_hosts": False},
    "narration": {"pace": 1.3, "mastering": "podcast", "room_tone": False, "smart_routing": False,
                  "bus": {"highpass": True, "deesser": True, "compressor": True}, "stereo_hosts": False},
    "social": {"pace": 0.7, "mastering": "spotify", "room_tone": False, "smart_routing": False,
               "bus": {"highpass": True, "deesser": True, "compressor": True}, "stereo_hosts": False},
}

AUDITION_TEXT = (
    "Hey, thanks for tuning in. Today we're talking about something I genuinely love, "
    "and honestly, I think you're going to find it fascinating. Ready? Let's get into it!"
)

DEFAULT_SETTINGS: dict[str, Any] = {
    "mastering_presets": MASTERING_PRESETS,
    "export_presets": EXPORT_PRESETS,
    "project_type_defaults": PROJECT_TYPE_DEFAULTS,
    "audition_text": AUDITION_TEXT,
    "qa": {"max_retries": 2, "wer_max": 0.20, "cps_min": 6.0, "cps_max": 25.0, "silence_max_ms": 2000,
           "duration_ratio_min": 0.4, "duration_ratio_max": 2.5, "enabled": True},
    "llm": {"provider": "claude", "claude_model": "claude-opus-5-5", "effort": "medium",
            "ollama_model": "", "ollama_host": "http://127.0.0.1:11434",
            "lmstudio_model": "", "lmstudio_url": "http://127.0.0.1:1234/v1",
            "unsloth_model": "", "unsloth_url": "http://127.0.0.1:8888/v1"},
    "gpu": {"auto_eject_min": 10},  # stop idle speech engines after this many minutes (0 = never)
    "video": {"comfy_url": "http://127.0.0.1:8188"},
    "default_engine": "qwen3",
    "starter_voices_offered": False,
    "first_run_complete": False,
}


def seed() -> None:
    with database.transaction() as conn:
        for key, value in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings(key, value_json) VALUES (?, ?)", (key, json.dumps(value))
            )
        # presets added in later versions reach existing data dirs; presets the user already has are left alone
        for key in BUILTIN_PRESET_KEYS:
            row = conn.execute("SELECT value_json FROM settings WHERE key = ?", (key,)).fetchone()
            stored = json.loads(row["value_json"]) if row else {}
            merged = {**DEFAULT_SETTINGS[key], **stored}
            if merged != stored:
                conn.execute("UPDATE settings SET value_json = ? WHERE key = ?", (json.dumps(merged), key))


# Dict settings whose saved value should pick up keys added in later versions (e.g. new LLM providers).
MERGE_DEFAULTS = ("llm", "gpu", "video")


def _with_defaults(key: str, value: Any) -> Any:
    base = DEFAULT_SETTINGS.get(key)
    if key in MERGE_DEFAULTS and isinstance(base, dict) and isinstance(value, dict):
        return {**base, **value}
    return value


def get_setting(key: str, default: Any = None) -> Any:
    with database.connect() as conn:
        row = conn.execute("SELECT value_json FROM settings WHERE key = ?", (key,)).fetchone()
    if row is None:
        return DEFAULT_SETTINGS.get(key, default)
    return _with_defaults(key, json.loads(row["value_json"]))


def all_settings() -> dict[str, Any]:
    with database.connect() as conn:
        rows = conn.execute("SELECT key, value_json FROM settings").fetchall()
    out = dict(DEFAULT_SETTINGS)
    out.update({r["key"]: _with_defaults(r["key"], json.loads(r["value_json"])) for r in rows})
    return out


def put_settings(values: dict[str, Any]) -> None:
    with database.transaction() as conn:
        for key, value in values.items():
            conn.execute(
                "INSERT INTO settings(key, value_json) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
                (key, json.dumps(value)),
            )
