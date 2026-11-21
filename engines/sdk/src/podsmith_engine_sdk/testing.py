"""Shared worker contract tests. Each engine's tests call `run_contract(adapter, tmp_path, anchor)`."""

from __future__ import annotations

from pathlib import Path

import soundfile as sf

from .adapter import EngineAdapter, EngineError
from .protocol import DesignRequest, EngineManifest, SynthRequest, VoiceRef


def check_manifest(adapter: EngineAdapter) -> None:
    m = EngineManifest.model_validate(adapter.manifest.model_dump())
    assert m.id and m.licence and m.models, "manifest must declare id, licence and models"
    assert m.default_model in {x.id for x in m.models}, "default_model must be one of models"


def check_load_unload(adapter: EngineAdapter, model: str | None = None) -> None:
    model = model or adapter.manifest.default_model
    adapter.load(model)
    adapter.load(model)  # idempotent
    assert model in adapter.loaded_models()
    adapter.unload(model)
    adapter.unload(model)  # idempotent
    assert model not in adapter.loaded_models()


def check_synthesize(adapter: EngineAdapter, tmp_path: Path, anchor: VoiceRef, model: str | None = None) -> None:
    caps = adapter.manifest.capabilities
    if not caps.clone:
        return
    model = model or adapter.manifest.default_model
    adapter.load(model)
    tags = list(caps.nonverbal_tags.keys())
    text = "Hello there, this is a contract test of the engine."
    unsupported = "[definitely-not-a-tag]"
    out = tmp_path / "contract.wav"
    res = adapter.synthesize(
        SynthRequest(text=f"{text} {unsupported}", voice=anchor, seed=7, out_path=str(out), model=model)
    )
    assert out.exists(), "synthesize must write out_path"
    info = sf.info(str(out))
    assert info.frames > 0 and info.samplerate == res.sample_rate
    assert res.duration_ms > 300
    if caps.seed_deterministic:
        out2 = tmp_path / "contract2.wav"
        adapter.synthesize(
            SynthRequest(text=f"{text} {unsupported}", voice=anchor, seed=7, out_path=str(out2), model=model)
        )
        a, _ = sf.read(str(out))
        b, _ = sf.read(str(out2))
        assert len(a) == len(b), "same seed should give same length"
    del tags


def check_design(adapter: EngineAdapter, tmp_path: Path) -> None:
    if not adapter.manifest.capabilities.design:
        try:
            adapter.design(DesignRequest(description="x", text="y", n=1, out_dir=str(tmp_path)))
        except EngineError as e:
            assert e.code == "UNSUPPORTED"
        return
    design_model = next((m.id for m in adapter.manifest.models if m.role == "design"), None)
    if design_model:
        adapter.load(design_model)
    res = adapter.design(
        DesignRequest(description="A calm Australian woman in her thirties.", text="Testing one two three.",
                      n=2, seed=3, out_dir=str(tmp_path / "design"), model=design_model)
    )
    assert len(res) == 2
    for r in res:
        assert Path(r.out_path).exists()


def run_contract(adapter: EngineAdapter, tmp_path: Path, anchor: VoiceRef) -> None:
    check_manifest(adapter)
    check_load_unload(adapter)
    check_synthesize(adapter, tmp_path, anchor)
    check_design(adapter, tmp_path)
