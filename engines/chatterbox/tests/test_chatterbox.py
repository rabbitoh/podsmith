from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from chatterbox_worker.adapter import ChatterboxAdapter, exaggeration_for
from podsmith_engine_sdk import Delivery, SynthRequest, VoiceRef
from podsmith_engine_sdk.audio import write_wav
from podsmith_engine_sdk.testing import check_manifest, run_contract


def test_manifest() -> None:
    a = ChatterboxAdapter()
    check_manifest(a)
    assert a.manifest.watermark == "PerTh"


def test_exaggeration_mapping() -> None:
    assert exaggeration_for("neutral", 0.9) == 0.5
    assert exaggeration_for("excited", 1.0) == 1.15
    assert exaggeration_for("sad", 0.0) == 0.35


def test_variant_selection() -> None:
    a = ChatterboxAdapter()
    ref = VoiceRef(anchor_path="x.wav", anchor_sha="s")
    assert a._variant(SynthRequest(text="Ha [laugh] yes", voice=ref, out_path="o.wav")) == "chatterbox-turbo"
    assert a._variant(SynthRequest(text="Plain line", voice=ref, out_path="o.wav")) == "chatterbox"
    assert a._variant(SynthRequest(text="Plain", voice=ref, out_path="o.wav", params={"variant": "turbo"})) == "chatterbox-turbo"


def _anchor(tmp: Path) -> VoiceRef:
    fixture = Path(__file__).resolve().parents[3] / "backend" / "src" / "podsmith" / "fixtures" / "anchor_en_au.wav"
    if fixture.exists():
        return VoiceRef(anchor_path=str(fixture), anchor_transcript="", anchor_sha="fixture")
    p = tmp / "anchor.wav"
    write_wav(p, 0.1 * np.sin(np.linspace(0, 6000, 24000 * 4)), 24000)
    return VoiceRef(anchor_path=str(p), anchor_sha="tone")


@pytest.mark.gpu
def test_tags_and_emotion(tmp_path: Path) -> None:
    a = ChatterboxAdapter()
    anchor = _anchor(tmp_path)
    a.load("chatterbox")
    r1 = a.synthesize(SynthRequest(text="Honestly, I can't believe that just happened!", voice=anchor, seed=1,
                                   delivery=Delivery(emotion="excited", intensity=0.9), out_path=str(tmp_path / "e.wav")))
    r2 = a.synthesize(SynthRequest(text="That is hilarious [laugh] stop it.", voice=anchor, seed=1,
                                   out_path=str(tmp_path / "t.wav")))
    assert r1.duration_ms > 800 and r2.duration_ms > 800 and "turbo" in r2.engine_version
    run_contract(a, tmp_path / "contract", anchor)


def test_short_reference_is_repeated_for_turbo(tmp_path: Path) -> None:
    import soundfile as sf
    from chatterbox_worker.adapter import TURBO_MIN_REF_S, extend_reference, turbo_reference

    sr = 24000
    short = (0.1 * np.sin(np.linspace(0, 3000, sr * 3))).astype(np.float32)  # a 3 s clone reference
    longer = extend_reference(short, sr)
    assert len(longer) / sr > TURBO_MIN_REF_S and np.allclose(longer[: len(short)], short)
    ok = (0.1 * np.ones(sr * 7)).astype(np.float32)
    assert extend_reference(ok, sr) is ok  # long enough: untouched
    src = tmp_path / "ref.wav"
    write_wav(src, short, sr)
    path, extended = turbo_reference(str(src), tmp_path, "abc123")
    assert extended and path != str(src) and sf.info(path).duration > TURBO_MIN_REF_S
    assert sf.info(str(src)).duration < 3.1  # the voice's own anchor file is never modified
