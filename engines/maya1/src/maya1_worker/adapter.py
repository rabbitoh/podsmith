"""Maya1 engine adapter (Apache-2.0): expressive and character voice design.

Verified against the model card's Transformers example at the pinned revision (README "Transformers inference
example"):
* ``AutoModelForCausalLM.from_pretrained(repo, torch_dtype=bfloat16)`` (Llama architecture) + ``AutoTokenizer``.
* Prompt: ``SOH BOS <description="DESC"> TEXT EOT EOH SOA SOS``; generation stops at CODE_END (128258).
* Output tokens 128266..156937 are SNAC codes, 7 per frame, unpacked to 3 levels and decoded by
  ``SNAC.from_pretrained("hubertsiuzdak/snac_24khz")``; the first 2048 samples are decoder warm-up and trimmed.
* Inline emotion tags: <angry> <appalled> <chuckle> <cry> <curious> <disappointed> <excited> <exhale> <gasp>
  <giggle> <gulp> <laugh> <laugh_harder> <mischievous> <sarcastic> <scream> <sigh> <sing> <snort> <whisper>.

Maya1 designs voices from a description; it cannot clone a reference. Podsmith saves a chosen candidate as the
voice's anchor and renders lines with a cloning engine.
"""

from __future__ import annotations

import logging
import os
import re
import time
from typing import Any

from podsmith_engine_sdk import (
    Capabilities,
    DesignRequest,
    EngineAdapter,
    EngineError,
    EngineManifest,
    LoadResult,
    ModelInfo,
    SynthResult,
    serve,
)
from podsmith_engine_sdk.audio import write_wav

log = logging.getLogger("podsmith.maya1")

MODEL_ID = "maya1"
MODEL_REPO = "maya-research/maya1"
MODEL_REV = "b1b9b38ca9decbfcfd6c98ea93dd502bfd0f9572"
SNAC_REPO = "hubertsiuzdak/snac_24khz"
SNAC_REV = "d73ad176a12188fcf4f360ba3bf2c2fbbe8f58ec"
ENGINE_VERSION = f"maya1@{MODEL_REV[:10]}"
SR = 24000

# token ids from the model card
CODE_START, CODE_END, CODE_OFFSET = 128257, 128258, 128266
SNAC_MIN, SNAC_MAX, PER_FRAME = 128266, 156937, 7
SOH, EOH, SOA, BOS, TEXT_EOT = 128259, 128260, 128261, 128000, 128009
WARMUP_SAMPLES = 2048
SNAC_TOKENS_PER_SECOND = 86  # ~12.3 SNAC frames/s x 7 tokens

MAYA_TAGS = ("angry", "appalled", "chuckle", "cry", "curious", "disappointed", "excited", "exhale", "gasp", "giggle",
             "gulp", "laugh", "laugh_harder", "mischievous", "sarcastic", "scream", "sigh", "sing", "snort", "whisper")
# Podsmith's unified [tags] -> Maya tokens
UNIFIED_TO_MAYA = {"laugh": "laugh", "chuckle": "chuckle", "sigh": "sigh", "gasp": "gasp", "whisper": "whisper",
                   "crying": "cry", "breath": "exhale"}
DESIGN_TEMPERATURE = {"similar": 0.4, "balanced": 0.6, "wild": 0.85}

MANIFEST = EngineManifest(
    id="maya1",
    name="Maya1 (character voices)",
    version=ENGINE_VERSION,
    kind="tts",
    licence="Apache-2.0",
    licence_url="https://huggingface.co/maya-research/maya1",
    watermark=None,
    description="Maya Research Maya1 (3B): designs expressive and character voices from a description, with emotion "
    "tags in the sample line (<laugh>, <whisper>, <scream>…). Design only: lines are rendered by a cloning engine.",
    default_model=MODEL_ID,
    models=[ModelInfo(id=MODEL_ID, hf_repo=MODEL_REPO, size_gb=6.8, role="design", vram_gb_est=7.5)],
    capabilities=Capabilities(
        clone=False, design=True, instruct=False, emotion_tags=True,
        nonverbal_tags={k: f"<{v}>" for k, v in UNIFIED_TO_MAYA.items()}, speed_native=False, dialogue_native=False,
        max_chars=400, sample_rate=SR, languages=["en"], seed_deterministic=True,
    ),
)

_BRACKET = re.compile(r"\[([a-z_ ]+)\]")
_ANGLE = re.compile(r"<([a-z_]+)>")


def maya_text(text: str) -> tuple[str, list[str]]:
    """Convert [tags] to Maya <tags>; keep valid <tags>; drop the rest. Returns (text, dropped tags)."""
    dropped: list[str] = []

    def bracket(m: re.Match[str]) -> str:
        tag = m.group(1).strip()
        maya = UNIFIED_TO_MAYA.get(tag) or (tag.replace(" ", "_") if tag.replace(" ", "_") in MAYA_TAGS else None)
        if maya is None:
            dropped.append(tag)
            return ""
        return f"<{maya}>"

    def angle(m: re.Match[str]) -> str:
        if m.group(1) in MAYA_TAGS:
            return m.group(0)
        dropped.append(m.group(1))
        return ""

    out = _ANGLE.sub(angle, _BRACKET.sub(bracket, text))
    return " ".join(out.split()), dropped


def safe_description(desc: str) -> str:
    """The description sits inside <description="...">: double quotes would end it early."""
    return " ".join(desc.replace('"', "'").split())


