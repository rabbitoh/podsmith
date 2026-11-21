"""Tools worker: transcription, vocal isolation, denoise, VAD (all MIT-licensed code).

Verified APIs (installed versions):
* faster-whisper 1.2.1: ``WhisperModel(name, device, compute_type, download_root).transcribe(path, language, word_timestamps)``
* audio-separator 0.48.0: ``Separator(output_dir, model_file_dir).load_model(model_filename=...)``, ``.separate(path)``
* deepfilternet-rs 0.1.1: ``DeepFilterNetRealtime(atten_lim=...)`` with ``process_chunk`` / ``finalize`` at 48 kHz
* silero-vad 6.2.3: ``load_silero_vad()``, ``get_speech_timestamps(tensor, model, sampling_rate, return_seconds)``
"""

from __future__ import annotations

import logging
import os
import shutil
import sys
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
    serve,
)
from podsmith_engine_sdk.audio import read_mono, write_wav
from podsmith_engine_sdk.protocol import (
    DenoiseRequest,
    DenoiseResult,
    SeparateRequest,
    SeparateResult,
    TranscribeRequest,
    TranscribeResult,
    VadRequest,
    VadResult,
    Word,
)

log = logging.getLogger("podsmith.tools")

WHISPER_MODEL = "large-v3-turbo"
SEPARATOR_MODEL = "vocals_mel_band_roformer.ckpt"

MANIFEST = EngineManifest(
    id="tools",
    name="Tools (transcribe · isolate · denoise)",
    version="1.0.0",
    kind="tools",
    licence="MIT",
    description="faster-whisper large-v3-turbo transcription with word timings, Mel-Band RoFormer vocal isolation, "
    "DeepFilterNet3 denoising and Silero VAD. Used for voice cleanup, automatic take QA and captions.",
    default_model="whisper",
    models=[
        ModelInfo(id="whisper", hf_repo="mobiuslabsgmbh/faster-whisper-large-v3-turbo", size_gb=1.6, role="tool",
                  vram_gb_est=2.5),
        ModelInfo(id="separator", hf_repo=None, size_gb=0.9, role="tool", vram_gb_est=2.5),
    ],
    capabilities=Capabilities(tools=["transcribe", "separate", "denoise", "vad"], sample_rate=48000),
)


def _cuda_dll_dirs() -> None:
    """CTranslate2 needs cuBLAS/cuDNN DLLs on Windows; torch wheels ship them in torch/lib."""
    if sys.platform != "win32":
        return
    try:
        import torch

        lib = Path(torch.__file__).parent / "lib"
        if lib.exists():
            os.add_dll_directory(str(lib))
            os.environ["PATH"] = str(lib) + os.pathsep + os.environ.get("PATH", "")
    except Exception:
        log.warning("could not register torch CUDA DLL dir")


