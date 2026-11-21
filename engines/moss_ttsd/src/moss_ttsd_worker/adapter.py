"""MOSS-TTSD v1.0 engine adapter (Apache-2.0): native multi-speaker dialogue scenes (MASTER_PROMPT §8.8).

Verified against the model's remote code at the pinned revision (processing_moss_tts.py / modeling_moss_tts.py):
* ``AutoProcessor.from_pretrained(path, codec_path=..., trust_remote_code=True)`` loads the text tokenizer and the
  MOSS-Audio-Tokenizer codec (``processor.audio_tokenizer``; 1.78B params, 24 kHz).
* ``processor.encode_audios_from_wav([wav, ...], sampling_rate)`` -> codes; ``build_user_message(text, reference)``,
  ``build_assistant_message(audio_codes_list)``; ``processor(conversations, mode="continuation"|"generation")``.
* ``model.generate(input_ids, attention_mask, max_new_tokens, audio_temperature, audio_top_p, audio_top_k,
  audio_repetition_penalty)``; ``processor.decode(outputs)`` decodes codes to waveforms with the codec.
* Speakers are tagged ``[S1]``..``[S5]`` inline; the model returns no per-turn timings (backend aligns them).

Memory (RTX 4080 SUPER, measured 2026-11-21): bf16 weights alone are ~16 GB, so the 8B talker runs 8-bit
(bitsandbytes; audio embeddings and output heads stay bf16). Quantizing while loading leaves ~3.6 GB of allocator
fragmentation and an 18.6 GB load peak, so the int8 weights are quantized once and saved next to the HF cache;
loading that checkpoint is 9.1 GB. The codec (3.6 GB in bf16) lives on the CPU and visits the GPU only to encode
references and decode the result ("swap"), so generation's KV cache never stacks on top of it.
``PODSMITH_MOSS_CODEC_DEVICE=cuda`` keeps it resident; ``=cpu`` runs it on the CPU in fp32.
"""

from __future__ import annotations

import contextlib
import logging
import os
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from podsmith_engine_sdk import (
    Capabilities,
    EngineAdapter,
    EngineError,
    EngineManifest,
    LoadResult,
    ModelInfo,
    serve,
)
from podsmith_engine_sdk.audio import write_wav
from podsmith_engine_sdk.protocol import DialogueRequest, DialogueResult

log = logging.getLogger("podsmith.moss_ttsd")

MODEL_ID = "moss-ttsd-v1.0"
MODEL_REPO = "OpenMOSS-Team/MOSS-TTSD-v1.0"
MODEL_REV = "c7cd852d87aff71cab5bd2b9b05509cedc0ef1ba"
CODEC_REPO = "OpenMOSS-Team/MOSS-Audio-Tokenizer"
CODEC_REV = "3cd226ba2947efa357ef453bcad111b6eafba782"
ENGINE_VERSION = f"moss-ttsd-v1.0@{MODEL_REV[:10]}-int8"
TOKENS_PER_SECOND = 12.5  # model card
WORDS_PER_SECOND = 2.5
MAX_SPEAKERS = 5
SKIP_QUANT = ["lm_heads", "emb_ext"]  # small, quality-critical audio embeddings and output heads stay bf16

MANIFEST = EngineManifest(
    id="moss_ttsd",
    name="MOSS-TTSD (experimental)",
    version=ENGINE_VERSION,
    kind="tts",
    licence="Apache-2.0",
    licence_url="https://github.com/OpenMOSS/MOSS-TTS/blob/main/LICENSE",
    watermark=None,
    description="OpenMOSS MOSS-TTSD v1.0 (8B): renders a whole multi-speaker scene in one pass with natural "
    "turn-taking, cloning each speaker from a 3–10 s reference. Experimental: ~24 GB download, 8-bit on the GPU, "
    "renders at roughly 3× real time.",
    default_model=MODEL_ID,
    models=[ModelInfo(id=MODEL_ID, hf_repo=MODEL_REPO, size_gb=23.8, role="dialogue", vram_gb_est=13.0)],
    capabilities=Capabilities(
        clone=False, design=False, instruct=False, emotion_tags=False, nonverbal_tags={}, speed_native=False,
        dialogue_native=True, max_chars=20000, sample_rate=24000, seed_deterministic=False,
        languages=["en", "zh", "ja", "ko", "de", "fr", "es", "it", "pt", "ru"],
    ),
)


def speaker_order(req: DialogueRequest) -> list[str]:
    order: list[str] = []
    for t in req.turns:
        if t.speaker_key not in order:
            order.append(t.speaker_key)
    return order


