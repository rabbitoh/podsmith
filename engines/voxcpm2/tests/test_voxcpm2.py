from __future__ import annotations

from pathlib import Path

import pytest
from podsmith_engine_sdk import Delivery, DesignRequest, SynthRequest, VoiceRef
from podsmith_engine_sdk.testing import check_manifest, run_contract
from voxcpm2_worker.adapter import VoxCPM2Adapter, style_instruction


def test_manifest() -> None:
    check_manifest(VoxCPM2Adapter())


def test_style_instruction() -> None:
    assert style_instruction(Delivery()) is None
    assert style_instruction(Delivery(emotion="excited", intensity=0.9)) == "very excited tone"
    assert style_instruction(Delivery(emotion="sad", intensity=0.2, direction="trailing off.")) == "slightly sad tone, trailing off"
    assert style_instruction(Delivery(emotion="whisper")) == "whispering softly"


@pytest.mark.gpu
def test_design_and_expressive_clone(tmp_path: Path) -> None:
    a = VoxCPM2Adapter()
    a.load("voxcpm2")
    text = "G'day, this is a quick test of the VoxCPM two engine."
    cands = a.design(DesignRequest(description="A cheerful Australian man in his thirties", text=text, n=1, seed=5,
                                   out_dir=str(tmp_path)))
    anchor = VoiceRef(anchor_path=cands[0].out_path, anchor_transcript=text, anchor_sha="v1")
    out = tmp_path / "excited.wav"
    res = a.synthesize(SynthRequest(text="No way, that's absolutely brilliant news!", voice=anchor, seed=2,
                                    delivery=Delivery(emotion="excited", intensity=0.9), out_path=str(out)))
    assert res.sample_rate == 48000 and res.duration_ms > 800
    run_contract(a, tmp_path / "contract", anchor)


def test_design_variation_maps_to_guidance() -> None:
    from voxcpm2_worker.adapter import design_cfg

    assert design_cfg("balanced") == 2.0  # unchanged default
    assert design_cfg("similar") > 2.0 > design_cfg("wild")
    assert design_cfg("unknown") == 2.0
