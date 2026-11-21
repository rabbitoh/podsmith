from pathlib import Path

import numpy as np
from mock_worker.adapter import MockAdapter
from podsmith_engine_sdk import SynthRequest, VoiceRef
from podsmith_engine_sdk.audio import write_wav
from podsmith_engine_sdk.protocol import TranscribeRequest, VadRequest
from podsmith_engine_sdk.testing import run_contract


def _anchor(tmp_path: Path) -> VoiceRef:
    p = tmp_path / "anchor.wav"
    write_wav(p, 0.1 * np.sin(np.linspace(0, 2000, 24000)), 24000)
    return VoiceRef(anchor_path=str(p), anchor_transcript="hello", anchor_sha="abc")


def test_contract(tmp_path: Path) -> None:
    run_contract(MockAdapter(), tmp_path, _anchor(tmp_path))


def test_transcribe_roundtrip(tmp_path: Path) -> None:
    a = MockAdapter()
    out = tmp_path / "x.wav"
    a.synthesize(SynthRequest(text="Hello there [laugh] friend.", voice=_anchor(tmp_path), out_path=str(out)))
    res = a.transcribe(TranscribeRequest(path=str(out)))
    assert res.text == "Hello there friend."
    assert len(res.words) == 3


def test_truncate_failure_mode(tmp_path: Path) -> None:
    a = MockAdapter()
    voice = _anchor(tmp_path)
    good = a.synthesize(SynthRequest(text="One two three four five six seven eight.", voice=voice,
                                     out_path=str(tmp_path / "g.wav")))
    bad = a.synthesize(SynthRequest(text="One two three four five six seven eight nine.", voice=voice,
                                    out_path=str(tmp_path / "b.wav"), params={"mock_fail": "truncate"}))
    assert bad.duration_ms < good.duration_ms / 2


def test_vad_finds_speech(tmp_path: Path) -> None:
    a = MockAdapter()
    out = tmp_path / "v.wav"
    a.synthesize(SynthRequest(text="Hello world.", voice=_anchor(tmp_path), out_path=str(out)))
    res = a.vad(VadRequest(path=str(out)))
    assert res.segments and res.segments[0][0] < 0.2