def speaker_text(req: DialogueRequest, order: list[str]) -> str:
    """Scene text with MOSS speaker tags: request keys are mapped to [S1]..[Sn] in `order`."""
    tag = {k: f"[S{i + 1}]" for i, k in enumerate(order)}
    return " ".join(f"{tag[t.speaker_key]} {t.text.strip()}" for t in req.turns)


def max_new_tokens(text: str) -> int:
    """Generation budget: ~2.5 words/s, 12.5 tokens/s, 2x headroom (generation stops at end-of-audio)."""
    return int(len(text.split()) / WORDS_PER_SECOND * TOKENS_PER_SECOND * 2) + 200


def codec_swap_mb(codec: Any) -> int:
    """GPU memory the codec takes while it visits the GPU (swap mode). Reported as part of the engine's footprint
    so the GPU manager makes room for it before loading, instead of the visit spilling past the card."""
    return int(sum(p.numel() * p.element_size() for p in codec.parameters()) / 2**20)


def int8_dir() -> Path:
    """Pre-quantized checkpoint, beside the HF cache (HF_HOME = <models>/hf, set by the backend)."""
    hf_home = Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface")
    return hf_home.parent / "moss_ttsd" / f"int8-{MODEL_REV[:10]}"


class MossTTSDAdapter(EngineAdapter):
    def __init__(self) -> None:
        super().__init__(MANIFEST)
        self._model: Any = None
        self._processor: Any = None
        self.codec_device = os.environ.get("PODSMITH_MOSS_CODEC_DEVICE", "swap")
        if self.codec_device not in ("swap", "cuda", "cpu"):
            self.codec_device = "swap"

    # ---- lifecycle --------------------------------------------------------------------------
    def _paths(self) -> tuple[str, str]:
        from huggingface_hub import snapshot_download

        return snapshot_download(MODEL_REPO, revision=MODEL_REV), snapshot_download(CODEC_REPO, revision=CODEC_REV)

    def _ensure_int8(self, model_path: str) -> Path:
        """Quantize once and save (one-time ~15 GB load peak); later loads read int8 weights directly."""
        out = int8_dir()
        if (out / "config.json").exists():
            return out
        import torch
        from transformers import AutoModel, BitsAndBytesConfig

        log.info("quantizing MOSS-TTSD to int8 (one-time) -> %s", out)
        m = AutoModel.from_pretrained(model_path, trust_remote_code=True, dtype=torch.bfloat16,
                                      attn_implementation="sdpa", device_map="cuda:0",
                                      quantization_config=BitsAndBytesConfig(load_in_8bit=True,
                                                                             llm_int8_skip_modules=SKIP_QUANT))
        tmp = out.with_name(out.name + ".partial")
        m.save_pretrained(tmp, max_shard_size="4GB")
        del m
        torch.cuda.empty_cache()
        tmp.replace(out)
        return out

    def load(self, model: str) -> LoadResult:
        if model != MODEL_ID:
            raise EngineError("BAD_REQUEST", f"unknown model {model}")
        if self._model is not None:
            return LoadResult(model=model, vram_mb=0, load_ms=0)
        import torch
        from transformers import AutoModel, AutoProcessor

        if not torch.cuda.is_available():
            raise EngineError("NO_CUDA", "CUDA GPU not available to PyTorch")
        t0 = time.time()
        model_path, codec_path = self._paths()
        int8_path = self._ensure_int8(model_path)
        before = torch.cuda.memory_reserved()
        processor = AutoProcessor.from_pretrained(model_path, codec_path=codec_path, trust_remote_code=True)
        codec_dtype = torch.float32 if self.codec_device == "cpu" else torch.bfloat16
        codec_home = "cuda" if self.codec_device == "cuda" else "cpu"
        processor.audio_tokenizer = processor.audio_tokenizer.to(device=codec_home, dtype=codec_dtype).eval()
        try:
            m = AutoModel.from_pretrained(int8_path, trust_remote_code=True, dtype=torch.bfloat16,
                                          attn_implementation="sdpa", device_map="cuda:0")
        except torch.cuda.OutOfMemoryError as e:
            del processor
            torch.cuda.empty_cache()
            raise EngineError("OUT_OF_VRAM", f"MOSS-TTSD does not fit in free GPU memory: {e}") from e
        self._model, self._processor = m.eval(), processor
        torch.cuda.synchronize()
        torch.cuda.empty_cache()
        vram = int((torch.cuda.memory_reserved() - before) / 2**20)
        if self.codec_device == "swap":
            vram += codec_swap_mb(processor.audio_tokenizer)
        return LoadResult(model=model, vram_mb=vram, load_ms=int((time.time() - t0) * 1000))

    def unload(self, model: str | None) -> None:
        self._model = None
        self._processor = None
        import gc

        gc.collect()
        with contextlib.suppress(Exception):
            import torch

            torch.cuda.empty_cache()

    def loaded_models(self) -> list[str]:
        return [MODEL_ID] if self._model is not None else []

    def download(self, models: list[str] | None = None) -> None:
        log.info("downloading %s and %s", MODEL_REPO, CODEC_REPO)
        model_path, _ = self._paths()
        self._ensure_int8(model_path)

    # ---- dialogue ---------------------------------------------------------------------------
    @contextlib.contextmanager
    def _codec(self) -> Iterator[None]:
        """Run the codec: in swap mode it visits the GPU for this block only. The bf16 codec receives float32
        audio from the processor, so encode/decode run under bf16 autocast (never the talker's generate())."""
        import torch

        codec = self._processor.audio_tokenizer
        if self.codec_device == "cpu":
            yield
            return
        if self.codec_device == "swap":
            codec.to("cuda")
        try:
            with torch.autocast("cuda", dtype=torch.bfloat16):
                yield
        finally:
            if self.codec_device == "swap":
                codec.to("cpu")
                torch.cuda.empty_cache()

    def dialogue(self, req: DialogueRequest) -> DialogueResult:
        import soundfile as sf
        import torch
        import torchaudio

        if self._model is None:
            raise EngineError("MODEL_NOT_LOADED", f"{MODEL_ID} is not loaded")
        order = speaker_order(req)
        if len(order) > MAX_SPEAKERS:
            raise EngineError("BAD_REQUEST", f"MOSS-TTSD supports at most {MAX_SPEAKERS} speakers")
        proc, model = self._processor, self._model
        sr = int(proc.model_config.sampling_rate)
        wavs = []
        for key in order:
            ref = req.speakers.get(key)
            if ref is None:
                raise EngineError("BAD_REQUEST", f"no voice for speaker {key}")
            data, in_sr = sf.read(ref.anchor_path, dtype="float32", always_2d=True)  # torchaudio.load needs torchcodec
            wav = torch.from_numpy(data.mean(axis=1))[None, :]
            wavs.append(torchaudio.functional.resample(wav, in_sr, sr) if in_sr != sr else wav)
        scene = speaker_text(req, order)
        transcripts = [(req.speakers[k].anchor_transcript or "").strip() for k in order]
        continuation = all(transcripts)
        warnings: list[str] = []
        torch.manual_seed(req.seed)
        torch.cuda.manual_seed_all(req.seed)
        with torch.no_grad():
            with self._codec():
                references = proc.encode_audios_from_wav(wavs, sampling_rate=sr)
                prompt_audio = (proc.encode_audios_from_wav([torch.cat(wavs, dim=-1)], sampling_rate=sr)[0]
                                if continuation else None)
            if continuation:  # the model card's recommended cloning path
                prompt_text = " ".join(f"[S{i + 1}] {t}" for i, t in enumerate(transcripts))
                conversation = [proc.build_user_message(text=f"{prompt_text} {scene}", reference=references),
                                proc.build_assistant_message(audio_codes_list=[prompt_audio])]
            else:
                warnings.append("a voice has no reference transcript; cloned from audio only (lower similarity)")
                conversation = [proc.build_user_message(text=scene, reference=references)]
            batch = proc([conversation], mode="continuation" if continuation else "generation")
            p = req.params
            outputs = model.generate(
                input_ids=batch["input_ids"].to("cuda:0"), attention_mask=batch["attention_mask"].to("cuda:0"),
                max_new_tokens=int(p.get("max_new_tokens") or max_new_tokens(scene)),
                audio_temperature=float(p.get("temperature", 1.1)), audio_top_p=float(p.get("top_p", 0.9)),
                audio_top_k=int(p.get("top_k", 50)), audio_repetition_penalty=float(p.get("repetition_penalty", 1.1)),
            )
            torch.cuda.empty_cache()  # release the KV cache before the codec visits the GPU
            with self._codec():
                messages = proc.decode(outputs)
        msg = messages[0] if messages else None
        if msg is None or not msg.audio_codes_list:
            raise EngineError("NO_AUDIO", "MOSS-TTSD returned no audio for this scene")
        audio = torch.cat([a.reshape(-1) for a in msg.audio_codes_list]).float().numpy()
        dur = write_wav(req.out_path, audio, sr)
        return DialogueResult(out_path=req.out_path, sample_rate=sr, duration_ms=dur, segments=None, warnings=warnings)


def main() -> None:
    serve(MossTTSDAdapter)


if __name__ == "__main__":
    main()
