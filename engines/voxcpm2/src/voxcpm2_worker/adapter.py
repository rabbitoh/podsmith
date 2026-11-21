"""VoxCPM2 engine adapter (Apache-2.0).

Verified against voxcpm 2.0.3 (core.py + README):
* ``VoxCPM.from_pretrained(hf_model_id, load_denoiser, optimize, device)``; output rate ``model.tts_model.sample_rate`` (48 kHz)
* Voice design: ``generate(text="(description)target text")`` with no reference
* Controllable cloning: ``generate(text="(style instruction)text", reference_wav_path=ref)`` — emotion/pace/style control
* Ultimate cloning: ``generate(text, prompt_wav_path=ref, prompt_text=transcript, reference_wav_path=ref)`` — best
  likeness, used for neutral lines (style instructions are applied via controllable mode instead)

``optimize=False`` because torch.compile needs Triton, which is unavailable on Windows.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

from podsmith_engine_sdk import (
    Capabilities,
    Delivery,
    DesignRequest,
    EngineAdapter,
    EngineError,
    EngineManifest,
    LoadResult,
    ModelInfo,
    SynthRequest,
    SynthResult,
    serve,
)
from podsmith_engine_sdk.audio import to_numpy, write_wav

log = logging.getLogger("podsmith.voxcpm2")
ENGINE_VERSION = "voxcpm-2.0.3"
HF_REPO = "openbmb/VoxCPM2"

MANIFEST = EngineManifest(
    id="voxcpm2",
    name="VoxCPM2",
    version=ENGINE_VERSION,
    kind="tts",
    licence="Apache-2.0",
    licence_url="https://github.com/OpenBMB/VoxCPM/blob/main/LICENSE",
    description="OpenBMB VoxCPM2 (2B, 48 kHz): voice design, high-fidelity cloning, and emotion/pace/style control "
    "on cloned voices. Best choice for expressive lines.",
    default_model="voxcpm2",
    models=[ModelInfo(id="voxcpm2", hf_repo=HF_REPO, size_gb=5.0, role="clone", vram_gb_est=8.0)],
    capabilities=Capabilities(
        clone=True, design=True, instruct=True, emotion_tags=True, nonverbal_tags={}, speed_native=False,
        dialogue_native=False, max_chars=300, sample_rate=48000, languages=["en"], seed_deterministic=True,
    ),
)

INTENSITY = {0: "slightly", 1: "", 2: "very"}


def style_instruction(d: Delivery) -> str | None:
    """Unified delivery -> VoxCPM2 parenthesised style instruction (e.g. 'very excited tone, leaning in')."""
    parts: list[str] = []
    if d.emotion and d.emotion != "neutral":
        level = 0 if d.intensity < 0.34 else (1 if d.intensity < 0.7 else 2)
        word = INTENSITY[level]
        if d.emotion == "whisper":
            parts.append("whispering softly")
        else:
            parts.append(f"{word + ' ' if word else ''}{d.emotion} tone")
    if d.direction:
        parts.append(d.direction.strip().rstrip("."))
    return ", ".join(parts) if parts else None


def _seed(seed: int) -> None:
    import random

    import numpy as np
    import torch

    random.seed(seed)
    np.random.seed(seed % (2**32))
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


# classifier-free guidance for voice design: stronger guidance keeps candidates close to the description and to
# each other; 2.0 was the previous fixed value
DESIGN_CFG = {"similar": 3.0, "balanced": 2.0, "wild": 1.6}


def design_cfg(variation: str) -> float:
    return DESIGN_CFG.get(variation, DESIGN_CFG["balanced"])


class VoxCPM2Adapter(EngineAdapter):
    def __init__(self) -> None:
        super().__init__(MANIFEST)
        self._model: Any = None

    def load(self, model: str) -> LoadResult:
        if model != "voxcpm2":
            raise EngineError("BAD_REQUEST", f"unknown model {model}")
        if self._model is not None:
            return LoadResult(model=model)
        import torch
        from voxcpm import VoxCPM

        if not torch.cuda.is_available():
            raise EngineError("NO_CUDA", "CUDA GPU not available to PyTorch")
        before = torch.cuda.memory_reserved()
        t0 = time.time()
        self._model = VoxCPM.from_pretrained(HF_REPO, load_denoiser=False, optimize=False, device="cuda")
        torch.cuda.synchronize()
        return LoadResult(model=model, vram_mb=int((torch.cuda.memory_reserved() - before) / 2**20),
                          load_ms=int((time.time() - t0) * 1000))

    def unload(self, model: str | None) -> None:
        self._model = None
        import gc

        gc.collect()
        try:
            import torch

            torch.cuda.empty_cache()
        except Exception:
            pass

    def loaded_models(self) -> list[str]:
        return ["voxcpm2"] if self._model is not None else []

    def download(self, models: list[str] | None = None) -> None:
        from huggingface_hub import snapshot_download

        snapshot_download(HF_REPO)

    def _require(self) -> Any:
        if self._model is None:
            raise EngineError("MODEL_NOT_LOADED", "voxcpm2 is not loaded")
        return self._model

    def synthesize(self, req: SynthRequest) -> SynthResult:
        m = self._require()
        ref = req.voice.anchor_path
        if not Path(ref).exists():
            raise EngineError("BAD_REFERENCE", f"reference audio missing: {ref}")
        instr = style_instruction(req.delivery)
        cfg = float(req.params.get("cfg_value", 2.0))
        steps = int(req.params.get("inference_timesteps", 10))
        _seed(req.seed)
        transcript = (req.voice.anchor_transcript or "").strip()
        if instr:
            wav = m.generate(text=f"({instr}){req.text}", reference_wav_path=ref, cfg_value=cfg, inference_timesteps=steps)
        elif transcript and not req.params.get("reference_only"):
            wav = m.generate(text=req.text, prompt_wav_path=ref, prompt_text=transcript, reference_wav_path=ref,
                             cfg_value=cfg, inference_timesteps=steps)
        else:
            wav = m.generate(text=req.text, reference_wav_path=ref, cfg_value=cfg, inference_timesteps=steps)
        sr = int(m.tts_model.sample_rate)
        dur = write_wav(req.out_path, to_numpy(wav), sr)
        return SynthResult(out_path=req.out_path, sample_rate=sr, duration_ms=dur, engine_version=ENGINE_VERSION,
                           seed=req.seed)

    def design(self, req: DesignRequest) -> list[SynthResult]:
        m = self._require()
        out_dir = Path(req.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        desc = req.description.strip().strip("()")
        results = []
        for i in range(req.n):
            seed = req.seed + i
            _seed(seed)
            wav = m.generate(text=f"({desc}){req.text}", cfg_value=design_cfg(req.variation), inference_timesteps=10)
            sr = int(m.tts_model.sample_rate)
            path = out_dir / f"candidate_{i + 1}.wav"
            dur = write_wav(path, to_numpy(wav), sr)
            results.append(SynthResult(out_path=str(path), sample_rate=sr, duration_ms=dur,
                                       engine_version=ENGINE_VERSION, seed=seed))
        return results


def main() -> None:
    serve(VoxCPM2Adapter)
