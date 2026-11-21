"""Mock engine: deterministic 'babble' synthesis plus fake tools, for tests without a GPU.

Each synthesized file gets a sidecar `<file>.mock.json` holding the spoken text, so the mock
transcriber can return it exactly (WER 0) unless a failure mode was requested via params:

* ``params.mock_fail == "truncate"``  -> audio cut to 25 % (fails duration/cps QA)
* ``params.mock_fail == "wrong_text"`` -> sidecar text replaced (fails WER QA)
* ``params.mock_fail_attempts == N``  -> only the first N attempts (seed order) fail
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
from pathlib import Path

import numpy as np
import soundfile as sf
from podsmith_engine_sdk import (
    Capabilities,
    DesignRequest,
    DialogueRequest,
    DialogueResult,
    EngineAdapter,
    EngineManifest,
    LoadResult,
    ModelInfo,
    SynthRequest,
    SynthResult,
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

SR = 24000
TAGS = {t: f"[{t}]" for t in ("laugh", "chuckle", "sigh", "gasp", "breath", "cough", "clears throat", "hmm")}
TAG_RE = re.compile(r"\[(?:/?)[a-z ]+\]")

MANIFEST = EngineManifest(
    id="mock",
    name="Mock engine",
    version="1.0.0",
    kind="mock",
    licence="MIT",
    description="Deterministic tones for tests and UI development. Not real speech.",
    default_model="mock-tts",
    models=[
        ModelInfo(id="mock-tts", size_gb=0, role="clone"),
        ModelInfo(id="mock-design", size_gb=0, role="design"),
        ModelInfo(id="mock-dialogue", size_gb=0, role="dialogue"),
    ],
    capabilities=Capabilities(
        clone=True, design=True, instruct=True, emotion_tags=True, nonverbal_tags=TAGS, speed_native=True,
        dialogue_native=True, max_chars=600, sample_rate=SR, seed_deterministic=True,
        tools=["transcribe", "separate", "denoise", "vad"], batch_size=4,
    ),
)


def _seed_int(*parts: object) -> int:
    h = hashlib.sha256("|".join(str(p) for p in parts).encode()).digest()
    return int.from_bytes(h[:4], "little")


def babble(text: str, f0: float, seed: int, speed: float = 1.0, intensity: float = 0.5) -> np.ndarray:
    """Syllable-like harmonic bursts; duration ~ len(text)/15 s / speed."""
    rng = np.random.default_rng(seed)
    spoken = TAG_RE.sub(" ", text).strip()
    out: list[np.ndarray] = [np.zeros(int(0.04 * SR), np.float32)]
    syl = 0.16 / max(0.5, speed)
    for ch_group in re.findall(r"[^\s]+|\s+", spoken):
        if ch_group.isspace():
            out.append(np.zeros(int(0.03 * SR / speed), np.float32))
            continue
        n_syl = max(1, round(len(ch_group) / 3))
        for _ in range(n_syl):
            n = int(syl * SR)
            t = np.arange(n) / SR
            pitch = f0 * (1 + 0.08 * rng.standard_normal())
            wave = sum(np.sin(2 * np.pi * pitch * k * t) / k for k in range(1, 5))
            env = np.sin(np.pi * np.linspace(0, 1, n)) ** 1.5
            out.append((0.25 + 0.25 * intensity) * wave * env / 2.1)
        if ch_group[-1] in ".!?":
            out.append(np.zeros(int(0.22 * SR / speed), np.float32))
        elif ch_group[-1] in ",;:":
            out.append(np.zeros(int(0.1 * SR / speed), np.float32))
    for _tag in TAG_RE.findall(text):
        n = int(0.35 * SR)
        out.append(0.15 * rng.standard_normal(n) * np.hanning(n))
    out.append(np.zeros(int(0.04 * SR), np.float32))
    return np.concatenate(out).astype(np.float32)


class MockAdapter(EngineAdapter):
    def __init__(self) -> None:
        super().__init__(MANIFEST)
        self._loaded: set[str] = set()
        self._attempts: dict[str, int] = {}

    def load(self, model: str) -> LoadResult:
        self._loaded.add(model)
        return LoadResult(model=model, vram_mb=0, load_ms=1)

    def unload(self, model: str | None) -> None:
        if model is None:
            self._loaded.clear()
        else:
            self._loaded.discard(model)

    def loaded_models(self) -> list[str]:
        return sorted(self._loaded)

    def vram_used_mb(self) -> int:
        return 0

    def synthesize(self, req: SynthRequest) -> SynthResult:
        f0 = 95 + (_seed_int(req.voice.anchor_sha) % 170)
        audio = babble(req.text, f0, _seed_int(req.text, req.seed), req.delivery.speed, req.delivery.intensity)
        spoken = " ".join(TAG_RE.sub(" ", req.text).split())
        fail = req.params.get("mock_fail")
        key = f"{req.voice.anchor_sha}|{req.text}"
        self._attempts[key] = self._attempts.get(key, 0) + 1
        if fail and self._attempts[key] <= int(req.params.get("mock_fail_attempts", 99)):
            if fail == "truncate":
                audio = audio[: len(audio) // 4]
                spoken = " ".join(spoken.split()[: max(1, len(spoken.split()) // 4)])
            elif fail == "wrong_text":
                spoken = "completely different words were spoken here instead"
        warnings = [f"unsupported tag dropped: {t}" for t in TAG_RE.findall(req.text) if t.strip("[]/") not in TAGS]
        dur = write_wav(req.out_path, audio, SR)
        Path(req.out_path + ".mock.json").write_text(json.dumps({"text": spoken}), encoding="utf-8")
        return SynthResult(out_path=req.out_path, sample_rate=SR, duration_ms=dur, engine_version="1.0.0",
                           seed=req.seed, warnings=warnings)

    def design(self, req: DesignRequest) -> list[SynthResult]:
        out = []
        for i in range(req.n):
            seed = req.seed + i
            f0 = 95 + (_seed_int(req.description, seed) % 170)
            audio = babble(req.text, f0, seed)
            path = Path(req.out_dir) / f"candidate_{i + 1}.wav"
            dur = write_wav(path, audio, SR)
            Path(str(path) + ".mock.json").write_text(json.dumps({"text": req.text}), encoding="utf-8")
            out.append(SynthResult(out_path=str(path), sample_rate=SR, duration_ms=dur, engine_version="1.0.0",
                                   seed=seed))
        return out

    def dialogue(self, req: DialogueRequest) -> DialogueResult:
        pieces, segments, cursor = [], [], 0
        for i, turn in enumerate(req.turns):
            voice = req.speakers[turn.speaker_key]
            a = babble(turn.text, 95 + (_seed_int(voice.anchor_sha) % 170), _seed_int(turn.text, req.seed))
            segments.append({"turn_index": i, "start_ms": int(cursor * 1000 / SR),
                             "end_ms": int((cursor + len(a)) * 1000 / SR)})
            pieces += [a, np.zeros(int(0.25 * SR), np.float32)]
            cursor += len(a) + int(0.25 * SR)
        dur = write_wav(req.out_path, np.concatenate(pieces), SR)
        text = " ".join(t.text for t in req.turns)
        Path(req.out_path + ".mock.json").write_text(json.dumps({"text": text}), encoding="utf-8")
        return DialogueResult(out_path=req.out_path, sample_rate=SR, duration_ms=dur, segments=segments)

    # ---- tools ------------------------------------------------------------------------------
    def transcribe(self, req: TranscribeRequest) -> TranscribeResult:
        sidecar = Path(req.path + ".mock.json")
        text = json.loads(sidecar.read_text(encoding="utf-8"))["text"] if sidecar.exists() else (req.hint_text or "")
        info = sf.info(req.path)
        duration = info.frames / info.samplerate
        words = text.split()
        step = duration / max(1, len(words))
        return TranscribeResult(
            text=text,
            words=[Word(word=w, start=round(i * step, 3), end=round((i + 0.9) * step, 3)) for i, w in enumerate(words)],
            duration_s=duration,
        )

    def separate(self, req: SeparateRequest) -> SeparateResult:
        out = Path(req.out_dir)
        out.mkdir(parents=True, exist_ok=True)
        vocals = out / "vocals.wav"
        shutil.copyfile(req.path, vocals)
        return SeparateResult(vocals_path=str(vocals), instrumental_path=None, instrumental_rms_db=-80.0)

    def denoise(self, req: DenoiseRequest) -> DenoiseResult:
        audio, sr = read_mono(req.path)
        write_wav(req.out_path, audio, sr)
        return DenoiseResult(out_path=req.out_path)

    def vad(self, req: VadRequest) -> VadResult:
        audio, sr = read_mono(req.path)
        frame = int(0.02 * sr)
        n = len(audio) // frame
        if n == 0:
            return VadResult(segments=[], duration_s=len(audio) / sr)
        energy = np.sqrt((audio[: n * frame].reshape(n, frame) ** 2).mean(axis=1) + 1e-12)
        active = energy > max(1e-4, energy.max() * 0.05)
        segs: list[tuple[float, float]] = []
        start = None
        silence_frames = int(req.min_silence_ms / 20)
        gap = 0
        for i, a in enumerate(active):
            if a:
                if start is None:
                    start = i
                gap = 0
            elif start is not None:
                gap += 1
                if gap >= silence_frames:
                    segs.append((start * 0.02, (i - gap + 1) * 0.02))
                    start, gap = None, 0
        if start is not None:
            segs.append((start * 0.02, (n - gap) * 0.02))
        return VadResult(segments=segs, duration_s=len(audio) / sr)


def main() -> None:
    time.sleep(0)
    serve(MockAdapter)
