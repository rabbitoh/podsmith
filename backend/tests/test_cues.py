"""Inline delivery cues: [slower, deliberate], [very excited], [pause] — parsing, splitting, rendering."""

from __future__ import annotations

import json
from pathlib import Path

from conftest import Api
from podsmith_engine_sdk.protocol import Capabilities
from test_flow import _make_project

from podsmith.audio.qa import spoken_text
from podsmith.engines.tags import find_tags, map_tags
from podsmith.jobs.handlers.synthesize import join_pieces, plan_chunks
from podsmith.script import format as fmt
from podsmith.script.cues import has_cues, parse_cue, segments, strip_cues


def test_parse_cue_words() -> None:
    assert parse_cue("slower, deliberate").patch == {"speed": 0.88, "direction": "deliberate"}
    assert parse_cue("deliberate").patch == {"speed": 0.92, "direction": "deliberate"}  # implies a pace on its own
    assert parse_cue("very excited").patch == {"emotion": "excited", "intensity": 0.85}
    assert parse_cue("slightly sad and slower").patch == {"emotion": "sad", "intensity": 0.3, "speed": 0.88}
    assert parse_cue("whispering").patch == {"emotion": "whisper", "intensity": 0.6}
    assert parse_cue("furious").patch["intensity"] == 0.95
    assert parse_cue("speed 1.2").patch == {"speed": 1.2}
    assert parse_cue("leaning in, conspiratorial").patch == {"direction": "leaning in, conspiratorial"}
    assert parse_cue("long pause").pause_ms == 1200 and parse_cue("pause 1.5s").pause_ms == 1500
    assert parse_cue("beat, warmly").pause_ms == 400 and parse_cue("beat, warmly").patch["emotion"] == "warm"


def test_tags_are_not_cues() -> None:
    text = "Well [laugh] that was [slower, deliberate] quite something [whisper]really[/whisper]."
    assert has_cues(text) and not has_cues("Plain [laugh] line [sigh]")
    assert strip_cues(text) == "Well [laugh] that was quite something [whisper]really[/whisper]."
    assert find_tags(text) == ["laugh", "whisper"] and find_tags("[slow] hi") == []
    assert spoken_text(text) == "Well that was quite something really ."
    engine_text, dropped = map_tags("[slower] Hello [laugh] there", {})
    assert engine_text == "Hello there" and dropped == ["laugh"]  # the cue is never spoken or reported as a tag


def test_segments_follow_the_cues() -> None:
    segs = segments("[slower, deliberate] Take your time. [pause] Think it over. [excited] Then go for it!")
    assert [(s.text, s.patch, s.pause_before_ms) for s in segs] == [
        ("Take your time.", {"speed": 0.88, "direction": "deliberate"}, 0),
        ("Think it over.", {"speed": 0.88, "direction": "deliberate"}, 500),  # a pause keeps the delivery
        ("Then go for it!", {"emotion": "excited", "intensity": 0.6}, 0),  # a new cue replaces the old one
    ]
    assert [s.text for s in segments("No cues here [laugh].")] == ["No cues here [laugh]."]
    assert segments("Ends with a cue [pause]")[-1].text == "Ends with a cue"


def test_plan_chunks_mixes_line_modifiers_and_cues() -> None:
    caps = Capabilities(clone=True, speed_native=False, max_chars=400)
    plans, warnings, first, speed = plan_chunks("[slower] One two three. [pause] [faster] Four five six.",
                                                {"emotion": "calm"}, None, caps, "Test")
    assert [(p.text, p.post_speed, p.pause_before_ms, p.delivery.emotion) for p in plans] == [
        ("One two three.", 0.88, 0, "calm"), ("Four five six.", 1.12, 500, "calm")]
    assert first.speed == 0.88 and abs(speed - 1.0) < 0.01
    assert any("emotion or direction" in w for w in warnings)  # this engine can't do emotion


def test_join_pieces_inserts_pauses() -> None:
    import numpy as np

    a, b = np.ones(4800, np.float32), np.ones(4800, np.float32)
    assert len(join_pieces([(a, 0), (b, 500)])) == 4800 + 24000 + 4800
    assert len(join_pieces([(a, 0), (b, 0)])) < 9600  # crossfaded