def prompt_ids(tokenizer: Any, description: str, text: str) -> list[int]:
    body = tokenizer.encode(f'<description="{safe_description(description)}"> {text}', add_special_tokens=False)
    return [SOH, BOS, *body, TEXT_EOT, EOH, SOA, CODE_START]


def max_new_tokens(text: str) -> int:
    seconds = len(text.split()) / 2.2 + 1.0
    return int(min(4096, max(400, seconds * SNAC_TOKENS_PER_SECOND * 1.7)))


def snac_levels(token_ids: list[int]) -> list[list[int]]:
    """Generated ids -> 3 SNAC code levels (card's extract_snac_codes + unpack_snac_from_7)."""
    end = token_ids.index(CODE_END) if CODE_END in token_ids else len(token_ids)
    codes = [t for t in token_ids[:end] if SNAC_MIN <= t <= SNAC_MAX]
    frames = len(codes) // PER_FRAME
    l1: list[int] = []
    l2: list[int] = []
    l3: list[int] = []
    for i in range(frames):
        s = [(c - CODE_OFFSET) % 4096 for c in codes[i * 7:(i + 1) * 7]]
        l1.append(s[0])
        l2 += [s[1], s[4]]
        l3 += [s[2], s[3], s[5], s[6]]
    return [l1, l2, l3]


def design_temperature(variation: str) -> float:
    return DESIGN_TEMPERATURE.get(variation, DESIGN_TEMPERATURE["balanced"])


class Maya1Adapter(EngineAdapter):
    def __init__(self) -> None:
        super().__init__(MANIFEST)
        self._model: Any = None
        self._tokenizer: Any = None
        self._snac: Any = None

    def _paths(self) -> tuple[str, str]:
        from huggingface_hub import snapshot_download

        return snapshot_download(MODEL_REPO, revision=MODEL_REV), snapshot_download(SNAC_REPO, revision=SNAC_REV)

    def load(self, model: str) -> LoadResult:
        if model != MODEL_ID:
            raise EngineError("BAD_REQUEST", f"unknown model {model}")
        if self._model is not None:
            return LoadResult(model=model, vram_mb=0, load_ms=0)
        import torch
        from snac import SNAC
        from transformers import AutoModelForCausalLM, AutoTokenizer

        if not torch.cuda.is_available():
            raise EngineError("NO_CUDA", "CUDA GPU not available to PyTorch")
        before = torch.cuda.memory_reserved()
        t0 = time.time()
        model_path, snac_path = self._paths()
        self._tokenizer = AutoTokenizer.from_pretrained(model_path)
        self._model = AutoModelForCausalLM.from_pretrained(model_path, torch_dtype=torch.bfloat16,
                                                           device_map="cuda:0").eval()
        self._snac = SNAC.from_pretrained(snac_path).eval().to("cuda")
        torch.cuda.synchronize()
        vram = int((torch.cuda.memory_reserved() - before) / 2**20)
        return LoadResult(model=model, vram_mb=vram, load_ms=int((time.time() - t0) * 1000))

    def unload(self, model: str | None) -> None:
        self._model = self._tokenizer = self._snac = None
        import gc

        gc.collect()
        try:
            import torch

            torch.cuda.empty_cache()
        except Exception:
            pass

    def loaded_models(self) -> list[str]:
        return [MODEL_ID] if self._model is not None else []

    def download(self, models: list[str] | None = None) -> None:
        self._paths()

    def _render(self, description: str, text: str, seed: int, temperature: float) -> Any:
        import torch

        torch.manual_seed(seed)
        torch.cuda.manual_seed_all(seed)
        ids = torch.tensor([prompt_ids(self._tokenizer, description, text)], device="cuda:0")
        with torch.inference_mode():
            out = self._model.generate(input_ids=ids, attention_mask=torch.ones_like(ids),
                                       max_new_tokens=max_new_tokens(text), min_new_tokens=28,
                                       temperature=temperature, top_p=0.9, repetition_penalty=1.1, do_sample=True,
                                       eos_token_id=CODE_END, pad_token_id=self._tokenizer.pad_token_id)
            levels = snac_levels(out[0, ids.shape[1]:].tolist())
            if len(levels[0]) < 4:
                raise EngineError("NO_AUDIO", "Maya1 produced no audio for this description")
            codes = [torch.tensor(lv, dtype=torch.long, device="cuda:0").unsqueeze(0) for lv in levels]
            audio = self._snac.decoder(self._snac.quantizer.from_codes(codes))[0, 0].float().cpu().numpy()
        return audio[WARMUP_SAMPLES:] if len(audio) > WARMUP_SAMPLES else audio

    def design(self, req: DesignRequest) -> list[SynthResult]:
        from pathlib import Path

        if self._model is None:
            raise EngineError("MODEL_NOT_LOADED", f"{MODEL_ID} is not loaded")
        text, dropped = maya_text(req.text)
        warnings = [f"tag [{t}] not supported by Maya1; dropped" for t in dropped]
        out_dir = Path(req.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        results = []
        for i in range(req.n):
            seed = req.seed + i
            audio = self._render(req.description, text, seed, design_temperature(req.variation))
            path = out_dir / f"candidate_{i + 1}.wav"
            dur = write_wav(path, audio, SR)
            results.append(SynthResult(out_path=str(path), sample_rate=SR, duration_ms=dur,
                                       engine_version=ENGINE_VERSION, seed=seed, warnings=warnings))
        return results


def main() -> None:
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    serve(Maya1Adapter)


if __name__ == "__main__":
    main()
