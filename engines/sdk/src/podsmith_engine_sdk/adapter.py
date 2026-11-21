"""Base class every engine adapter implements."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .protocol import (
    DenoiseRequest,
    DenoiseResult,
    DesignRequest,
    DialogueRequest,
    DialogueResult,
    EngineManifest,
    LoadResult,
    SeparateRequest,
    SeparateResult,
    SynthRequest,
    SynthResult,
    TranscribeRequest,
    TranscribeResult,
    VadRequest,
    VadResult,
)

if TYPE_CHECKING:
    from fastapi import FastAPI


class EngineError(Exception):
    """Error with a protocol code: OOM, MODEL_NOT_LOADED, BAD_REFERENCE, UNSUPPORTED, INTERNAL."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class EngineAdapter:
    manifest: EngineManifest

    def __init__(self, manifest: EngineManifest):
        self.manifest = manifest

    # lifecycle ---------------------------------------------------------------------------------
    def load(self, model: str) -> LoadResult:
        raise EngineError("UNSUPPORTED", "load not implemented")

    def unload(self, model: str | None) -> None:
        return None

    def loaded_models(self) -> list[str]:
        return []

    def vram_used_mb(self) -> int:
        try:
            import torch  # type: ignore[import-not-found]

            if torch.cuda.is_available():
                return int(torch.cuda.memory_reserved() / (1024 * 1024))
        except Exception:
            pass
        return 0

    # tts ---------------------------------------------------------------------------------------
    def synthesize(self, req: SynthRequest) -> SynthResult:
        raise EngineError("UNSUPPORTED", "synthesize not supported by this engine")

    def synthesize_batch(self, items: list[SynthRequest]) -> list[SynthResult]:
        """Render several lines; engines with real batching override this (default: sequential)."""
        return [self.synthesize(r) for r in items]

    def design(self, req: DesignRequest) -> list[SynthResult]:
        raise EngineError("UNSUPPORTED", "voice design not supported by this engine")

    def dialogue(self, req: DialogueRequest) -> DialogueResult:
        raise EngineError("UNSUPPORTED", "dialogue synthesis not supported by this engine")

    # tools -------------------------------------------------------------------------------------
    def transcribe(self, req: TranscribeRequest) -> TranscribeResult:
        raise EngineError("UNSUPPORTED", "transcribe not supported")

    def separate(self, req: SeparateRequest) -> SeparateResult:
        raise EngineError("UNSUPPORTED", "separate not supported")

    def denoise(self, req: DenoiseRequest) -> DenoiseResult:
        raise EngineError("UNSUPPORTED", "denoise not supported")

    def vad(self, req: VadRequest) -> VadResult:
        raise EngineError("UNSUPPORTED", "vad not supported")

    # optional ----------------------------------------------------------------------------------
    def download(self, models: list[str] | None = None) -> None:
        """Download model weights (called by `<worker> --download`)."""
        return

    def extra_routes(self, app: FastAPI) -> None:
        return None
