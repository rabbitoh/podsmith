"""Chatterbox / Chatterbox Turbo engine adapter (MIT, Resemble AI).

Verified against chatterbox-tts 0.1.7 (tts.py, tts_turbo.py):
* ``ChatterboxTTS.from_pretrained(device)`` — ``generate(text, audio_prompt_path, exaggeration, cfg_weight, temperature)``
* ``ChatterboxTurboTTS.from_pretrained(device)`` — ``generate(text, audio_prompt_path, temperature, top_p, ...)``;
  exaggeration/cfg are ignored by Turbo; paralinguistic tags in the text ([laugh], [sigh], …)
* both return a torch tensor at ``model.sr`` (24 kHz) and apply Resemble's PerTh watermark (kept, by user decision)

Model choice per line ("auto"): Turbo when the text contains non-verbal tags, otherwise the original model, which
supports emotion exaggeration. A speaker can force one variant with params.variant = "turbo" | "original".
"""

from __future__ import annotations

import logging
import re
import time
from pathlib import Path
from typing import Any

import numpy as np
from podsmith_engine_sdk import (
    Capabilities,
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

log = logging.getLogger("podsmith.chatterbox")
ENGINE_VERSION = "chatterbox-tts-0.1.7"

# Unified tag -> Turbo token. Verified 2026-11-21 against added_tokens.json of ResembleAI/chatterbox-turbo:
# [advertisement] [angry] [chuckle] [clear throat] [cough] [crying] [dramatic] [fear] [gasp] [groan] [happy]
# [laugh] [narration] [sarcastic] [shush] [sigh] [sniff] [surprised] [whispering]
TURBO_TAGS: dict[str, str] = {
    "laugh": "[laugh]",
    "chuckle": "[chuckle]",
    "sigh": "[sigh]",
    "gasp": "[gasp]",
    "cough": "[cough]",
    "clears throat": "[clear throat]",
    "groan": "[groan]",
    "sniff": "[sniff]",
    "crying": "[crying]",
    "shush": "[shush]",
    "whisper": "[whispering]",
}
# Delivery emotion -> Turbo style token (prefixed to the line when rendering on Turbo).
TURBO_EMOTION: dict[str, str] = {
    "angry": "[angry]",
    "happy": "[happy]",
    "excited": "[happy]",
    "playful": "[happy]",
    "sarcastic": "[sarcastic]",
    "surprised": "[surprised]",
    "fearful": "[fear]",
    "whisper": "[whispering]",
    "serious": "[dramatic]",
}
TAG_RE = re.compile(r"\[[a-z ]+\]")
# ChatterboxTurboTTS.prepare_conditionals asserts the audio prompt is longer than 5 s (tts_turbo.py, 0.1.7);
# Podsmith accepts clones from 3 s, so short references are repeated (with a breath-length gap) to clear it
TURBO_MIN_REF_S = 5.0
TURBO_TARGET_REF_S = 6.0
REF_GAP_S = 0.25


def extend_reference(wav: np.ndarray, sr: int, min_s: float = TURBO_MIN_REF_S,
                     target_s: float = TURBO_TARGET_REF_S) -> np.ndarray:
    """Repeat a short reference clip, with a short silence between copies, until it exceeds the minimum."""
    if len(wav) / sr > min_s or len(wav) == 0:
        return wav
    gap = np.zeros(int(sr * REF_GAP_S), dtype=wav.dtype)
    parts = [wav]
    while sum(len(p) for p in parts) / sr < target_s:
        parts += [gap, wav]
    return np.concatenate(parts)


def turbo_reference(path: str, work_dir: Path, sha: str) -> tuple[str, bool]:
    """Path to a reference Turbo accepts: the original, or a repeated copy written beside the output."""
    import soundfile as sf

    info = sf.info(path)
    if info.frames / info.samplerate > TURBO_MIN_REF_S:
        return path, False
    data, sr = sf.read(path, dtype="float32", always_2d=False)
    if data.ndim > 1:
        data = data.mean(axis=1)
    out = work_dir / f".turbo_ref_{sha[:16]}.wav"
    write_wav(out, extend_reference(data, sr), sr)
    return str(out), True

MANIFEST = EngineManifest(
    id="chatterbox",
    name="Chatterbox (Resemble AI)",
    version=ENGINE_VERSION,
    kind="tts",
    licence="MIT",
    licence_url="https://github.com/resemble-ai/chatterbox/blob/master/LICENSE",
    watermark="PerTh",
    description="Resemble AI Chatterbox: natural zero-shot cloning with emotion exaggeration, plus Chatterbox Turbo "
    "for laughs, sighs and gasps. Output carries Resemble's inaudible PerTh watermark.",
    default_model="chatterbox",
    models=[
        ModelInfo(id="chatterbox", hf_repo="ResembleAI/chatterbox", size_gb=3.2, role="clone", vram_gb_est=7.0),
        ModelInfo(id="chatterbox-turbo", hf_repo="ResembleAI/chatterbox-turbo", size_gb=1.5, role="clone-alt",
                  vram_gb_est=3.0),
    ],
    capabilities=Capabilities(
        clone=True, design=False, instruct=False, emotion_tags=True, nonverbal_tags=TURBO_TAGS, speed_native=False,
        dialogue_native=False, max_chars=300, sample_rate=24000, languages=["en"], seed_deterministic=True,
    ),
)


def exaggeration_for(emotion: str, intensity: float) -> float:
    if emotion == "neutral":
        return 0.5
    return max(0.25, min(1.2, 0.35 + 0.8 * intensity))


def _seed(seed: int) -> None:
    import random

    import numpy as np
    import torch

    random.seed(seed)
    np.random.seed(seed % (2**32))
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


class ChatterboxAdapter(EngineAdapter):
    def __init__(self) -> None:
        super().__init__(MANIFEST)
        self._models: dict[str, Any] = {}
        self._conds: dict[str, Any] = {}

    def load(self, model: str) -> LoadResult:
        if model not in ("chatterbox", "chatterbox-turbo"):
            raise EngineError("BAD_REQUEST", f"unknown model {model}")
        if model in self._models:
            return LoadResult(model=model)
        import torch

        if not torch.cuda.is_available():
            raise EngineError("NO_CUDA", "CUDA GPU not available to PyTorch")
        before = torch.cuda.memory_reserved()
        t0 = time.time()
        if model == "chatterbox":
            from chatterbox.tts import ChatterboxTTS

            self._models[model] = ChatterboxTTS.from_pretrained(device="cuda")
        else:
            from chatterbox.tts_turbo import ChatterboxTurboTTS

            self._models[model] = ChatterboxTurboTTS.from_pretrained(device="cuda")
        torch.cuda.synchronize()
        return LoadResult(model=model, vram_mb=int((torch.cuda.memory_reserved() - before) / 2**20),
                          load_ms=int((time.time() - t0) * 1000))

    def unload(self, model: str | None) -> None:
        for m in list(self._models) if model is None else [model]:
            self._models.pop(m, None)
            for k in [k for k in self._conds if k.startswith(f"{m}|")]:
                self._conds.pop(k, None)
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
        from chatterbox.tts import ChatterboxTTS
        from chatterbox.tts_turbo import ChatterboxTurboTTS

        if not models or "chatterbox" in models:
            ChatterboxTTS.from_pretrained(device="cpu")
        if not models or "chatterbox-turbo" in models:
            ChatterboxTurboTTS.from_pretrained(device="cpu")

    def _variant(self, req: SynthRequest) -> str:
        forced = req.params.get("variant")
        if forced in ("turbo", "chatterbox-turbo"):
            return "chatterbox-turbo"
        if forced in ("original", "chatterbox"):
            return "chatterbox"
        if req.model == "chatterbox-turbo" or TAG_RE.search(req.text):
            return "chatterbox-turbo"
        return "chatterbox"

    def synthesize(self, req: SynthRequest) -> SynthResult:
        variant = self._variant(req)
        if variant not in self._models:
            self.load(variant)  # lazy: small model, fits next to the main one
        m = self._models[variant]
        ref = req.voice.anchor_path
        if not Path(ref).exists():
            raise EngineError("BAD_REFERENCE", f"reference audio missing: {ref}")
        warnings: list[str] = []
        text = req.text
        if variant == "chatterbox" and TAG_RE.search(text):
            # original model has no tag vocabulary; strip any that slipped through
            warnings.append("tags need Chatterbox Turbo; removed")
            text = " ".join(TAG_RE.sub(" ", text).split())
        key = f"{variant}|{req.voice.anchor_sha}"
        exag = exaggeration_for(req.delivery.emotion, req.delivery.intensity)
        if key in self._conds:
            m.conds = self._conds[key]
            prompt = None
        else:
            prompt = ref
            if variant == "chatterbox-turbo":
                prompt, extended = turbo_reference(ref, Path(req.out_path).parent, req.voice.anchor_sha)
                if extended:
                    warnings.append("reference shorter than Turbo's 5 s minimum; repeated to fit")
        _seed(req.seed)
        if variant == "chatterbox":
            cfg = 0.3 if exag > 0.7 else 0.5
            wav = m.generate(text, audio_prompt_path=prompt, exaggeration=exag, cfg_weight=float(req.params.get("cfg_weight", cfg)),
                             temperature=float(req.params.get("temperature", 0.8)))
        else:
            style = TURBO_EMOTION.get(req.delivery.emotion)
            if style and req.delivery.intensity >= 0.3 and style not in text:
                text = f"{style} {text}"
            elif req.delivery.emotion not in ("neutral", *TURBO_EMOTION):
                warnings.append(f"Turbo has no '{req.delivery.emotion}' style; rendered with tags only")
            wav = m.generate(text, audio_prompt_path=prompt, temperature=float(req.params.get("temperature", 0.8)))
        if prompt is not None:
            self._conds[key] = m.conds
            if len(self._conds) > 64:
                self._conds.pop(next(iter(self._conds)))
        sr = int(m.sr)
        dur = write_wav(req.out_path, to_numpy(wav), sr)
        return SynthResult(out_path=req.out_path, sample_rate=sr, duration_ms=dur, engine_version=f"{ENGINE_VERSION}/{variant}",
                           seed=req.seed, warnings=warnings)


def main() -> None:
    serve(ChatterboxAdapter)
