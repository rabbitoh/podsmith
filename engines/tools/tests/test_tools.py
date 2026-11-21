"""Tools worker: manifest contract, plus GPU checks of transcription, vocal isolation and VAD (MASTER_PROMPT §11.2).

GPU tests use the backend's fixture voice (a Qwen3-designed sentence with a known transcript) and need the models in
PODSMITH_MODELS_DIR and FFmpeg on PATH (audio-separator checks for it)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import soundfile as sf
from podsmith_engine_sdk.protocol import SeparateRequest, TranscribeRequest, VadRequest
from podsmith_engine_sdk.testing import check_manifest
from tools_worker.adapter import ToolsAdapter

FIXTURE = Path(__file__).resolve().parents[3] / "backend" / "src" / "podsmith" / "fixtures" / "anchor_en_au.wav"


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z']+", text.lower().replace("g'day", "gday"))


def test_manifest() -> None:
    a = ToolsAdapter()
    check_manifest(a)
    assert {"transcribe", "separate", "denoise", "vad"} <= set(a.manifest.capabilities.tools)
    assert not a.manifest.capabilities.clone


@pytest.mark.gpu
def test_transcribe_fixture_with_word_timings() -> None:
    a = ToolsAdapter()
    tr = a.transcribe(TranscribeRequest(path=str(FIXTURE), language="en", word_timestamps=True))
    expected = _words(FIXTURE.with_suffix(".txt").read_text(encoding="utf-8"))
    got = _words(tr.text)
    matched = sum(1 for w in expected if w in got)
    assert matched / len(expected) >= 0.85, tr.text
    starts = [w.start for w in tr.words]
    assert starts == sorted(starts) and tr.words[-1].end <= tr.duration_s + 0.1


@pytest.mark.gpu
def test_separate_keeps_length(tmp_path: Path) -> None:
    res = ToolsAdapter().separate(SeparateRequest(path=str(FIXTURE), out_dir=str(tmp_path)))
    src, out = sf.info(str(FIXTURE)), sf.info(res.vocals_path)
    assert abs(out.frames / out.samplerate - src.frames / src.samplerate) < 0.1


@pytest.mark.gpu
def test_vad_finds_the_speech() -> None:
    res = ToolsAdapter().vad(VadRequest(path=str(FIXTURE)))
    assert res.segments and res.segments[0][0] < 1.0
    assert sum(e - s for s, e in res.segments) > 0.6 * res.duration_s
