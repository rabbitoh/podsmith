"""Wire protocol between the Podsmith backend and engine workers (MASTER_PROMPT §8.2)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class Capabilities(BaseModel):
    clone: bool = False
    design: bool = False
    instruct: bool = False
    emotion_tags: bool = False
    # unified tag name (e.g. "laugh") -> native spelling (e.g. "[laugh]")
    nonverbal_tags: dict[str, str] = Field(default_factory=dict)
    speed_native: bool = False
    dialogue_native: bool = False
    max_chars: int = 400
    sample_rate: int = 24000
    languages: list[str] = Field(default_factory=lambda: ["en"])
    seed_deterministic: bool = True
    tools: list[str] = Field(default_factory=list)  # tools worker: transcribe, separate, denoise, vad
    batch_size: int = 1  # >1: worker renders several lines per GPU call via /synthesize_batch


class ModelInfo(BaseModel):
    id: str
    hf_repo: str | None = None
    size_gb: float = 0.0
    role: str = "clone"  # clone | design | instruct | dialogue | tool
    vram_gb_est: float = 0.0


class EngineManifest(BaseModel):
    id: str
    name: str
    version: str
    kind: str = "tts"  # tts | tools | mock
    licence: str
    licence_url: str | None = None
    watermark: str | None = None
    description: str = ""
    experimental: bool = False
    default_model: str
    models: list[ModelInfo]
    capabilities: Capabilities


class VoiceRef(BaseModel):
    anchor_path: str
    anchor_transcript: str = ""
    anchor_sha: str
    description: str | None = None


class Delivery(BaseModel):
    emotion: str = "neutral"
    intensity: float = 0.5
    speed: float = 1.0
    direction: str | None = None


class SynthRequest(BaseModel):
    text: str
    voice: VoiceRef
    delivery: Delivery = Field(default_factory=Delivery)
    seed: int = 0
    model: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    out_path: str


class SynthResult(BaseModel):
    out_path: str
    sample_rate: int
    duration_ms: int
    engine_version: str
    seed: int = 0
    warnings: list[str] = Field(default_factory=list)


class SynthBatchRequest(BaseModel):
    items: list[SynthRequest]


class DesignRequest(BaseModel):
    description: str
    text: str
    n: int = 3
    seed: int = 0
    model: str | None = None
    out_dir: str
    # how far candidates may stray from each other and the description; each engine maps it to its own sampling
    # ("balanced" = the engine's defaults)
    variation: Literal["similar", "balanced", "wild"] = "balanced"


class DialogueTurn(BaseModel):
    speaker_key: str
    text: str


class DialogueRequest(BaseModel):
    turns: list[DialogueTurn]
    speakers: dict[str, VoiceRef]
    seed: int = 0
    model: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    out_path: str


class DialogueResult(BaseModel):
    out_path: str
    sample_rate: int
    duration_ms: int
    segments: list[dict[str, Any]] | None = None
    warnings: list[str] = Field(default_factory=list)


class LoadRequest(BaseModel):
    model: str | None = None


class LoadResult(BaseModel):
    model: str
    vram_mb: int = 0
    load_ms: int = 0


# ---- tools worker -------------------------------------------------------------------------------


class TranscribeRequest(BaseModel):
    path: str
    language: str | None = "en"
    word_timestamps: bool = True
    hint_text: str | None = None  # used only by the mock


class Word(BaseModel):
    word: str
    start: float
    end: float


class TranscribeResult(BaseModel):
    text: str
    words: list[Word] = Field(default_factory=list)
    duration_s: float = 0.0


class SeparateRequest(BaseModel):
    path: str
    out_dir: str


class SeparateResult(BaseModel):
    vocals_path: str
    instrumental_path: str | None = None
    instrumental_rms_db: float | None = None


class DenoiseRequest(BaseModel):
    path: str
    out_path: str
    atten_lim_db: float = 18.0


class DenoiseResult(BaseModel):
    out_path: str


class VadRequest(BaseModel):
    path: str
    min_silence_ms: int = 300


class VadResult(BaseModel):
    segments: list[tuple[float, float]]  # seconds
    duration_s: float
