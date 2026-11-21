"""Maya1 adapter: tag conversion, prompt framing, SNAC unpacking, manifest; GPU design test with Whisper-free checks."""

from __future__ import annotations

from pathlib import Path

import pytest
from maya1_worker import adapter
from podsmith_engine_sdk import DesignRequest
from podsmith_engine_sdk.testing import check_manifest


def test_manifest_is_design_only() -> None:
    a = adapter.Maya1Adapter()
    check_manifest(a)
    caps = a.manifest.capabilities
    assert caps.design and not caps.clone and a.manifest.licence == "Apache-2.0"
    assert a.manifest.models[0].role == "design"


def test_tags_convert_keep_and_drop() -> None:
    text, dropped = adapter.maya_text("Ha! [laugh] Run <scream> now [crying] [cough] <yodel> please")
    assert text == "Ha! <laugh> Run <scream> now <cry> please"
    assert dropped == ["cough", "yodel"]
    assert adapter.maya_text("[laugh harder] no")[0] == "<laugh_harder> no"


def test_description_quotes_cannot_break_the_wrapper() -> None:
    assert '"' not in adapter.safe_description('A voice that says "boo" loudly')


class _Tok:
    def encode(self, s: str, add_special_tokens: bool = False) -> list[int]:
        assert not add_special_tokens
        return [ord(c) for c in s]


def test_prompt_framing_matches_the_model_card() -> None:
    ids = adapter.prompt_ids(_Tok(), "Deep villain", "Hello")
    assert ids[:2] == [adapter.SOH, adapter.BOS]
    assert ids[-4:] == [adapter.TEXT_EOT, adapter.EOH, adapter.SOA, adapter.CODE_START]
    assert "".join(chr(i) for i in ids[2:-4]) == '<description="Deep villain"> Hello'


def test_snac_unpacking() -> None:
    frame = [adapter.CODE_OFFSET + v for v in range(7)]  # slots 0..6
    levels = adapter.snac_levels(frame * 2 + [adapter.CODE_END, adapter.CODE_OFFSET + 99])
    assert levels == [[0, 0], [1, 4, 1, 4], [2, 3, 5, 6, 2, 3, 5, 6]]  # stops at CODE_END
    assert adapter.snac_levels([1, 2, 3]) == [[], [], []]


def test_variation_and_token_budget() -> None:
    assert adapter.design_temperature("balanced") == 0.6  # generation_config.json default
    assert adapter.design_temperature("similar") < 0.6 < adapter.design_temperature("wild")
    assert 400 <= adapter.max_new_tokens("hi") < adapter.max_new_tokens("word " * 60) <= 4096


@pytest.mark.gpu
def test_design_character_voice(tmp_path: Path) -> None:
    import soundfile as sf

    a = adapter.Maya1Adapter()
    a.load(adapter.MODEL_ID)
    res = a.design(DesignRequest(description="Dark villain character, male voice in his 40s, low pitch, gravelly timbre.",
                                 text="You should not have come here. <laugh> Nobody leaves.", n=2, seed=5,
                                 out_dir=str(tmp_path)))
    assert len(res) == 2
    for r in res:
        info = sf.info(r.out_path)
        assert info.samplerate == 24000 and 1.5 < info.frames / info.samplerate < 15
    a.unload(None)
    assert a.loaded_models() == []
