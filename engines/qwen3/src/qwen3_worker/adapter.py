"""Qwen3-TTS engine adapter (Apache-2.0).

Verified against qwen-tts 0.1.1 source (inference/qwen3_tts_model.py):
* ``Qwen3TTSModel.from_pretrained(repo, device_map=..., dtype=..., attn_implementation=...)``
* ``create_voice_clone_prompt(ref_audio, ref_text, x_vector_only_mode)`` -> list[VoiceClonePromptItem]
* ``generate_voice_clone(text, language, voice_clone_prompt=...)`` -> (wavs, sr)  — Base model, **no instruct**
* ``generate_voice_design(text, instruct, language)`` -> (wavs, sr)            — VoiceDesign model

The Base (clone) model exposes no instruction input, so this engine reports ``instruct=False`` for
cloned voices; emotional lines should be routed to VoxCPM2 / Chatterbox (MASTER_PROMPT §15).
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from typing import Any

from podsmith_engine_sdk import (
    Capabilities,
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

log = logging.getLogger("podsmith.qwen3")

ENGINE_VERSION = "qwen-tts-0.1.1"
MODELS = {
    "qwen3-base-1.7b": "Qwen/Qwen3-TTS-12Hz-1.7B-Base",
    "qwen3-design-1.7b": "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign",
}

MANIFEST = EngineManifest(
    id="qwen3",
    name="Qwen3-TTS",
    version=ENGINE_VERSION,
    kind="tts",
    licence="Apache-2.0",
    licence_url="https://github.com/QwenLM/Qwen3-TTS/blob/main/LICENSE",
    watermark=None,
    description="Alibaba Qwen3-TTS 1.7B: high-quality zero-shot cloning from a 3–10 s reference, and voice design "
    "from a text description. Cloned voices render neutral (the clone model has no emotion control).",
    default_model="qwen3-base-1.7b",
    models=[
        ModelInfo(id="qwen3-base-1.7b", hf_repo=MODELS["qwen3-base-1.7b"], size_gb=4.5, role="clone", vram_gb_est=6.5),
        ModelInfo(id="qwen3-design-1.7b", hf_repo=MODELS["qwen3-design-1.7b"], size_gb=4.5, role="design",
                  vram_gb_est=6.5),
    ],
    capabilities=Capabilities(
        clone=True, design=True, instruct=False, emotion_tags=False, nonverbal_tags={}, speed_native=False,
        dialogue_native=False, max_chars=350, sample_rate=24000,
        languages=["en", "zh", "ja", "ko", "de", "fr", "ru", "pt", "es", "it"], seed_deterministic=True,
        batch_size=4,
    ),
)


# VoiceDesign defaults (generation_config.json): temperature 0.9, top_p 1.0 for both talker and sub-talker
DESIGN_TEMPERATURE = {"similar": 0.75, "balanced": 0.9, "wild": 1.1}


def design_sampling(variation: str) -> dict[str, float]:
    """generate_voice_design kwargs for a DesignRequest.variation (higher temperature = more varied candidates)."""
    t = DESIGN_TEMPERATURE.get(variation, DESIGN_TEMPERATURE["balanced"])
    return {"temperature": t, "subtalker_temperature": t}


def _seed(seed: int) -> None:
    import torch

    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


class Qwen3Adapter(EngineAdapter):
    def __init__(self) -> None:
        super().__init__(MANIFEST)
        self._models: dict[str, Any] = {}
        self._prompts: dict[str, Any] = {}  # anchor_sha|mode -> prompt items

    # ---- lifecycle --------------------------------------------------------------------------
    def load(self, model: str) -> LoadResult:
        if model not in MODELS:
            raise EngineError("BAD_REQUEST", f"unknown model {model}")
        if model in self._models:
            return LoadResult(model=model, vram_mb=0, load_ms=0)
        import torch
        from qwen_tts import Qwen3TTSModel

        if not torch.cuda.is_available():
            raise EngineError("NO_CUDA", "CUDA GPU not available to PyTorch")
        before = torch.cuda.memory_reserved()
        t0 = time.time()
        self._models[model] = Qwen3TTSModel.from_pretrained(
            MODELS[model], device_map="cuda:0", dtype=torch.bfloat16, attn_implementation="sdpa"
        )
        torch.cuda.synchronize()
        vram = int((torch.cuda.memory_reserved() - before) / (1024 * 1024))
        return LoadResult(model=model, vram_mb=vram, load_ms=int((time.time() - t0) * 1000))

    def unload(self, model: str | None) -> None:
        targets = list(self._models) if model is None else [model]
        for m in targets:
            self._models.pop(m, None)
            if m == "qwen3-base-1.7b":
                self._prompts.clear()
        import gc

        gc.collect()
        try:
            import torch

            torch.cuda.empty_cache()
        except Exception:
            pass

    def loaded_models(self) -> list[str]:
        return sorted(self._models)

    def download(self, models: list[str] | None = None) -> None:
        from huggingface_hub import snapshot_download

        for mid in models or list(MODELS):
            log.info("downloading %s", MODELS[mid])
            snapshot_download(MODELS[mid])

    # ---- synthesis --------------------------------------------------------------------------
    def _get(self, model: str) -> Any:
        m = self._models.get(model)
        if m is None:
            raise EngineError("MODEL_NOT_LOADED", f"{model} is not loaded")
        return m

    def _prompt(self, tts: Any, req: SynthRequest) -> Any:
        transcript = (req.voice.anchor_transcript or "").strip()
        xvec = not transcript or bool(req.params.get("xvector_only"))
        key = f"{req.voice.anchor_sha}|{'x' if xvec else 'icl'}"
        if key not in self._prompts:
            if not Path(req.voice.anchor_path).exists():
                raise EngineError("BAD_REFERENCE", f"reference audio missing: {req.voice.anchor_path}")
            self._prompts[key] = tts.create_voice_clone_prompt(
                ref_audio=req.voice.anchor_path, ref_text=None if xvec else transcript, x_vector_only_mode=xvec
            )
            if len(self._prompts) > 64:
                self._prompts.pop(next(iter(self._prompts)))
        return self._prompts[key]

    @staticmethod
    def _max_tokens(texts: list[str]) -> int:
        """Cap generation length: runaway generation (wrong transcript, no EOS) otherwise runs to 2048 tokens
        (~160 s). The 12 Hz codec emits ~12.5 tokens/s; allow ~2× the expected speech duration plus 4 s."""
        longest = max(len(t) for t in texts)
        return int(min(2048, 12.5 * (longest / 15.0 * 2 + 4)))

    def _gen_kwargs(self, req: SynthRequest) -> dict[str, Any]:
        return {k: req.params[k] for k in ("temperature", "top_p", "top_k", "repetition_penalty") if k in req.params}

    def synthesize(self, req: SynthRequest) -> SynthResult:
        return self.synthesize_batch([req])[0]

    def synthesize_batch(self, items: list[SynthRequest]) -> list[SynthResult]:
        """Batched cloning: one generate() call for several lines (≈3.5× throughput at batch 4 on an RTX 4080 SUPER)."""
        if not items:
            return []
        for req in items:
            if (req.model or MANIFEST.default_model) != "qwen3-base-1.7b":
                raise EngineError("BAD_REQUEST", "synthesize requires the clone model (qwen3-base-1.7b)")
        tts = self._get("qwen3-base-1.7b")
        prompts = []
        for req in items:
            items_for_voice = self._prompt(tts, req)
            prompts.append(items_for_voice[0])
        # ICL and x-vector prompts are not mixed in one batch
        results: list[SynthResult | None] = [None] * len(items)
        groups: dict[bool, list[int]] = {}
        for i, p in enumerate(prompts):
            groups.setdefault(bool(p.x_vector_only_mode), []).append(i)
        for idxs in groups.values():
            batch = [items[i] for i in idxs]
            _seed(batch[0].seed)
            wavs, sr = tts.generate_voice_clone(
                text=[r.text for r in batch], language=["English"] * len(batch),
                voice_clone_prompt=[prompts[i] for i in idxs], max_new_tokens=self._max_tokens([r.text for r in batch]),
                **self._gen_kwargs(batch[0]),
            )
            for i, req, wav in zip(idxs, batch, wavs, strict=True):
                warnings: list[str] = []
                if req.delivery.emotion != "neutral" or req.delivery.direction:
                    warnings.append("Qwen3 clone model has no emotion control; rendered neutral")
                dur = write_wav(req.out_path, to_numpy(wav), sr)
                results[i] = SynthResult(out_path=req.out_path, sample_rate=sr, duration_ms=dur,
                                         engine_version=ENGINE_VERSION, seed=req.seed, warnings=warnings)
        return [r for r in results if r is not None]

    def design(self, req: DesignRequest) -> list[SynthResult]:
        model = req.model or "qwen3-design-1.7b"
        tts = self._get(model)
        out_dir = Path(req.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        results = []
        for i in range(req.n):
            seed = req.seed + i
            _seed(seed)
            wavs, sr = tts.generate_voice_design(text=req.text, instruct=req.description, language="English",
                                                 max_new_tokens=self._max_tokens([req.text]),
                                                 **design_sampling(req.variation))
            path = out_dir / f"candidate_{i + 1}.wav"
            dur = write_wav(path, to_numpy(wavs[0]), sr)
            results.append(SynthResult(out_path=str(path), sample_rate=sr, duration_ms=dur,
                                       engine_version=ENGINE_VERSION, seed=seed))
        return results


def main() -> None:
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    serve(Qwen3Adapter)
