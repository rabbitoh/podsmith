from __future__ import annotations

from pathlib import Path

import pytest
import soundfile as sf
from podsmith_engine_sdk import DesignRequest, SynthRequest, VoiceRef
from podsmith_engine_sdk.testing import check_manifest, run_contract
from qwen3_worker.adapter import Qwen3Adapter


def test_manifest() -> None:
    check_manifest(Qwen3Adapter())


@pytest.mark.gpu
def test_design_then_clone(tmp_path: Path) -> None:
    a = Qwen3Adapter()
    a.load("qwen3-design-1.7b")
    text = "G'day, I'm testing the Qwen three voice engine for Podsmith today."
    cands = a.design(DesignRequest(description="Australian woman in her thirties, warm, clear, friendly.",
                                   text=text, n=2, seed=11, out_dir=str(tmp_path)))
    assert len(cands) == 2 and all(Path(c.out_path).exists() for c in cands)
    a.unload("qwen3-design-1.7b")
    anchor = VoiceRef(anchor_path=cands[0].out_path, anchor_transcript=text, anchor_sha="t1")
    a.load("qwen3-base-1.7b")
    out = tmp_path / "clone.wav"
    res = a.synthesize(SynthRequest(text="This sentence is cloned from the designed voice.", voice=anchor, seed=3,
                                    out_path=str(out)))
    assert res.duration_ms > 1000 and sf.info(str(out)).frames > 0
    run_contract(a, tmp_path / "contract", anchor)


def test_design_variation_maps_to_sampling_temperature() -> None:
    from qwen3_worker.adapter import design_sampling

    assert design_sampling("balanced") == {"temperature": 0.9, "subtalker_temperature": 0.9}  # model defaults
    assert design_sampling("similar")["temperature"] < 0.9 < design_sampling("wild")["temperature"]
    assert design_sampling("unknown") == design_sampling("balanced")
