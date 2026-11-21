from __future__ import annotations

import numpy as np
from podsmith_engine_sdk.protocol import Capabilities

from podsmith.audio.qa import QaThresholds, evaluate, normalize_words, number_to_words, wer
from podsmith.engines.delivery import instruct_text, normalize, split_speed
from podsmith.engines.tags import find_tags, map_tags


def test_number_words() -> None:
    assert number_to_words(42) == "forty two"
    assert number_to_words(2026) == "two thousand and twenty six"
    assert normalize_words("It's 50% off, $20!") == ["it's", "fifty", "percent", "off", "twenty", "dollars"]


def test_wer() -> None:
    assert wer("the quick brown fox", "the quick brown fox") == 0
    assert wer("the quick brown fox", "the quick fox") == 0.25
    assert wer("Hello [laugh] there", "hello there") == 0


def _tone(seconds: float, sr: int = 48000) -> np.ndarray:
    t = np.arange(int(seconds * sr)) / sr
    return (0.3 * np.sin(2 * np.pi * 200 * t)).astype(np.float32)


def test_qa_pass_and_fail() -> None:
    text = "This is a perfectly normal sentence for testing purposes."
    ok = evaluate(text, _tone(3.5), 48000, transcript=text)
    assert ok.passed, ok.reasons
    truncated = evaluate(text, _tone(0.6), 48000, transcript="this is")
    assert not truncated.passed and any("WER" in r for r in truncated.reasons)
    assert any("fast" in r or "duration" in r for r in truncated.reasons)
    clipped = _tone(3.5) * 10
    assert not evaluate(text, np.clip(clipped, -1, 1), 48000, transcript=text).passed


def test_qa_without_transcript_skips_wer() -> None:
    rep = evaluate("Short and sweet line here.", _tone(1.8), 48000, transcript=None, th=QaThresholds())
    assert "wer" in rep.skipped


def test_tag_mapping() -> None:
    native = {"laugh": "[laugh]", "sigh": "<sigh>"}
    out, dropped = map_tags("Ha [laugh] oh [sigh] well [cough] ok", native)
    assert out == "Ha [laugh] oh <sigh> well ok"
    assert dropped == ["cough"]
    assert find_tags("a [laugh] b [/whisper] [Sigh]") == ["laugh", "sigh"]
    out2, _ = map_tags("[whisper]secret[/whisper] stuff", {})
    assert out2 == "secret stuff"


def test_delivery_normalize_and_instruct() -> None:
    d = normalize({"emotion": "excited", "intensity": 0.9, "speed": 3, "direction": "leaning in"})
    assert d.speed == 1.6 and d.emotion == "excited"
    assert instruct_text(d) == "Speak in a very excited tone. leaning in."
    assert instruct_text(normalize({})) is None
    assert normalize({"emotion": "bogus"}).emotion == "neutral"
    d2, post = split_speed(normalize({"speed": 1.2}), Capabilities(speed_native=False))
    assert d2.speed == 1.0 and post == 1.2
    d3, post3 = split_speed(normalize({"speed": 1.2}), Capabilities(speed_native=True))
    assert d3.speed == 1.2 and post3 == 1.0