class ToolsAdapter(EngineAdapter):
    def __init__(self) -> None:
        super().__init__(MANIFEST)
        self._whisper: Any = None
        self._separator: Any = None
        self._vad: Any = None
        base = os.environ.get("PODSMITH_MODELS_DIR") or str(Path(os.environ.get("PODSMITH_DATA_DIR", ".")) / "models")
        self.models_dir = Path(base) / "tools"

    # ---- lifecycle --------------------------------------------------------------------------
    def load(self, model: str) -> LoadResult:
        t0 = time.time()
        before = self.vram_used_mb()
        if model == "whisper" and self._whisper is None:
            _cuda_dll_dirs()
            from faster_whisper import WhisperModel

            try:
                self._whisper = WhisperModel(WHISPER_MODEL, device="cuda", compute_type="float16",
                                             download_root=str(self.models_dir / "whisper"))
            except Exception as e:  # CUDA DLL problems -> CPU fallback (slower but works)
                log.warning("whisper CUDA load failed (%s); falling back to CPU int8", e)
                self._whisper = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8",
                                             download_root=str(self.models_dir / "whisper"))
        elif model == "separator" and self._separator is None:
            from audio_separator.separator import Separator

            out = self.models_dir / "separator_out"
            out.mkdir(parents=True, exist_ok=True)
            self._separator = Separator(output_dir=str(out), model_file_dir=str(self.models_dir / "separator"),
                                        output_format="WAV", log_level=logging.WARNING)
            self._separator.load_model(model_filename=SEPARATOR_MODEL)
        elif model not in ("whisper", "separator"):
            raise EngineError("BAD_REQUEST", f"unknown model {model}")
        return LoadResult(model=model, vram_mb=max(0, self.vram_used_mb() - before) or 2500,
                          load_ms=int((time.time() - t0) * 1000))

    def unload(self, model: str | None) -> None:
        if model in (None, "whisper"):
            self._whisper = None
        if model in (None, "separator"):
            self._separator = None
        import gc

        gc.collect()
        try:
            import torch

            torch.cuda.empty_cache()
        except Exception:
            pass

    def loaded_models(self) -> list[str]:
        return [m for m, obj in (("whisper", self._whisper), ("separator", self._separator)) if obj is not None]

    def download(self, models: list[str] | None = None) -> None:
        self.load("whisper")
        self.load("separator")
        self.unload(None)
        from deepfilternet_rs import DeepFilterNetRealtime

        DeepFilterNetRealtime(atten_lim=18.0).close()
        self._load_vad()

    # ---- tools ------------------------------------------------------------------------------
    def transcribe(self, req: TranscribeRequest) -> TranscribeResult:
        if self._whisper is None:
            self.load("whisper")
        # Decode ourselves (soundfile + resample) instead of letting faster-whisper use PyAV: the installed PyAV
        # rejects faster-whisper's `metadata_errors` argument.
        audio, sr = read_mono(req.path)
        if sr != 16000:
            import torch
            import torchaudio.functional as AF

            audio = AF.resample(torch.from_numpy(np.ascontiguousarray(audio)), sr, 16000).numpy()
        segments, info = self._whisper.transcribe(audio.astype(np.float32), language=req.language or None,
                                                  word_timestamps=req.word_timestamps, beam_size=5,
                                                  condition_on_previous_text=False)
        words: list[Word] = []
        texts: list[str] = []
        for seg in segments:
            texts.append(seg.text.strip())
            for w in seg.words or []:
                words.append(Word(word=w.word.strip(), start=round(float(w.start), 3), end=round(float(w.end), 3)))
        return TranscribeResult(text=" ".join(t for t in texts if t), words=words, duration_s=float(info.duration))

    def separate(self, req: SeparateRequest) -> SeparateResult:
        if self._separator is None:
            self.load("separator")
        out_dir = Path(req.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        self._separator.output_dir = str(out_dir)
        if hasattr(self._separator, "model_instance") and self._separator.model_instance is not None:
            self._separator.model_instance.output_dir = str(out_dir)
        outputs = self._separator.separate(req.path)
        paths = [Path(p) if Path(p).is_absolute() else out_dir / p for p in outputs]
        vocals = next((p for p in paths if "(vocals)" in p.name.lower()), paths[0])
        other = next((p for p in paths if p != vocals), None)
        vocals_dst = out_dir / "vocals.wav"
        shutil.move(str(vocals), vocals_dst)
        inst_db = None
        other_dst = None
        if other is not None:
            other_dst = out_dir / "instrumental.wav"
            shutil.move(str(other), other_dst)
            x, _ = read_mono(other_dst)
            inst_db = float(20 * np.log10(np.sqrt(np.mean(np.square(x, dtype=np.float64))) + 1e-12))
        return SeparateResult(vocals_path=str(vocals_dst), instrumental_path=str(other_dst) if other_dst else None,
                              instrumental_rms_db=inst_db)

    def denoise(self, req: DenoiseRequest) -> DenoiseResult:
        from deepfilternet_rs import DeepFilterNetRealtime

        audio, sr = read_mono(req.path)
        dfn = DeepFilterNetRealtime(atten_lim=float(req.atten_lim_db))
        if sr != dfn.sample_rate:
            raise EngineError("BAD_REQUEST", f"denoise expects {dfn.sample_rate} Hz input, got {sr}")
        hop = dfn.frame_length * 200
        parts = [dfn.process_chunk(np.ascontiguousarray(audio[i : i + hop], dtype=np.float32))
                 for i in range(0, len(audio), hop)]
        parts.append(dfn.finalize())
        out = np.concatenate([p for p in parts if p.size])[: len(audio)]
        write_wav(req.out_path, out, sr)
        return DenoiseResult(out_path=req.out_path)

    def _load_vad(self) -> Any:
        if self._vad is None:
            from silero_vad import load_silero_vad

            self._vad = load_silero_vad()
        return self._vad

    def vad(self, req: VadRequest) -> VadResult:
        import torch
        from silero_vad import get_speech_timestamps

        audio, sr = read_mono(req.path)
        duration = len(audio) / sr
        if sr != 16000:
            import torchaudio.functional as AF

            audio = AF.resample(torch.from_numpy(audio), sr, 16000).numpy()
        stamps = get_speech_timestamps(torch.from_numpy(audio), self._load_vad(), sampling_rate=16000,
                                       return_seconds=True, min_silence_duration_ms=req.min_silence_ms)
        return VadResult(segments=[(float(s["start"]), float(s["end"])) for s in stamps], duration_s=duration)


def main() -> None:
    serve(ToolsAdapter)
