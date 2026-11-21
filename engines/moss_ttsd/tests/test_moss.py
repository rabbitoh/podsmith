"""MOSS-TTSD adapter: request -> MOSS text formatting, generation budget, checkpoint location (no GPU needed)."""

from __future__ import annotations

from pathlib import Path

import pytest
from moss_ttsd_worker import adapter
from podsmith_engine_sdk.protocol import DialogueRequest, DialogueTurn, VoiceRef


def _req(keys: list[str]) -> DialogueRequest:
    voices = {k: VoiceRef(anchor_path=f"{k}.wav", anchor_transcript="hi", anchor_sha=k) for k in set(keys)}
    return DialogueRequest(turns=[DialogueTurn(speaker_key=k, text=f" line {i} ") for i, k in enumerate(keys)],
                           speakers=voices, out_path="x.wav")


def test_speaker_tags_follow_first_appearance() -> None:
    req = _req(["JACK", "MIA", "JACK", "PRIYA"])
    order = adapter.speaker_order(req)
    assert order == ["JACK", "MIA", "PRIYA"]
    assert adapter.speaker_text(req, order) == "[S1] line 0 [S2] line 1 [S1] line 2 [S3] line 3"


def test_generation_budget_scales_with_words() -> None:
    short, long = adapter.max_new_tokens("a " * 10), adapter.max_new_tokens("a " * 100)
    assert short == int(10 / 2.5 * 12.5 * 2) + 200
    assert long - 200 == 10 * (short - 200)  # linear in words above the fixed floor


def test_int8_checkpoint_lives_beside_the_hf_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HF_HOME", "D:/Podsmith/models/hf")
    assert adapter.int8_dir() == Path("D:/Podsmith/models/moss_ttsd") / f"int8-{adapter.MODEL_REV[:10]}"


def test_manifest_is_dialogue_only() -> None:
    caps = adapter.MANIFEST.capabilities
    assert caps.dialogue_native and not caps.clone and not caps.design
    assert adapter.MANIFEST.licence == "Apache-2.0"
    assert adapter.MANIFEST.models[0].role == "dialogue"


def test_bad_codec_setting_falls_back_to_swap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PODSMITH_MOSS_CODEC_DEVICE", "tpu")
    assert adapter.MossTTSDAdapter().codec_device == "swap"


def test_manifest_contract() -> None:
    from podsmith_engine_sdk.testing import check_manifest

    check_manifest(adapter.MossTTSDAdapter())


@pytest.mark.gpu
def test_dialogue_with_fixture_voice(tmp_path: Path) -> None:
    import soundfile as sf

    fixture = Path(__file__).resolve().parents[3] / "backend" / "src" / "podsmith" / "fixtures" / "anchor_en_au.wav"
    voice = VoiceRef(anchor_path=str(fixture), anchor_sha="fixture",
                     anchor_transcript=fixture.with_suffix(".txt").read_text(encoding="utf-8").strip())
    a = adapter.MossTTSDAdapter()
    a.load(adapter.MODEL_ID)
    assert adapter.MODEL_ID in a.loaded_models()
    req = DialogueRequest(turns=[DialogueTurn(speaker_key="A", text="Is the scene engine working?"),
                                 DialogueTurn(speaker_key="B", text="It is, and both of us sound clear.")],
                          speakers={"A": voice, "B": voice}, seed=7, out_path=str(tmp_path / "scene.wav"))
    res = a.dialogue(req)
    info = sf.info(res.out_path)
    assert res.segments is None and 2000 < res.duration_ms < 15000
    assert info.samplerate == 24000 and info.frames > 0
    a.unload(None)
    assert a.loaded_models() == []


def test_codec_swap_footprint_counts_parameters() -> None:
    import torch

    codec = torch.nn.Linear(1024, 1024).to(torch.bfloat16)  # 1M params x 2 bytes + bias
    assert adapter.codec_swap_mb(codec) == int((1024 * 1024 + 1024) * 2 / 2**20)