def test_cues_survive_import_export_round_trip() -> None:
    script = "MIA (calm): [slower, deliberate] Take your time. [pause] Then decide.\n"
    res = fmt.parse(script)
    assert fmt.serialize(res.elements) == script


def test_render_with_cues_says_only_the_words(api: Api) -> None:
    pid, _ = _make_project(api)
    api.post(f"/projects/{pid}/import-script/json", {"content": "MIA: [slower, deliberate] Take your time. [long pause] "
                                                                  "[very excited] Then go for it!", "commit": True})
    api.post(f"/projects/{pid}/render", {})
    api.wait_idle(pid)
    line = api.get(f"/projects/{pid}/lines")[0]
    assert line["status"] == "ready", line
    take = line["take"]
    assert take["qa"]["passed"], take["qa"]  # QA compared the words, not the cues
    from podsmith import projects

    path = Path(projects.get_take(take["id"])["path"])
    spoken = json.loads(Path(str(path) + ".mock.json").read_text(encoding="utf-8"))["text"]
    assert "[" not in spoken and "Take your time." in spoken and "Then go for it!" in spoken

    # the same words without cues: the cued take is longer by about the long pause (1.2 s) and the slower pace
    api.post(f"/projects/{pid}/import-script/json", {"content": "MIA: Take your time. Then go for it!", "commit": True})
    api.post(f"/projects/{pid}/render", {})
    api.wait_idle(pid)
    plain = next(ln for ln in api.get(f"/projects/{pid}/lines") if ln["id"] != line["id"])
    assert take["duration_ms"] - plain["take"]["duration_ms"] > 1000


def test_bracketed_lines_become_cues_not_speech() -> None:
    """Whole lines in brackets used to import as speech with nothing to say, and every render of them failed."""
    res = fmt.parse("HOST: Welcome back.\n"
                    "[CUE: MUSIC – shift to warmer, slightly more driving bed]\n"
                    "[CUE: PAUSE – 3 seconds]\n"
                    "[SFX: soft ambient transition]\n"
                    "[pause]\n"
                    "[long pause]\n"
                    "[Host leans into the microphone]\n"
                    "[laugh]\n"
                    "HOST: And we're back.\n")
    assert [(e.kind, e.cue) for e in res.elements] == [
        ("speech", None),
        ("music_cue", {"asset": "shift to warmer, slightly more driving bed"}),
        ("pause", {"ms": 3000}),
        ("sfx_cue", {"asset": "soft ambient transition"}),
        ("pause", {"ms": 500}),
        ("pause", {"ms": 1200}),
        ("speech", None),  # [laugh] is a sound the host makes: still theirs to say
        ("speech", None),
    ]
    assert res.elements[-2].speaker == "HOST" and res.elements[-2].text == "[laugh]"
    assert any("stage direction" in w.message for w in res.warnings)
    assert any("music cue" in w.message for w in res.warnings)


def test_text_files_in_other_encodings_import_cleanly() -> None:
    from podsmith.script.importers import to_text

    line = "MIA: It’s “fine” – really.\n"
    for enc in ("utf-8", "utf-8-sig", "cp1252", "utf-16"):
        assert to_text("script.txt", line.encode(enc)) == line, enc


def test_plan_chunks_refuses_text_with_nothing_to_say() -> None:
    import pytest

    from podsmith.errors import PodsmithError

    caps = Capabilities(clone=True, max_chars=400)
    with pytest.raises(PodsmithError) as e:
        plan_chunks("[slower, deliberate] [laugh]", None, None, caps, "Test")  # no laugh tag on this engine
    assert e.value.code == "NOTHING_TO_SAY"


def test_rendering_a_line_of_only_directions_fails_clearly(api: Api) -> None:
    pid, _ = _make_project(api)
    api.post(f"/projects/{pid}/import-script/json", {"content": "MIA: [CUE: MUSIC – warmer bed]", "commit": True})
    api.post(f"/projects/{pid}/render", {})
    api.wait_idle(pid)
    line = api.get(f"/projects/{pid}/lines")[0]
    assert line["status"] == "error"
    failed = api.get(f"/jobs?status=failed&project_id={pid}")
    assert failed and json.loads(failed[0]["error"])["code"] == "NOTHING_TO_SAY", failed
