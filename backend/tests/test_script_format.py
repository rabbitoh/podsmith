from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from podsmith.script.format import Element, parse, serialize


def test_parse_examples() -> None:
    text = """# Chapter: Cold open
{music: intro-theme fade=2s duck=off}
{sfx: door-creak}
{pause: 1.5s}
MIA: G'day and welcome back to the show.
JACK (excited, 0.8): No way, you actually did it? [laugh]
JACK (over -300ms): Hang on—
MIA (bc): yeah
MIA (bc @0.3): mm-hm
MIA (gap 800ms): So… where do we start?
and this continues Mia's thought
"""
    res = parse(text)
    kinds = [e.kind for e in res.elements]
    assert kinds == ["chapter", "music_cue", "sfx_cue", "pause", "speech", "speech", "speech", "backchannel",
                     "backchannel", "speech", "speech"]
    ch, music, _sfx, pause, mia, jack, over, bc, bc2, gap, cont = res.elements
    assert ch.text == "Cold open"
    assert music.cue == {"asset": "intro-theme", "fade_ms": 2000, "duck": False}
    assert pause.cue == {"ms": 1500}
    assert mia.speaker == "MIA" and mia.text.startswith("G'day")
    assert jack.delivery == {"emotion": "excited", "intensity": 0.8}
    assert jack.text.endswith("[laugh]")
    assert over.gap_ms == -300
    assert bc.anchor_ratio == 0.6 and bc2.anchor_ratio == 0.3
    assert gap.gap_ms == 800
    assert cont.speaker == "MIA"
    assert res.speakers == ["MIA", "JACK"]
    assert not res.warnings


def test_plain_scripts_and_urls() -> None:
    res = parse("Welcome everyone.\nHOST: Visit https://example.com today\nGUEST: Thanks!")
    assert res.elements[0].speaker == "Narrator"
    assert res.elements[1].text == "Visit https://example.com today"
    url_line = parse("https://example.com is great").elements[0]
    assert url_line.speaker == "Narrator"


def test_unknown_mod_becomes_direction_with_warning() -> None:
    res = parse('BOB (mumbling): what')
    assert res.elements[0].delivery["direction"] == "mumbling"
    assert res.warnings and res.warnings[0].line == 1


def test_direction_and_speed() -> None:
    el = parse('ANA (calm, speed=1.1, "leaning in, conspiratorial"): Listen.').elements[0]
    assert el.delivery == {"emotion": "calm", "speed": 1.1, "direction": "leaning in, conspiratorial"}


# ---- property-based round trip ------------------------------------------------------------------

names = st.from_regex(r"[A-Z][a-z]{1,8}", fullmatch=True)
words = st.from_regex(r"[A-Za-z][A-Za-z ,.'!?]{0,60}[A-Za-z.!?]", fullmatch=True)
emotions = st.sampled_from(["neutral", "happy", "excited", "sad", "calm", "sarcastic", "whisper"])


@st.composite
def speech(draw: st.DrawFn) -> Element:
    delivery: dict = {}
    e = draw(emotions)
    if e != "neutral":
        delivery["emotion"] = e
        if draw(st.booleans()):
            delivery["intensity"] = draw(st.sampled_from([0.2, 0.3, 0.8, 0.9, 1.0]))
    if draw(st.booleans()):
        delivery["speed"] = draw(st.sampled_from([0.8, 0.9, 1.1, 1.25]))
    if draw(st.booleans()):
        delivery["direction"] = draw(st.from_regex(r"[a-z]{3,10}( [a-z]{2,8})?", fullmatch=True))
    kind = draw(st.sampled_from(["speech", "speech", "backchannel"]))
    gap = draw(st.one_of(st.none(), st.sampled_from([-400, -150, 250, 800])))
    ratio = draw(st.sampled_from([0.6, 0.3, 0.75])) if kind == "backchannel" else None
    return Element(kind=kind, speaker=draw(names), text=draw(words), delivery=delivery, gap_ms=gap, anchor_ratio=ratio)


@st.composite
def other(draw: st.DrawFn) -> Element:
    kind = draw(st.sampled_from(["chapter", "pause", "music_cue", "sfx_cue"]))
    if kind == "chapter":
        return Element(kind="chapter", text=draw(st.from_regex(r"[A-Z][a-z ]{2,20}[a-z]", fullmatch=True)))
    if kind == "pause":
        return Element(kind="pause", cue={"ms": draw(st.sampled_from([500, 1000, 1500, 2250]))})
    cue: dict = {"asset": draw(st.from_regex(r"[a-z][a-z0-9\-]{1,15}", fullmatch=True))}
    if draw(st.booleans()):
        cue["fade_ms"] = draw(st.sampled_from([500, 2000]))
    if draw(st.booleans()):
        cue["duck"] = False
    return Element(kind=kind, cue=cue)


@settings(max_examples=150, deadline=None)
@given(st.lists(st.one_of(speech(), other()), min_size=1, max_size=25))
def test_roundtrip(elements: list[Element]) -> None:
    text = serialize(elements)
    parsed = parse(text)
    assert not parsed.warnings, parsed.warnings
    assert parsed.elements == elements
    assert serialize(parsed.elements) == text
