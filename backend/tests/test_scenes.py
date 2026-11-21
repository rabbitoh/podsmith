"""Scene mode (MASTER_PROMPT §8.8, §12 Phase 11): validation, turn alignment, layout, mix and captions."""

from __future__ import annotations

from pathlib import Path

import soundfile as sf
from conftest import Api
from test_flow import design_voice

from podsmith import scenes
from podsmith.audio import timeline as tl

# ---- pure helpers -----------------------------------------------------------------------------------


def _ln(i: str, kind: str = "speech", spk: str | None = "a", text: str = "Hello there my friend") -> dict:
    return {"id": i, "kind": kind, "speaker_id": spk, "text": text}


SPEAKERS = {"a": {"name": "Mia", "voice_id": "v1"}, "b": {"name": "Jack", "voice_id": "v2"},
            "c": {"name": "Priya", "voice_id": None}}


def test_validate_block_accepts_contiguous_speech() -> None:
    ordered = [_ln("1"), _ln("2", spk="b"), _ln("3"), _ln("4", spk="b")]
    assert scenes.validate_block(ordered, ["2", "3", "4"], SPEAKERS) == []
    assert scenes.validate_block(ordered, ["4", "3"], SPEAKERS) == []  # selection order does not matter


def test_validate_block_rejects_bad_blocks() -> None:
    ordered = [_ln("1"), _ln("2", kind="chapter", spk=None), _ln("3", spk="b"), _ln("4", spk="c"), _ln("5")]
    assert "next to each other" in scenes.validate_block(ordered, ["1", "3"], SPEAKERS)[0]
    assert "at least" in scenes.validate_block(ordered, ["1"], SPEAKERS)[0]
    errs = scenes.validate_block(ordered, ["1", "2", "3"], SPEAKERS)
    assert any("spoken lines" in e for e in errs)
    assert any("Priya" in e for e in scenes.validate_block(ordered, ["3", "4"], SPEAKERS))
    six = [_ln(str(i), spk=f"s{i}") for i in range(6)]
    many = {f"s{i}": {"name": f"S{i}", "voice_id": "v"} for i in range(6)}
    assert any("at most 5" in e for e in scenes.validate_block(six, [str(i) for i in range(6)], many))


def test_speaker_keys_in_order_of_appearance() -> None:
    block = [_ln("1", spk="b"), _ln("2", spk="a"), _ln("3", spk="b")]
    assert scenes.speaker_keys(block) == {"b": "S1", "a": "S2"}


def _words(texts: list[str], step: float = 0.3) -> list[dict]:
    out, t = [], 0.0
    for text in texts:
        for w in text.split():
            out.append({"word": w, "start": t, "end": t + step * 0.9})
            t += step
        t += 0.4  # turn gap
    return out


def test_align_turns_follows_word_counts() -> None:
    texts = ["one two three four", "five six", "seven eight nine"]
    words = _words(texts)
    spans = scenes.align_turns(texts, words, 4000)
    assert spans is not None and len(spans) == 3
    assert spans[0][0] == 0 and spans[-1][1] == 4000
    assert spans[1][0] == int(words[4]["start"] * 1000)  # "five" opens turn 2
    assert spans[2][0] == int(words[6]["start"] * 1000)  # "seven" opens turn 3
    assert all(a <= b for a, b in spans) and all(spans[i][1] <= spans[i + 1][0] for i in range(2))


def test_align_turns_tolerates_a_missed_word_and_empty_transcript() -> None:
    texts = ["one two three four", "five six seven eight"]
    words = [w for w in _words(texts) if w["word"] != "two"]
    spans = scenes.align_turns(texts, words, 4000)
    assert spans is not None
    boundary = spans[1][0] / 1000
    assert abs(boundary - next(w["start"] for w in words if w["word"] == "five")) <= 0.35  # within ~one word
    assert scenes.align_turns(texts, [], 4000) is None


def test_estimate_segments_cover_the_scene() -> None:
    spans = scenes.estimate_segments(["short", "a much longer line here"], 6000)
    assert spans[0][0] == 0 and spans[-1][1] == 6000 and spans[0][1] == spans[1][0]
    assert spans[1][1] - spans[1][0] > spans[0][1] - spans[0][0]


def test_layout_places_scene_as_one_block() -> None:
    lines = [tl.LineIn("a", "speech", "s1", "First line.", duration_ms=1000),
             tl.LineIn("sc", "scene", scene=tl.SceneIn("sc", 5000, [
                 tl.SceneSeg("b", "speech", "s2", "Second?", 0, 2000),
                 tl.SceneSeg("c", "speech", "s1", "Third.", 2300, 5000)])),
             tl.LineIn("d", "speech", "s2", "Fourth.", duration_ms=1000)]
    lay = tl.compute(lines, tl.LayoutParams(jitter=False))
    by = {c.line_id: c for c in lay.clips}
    assert len(lay.scenes) == 1 and lay.scenes[0].line_ids == ["b", "c"]
    s0 = lay.scenes[0].start_ms
    assert s0 == 1000 + tl.SPEAKER_CHANGE_MS  # same gap rule as a normal line
    assert (by["b"].start_ms, by["c"].start_ms, by["c"].end_ms) == (s0, s0 + 2300, s0 + 5000)
    assert by["b"].scene_id == "sc" and by["a"].scene_id is None
    assert by["d"].start_ms == s0 + 5000 + tl.SPEAKER_CHANGE_MS  # continues after the scene, from its last speaker
    assert lay.duration_ms == by["d"].end_ms


def test_collapse_replaces_block_with_scene() -> None:
    ins = [tl.LineIn(i, "speech", "s1", f"line {i}") for i in "abcd"]
    ready = [{"id": "sc", "line_ids": ["b", "c"], "duration_ms": 3000,
              "segments": [{"line_id": "b", "start_ms": 0, "end_ms": 1400}, {"line_id": "c", "start_ms": 1500, "end_ms": 3000}]}]
    out = scenes.collapse(ins, ready)
    assert [x.id for x in out] == ["a", "sc", "d"]
    assert out[1].kind == "scene" and out[1].scene is not None and len(out[1].scene.segments) == 2


# ---- end to end with the mock dialogue engine -------------------------------------------------------

SCRIPT = """MIA: Welcome back to the show, it is lovely to have you all here today.
JACK: Thanks Mia, I have been looking forward to this conversation all week long.
MIA: So tell everyone what happened down at the beach last weekend then.
JACK: We paddled out at dawn and the swell was absolutely massive out there.
MIA: That sounds incredible, we will hear the rest of the story after the break.
"""


def _project(api: Api) -> tuple[str, list[dict]]:
    api.put("/settings", {"show_mock_engine": True})
    mia, jack = design_voice(api, "Mia"), design_voice(api, "Jack")
    p = api.post("/projects", {"name": "Scene Test", "type": "dialogue",
                               "speakers": [{"name": "MIA", "voice_id": mia}, {"name": "JACK", "voice_id": jack}]})
    api.post(f"/projects/{p['id']}/import-script/json", {"content": SCRIPT, "commit": True})
    api.post(f"/projects/{p['id']}/render", {})
    api.wait_idle(p["id"])
    return p["id"], api.get(f"/projects/{p['id']}/lines")


def test_scene_render_layout_mix_captions_and_staleness(api: Api) -> None:
    pid, lines = _project(api)
    block = [ln["id"] for ln in lines[1:4]]

    chk = api.post(f"/projects/{pid}/scenes/check", {"line_ids": [lines[0]["id"], lines[2]["id"]]})
    assert not chk["ok"] and "next to each other" in chk["errors"][0]
    assert api.post(f"/projects/{pid}/scenes/check", {"line_ids": block})["ok"]

    res = api.post(f"/projects/{pid}/scenes", {"line_ids": block, "engine": "mock"})
    done = api.wait_job(res["job_id"], timeout=120)
    assert done["status"] == "done", done
    assert done["result"]["segments_source"] == "engine"  # the mock reports per-turn timings
    sc = api.get(f"/projects/{pid}/scenes")["scenes"][0]
    assert sc["valid"] and sc["status"] == "ready" and sc["qa"]["passed"]

    tl_ = api.get(f"/projects/{pid}/timeline")
    assert len(tl_["scenes"]) == 1 and any(t["kind"] == "scene" for t in tl_["tracks"])
    inside = [c for c in tl_["clips"] if c["scene_id"]]
    assert [c["line_id"] for c in inside] == block and all(c["url"] is None for c in inside)
    scene = tl_["scenes"][0]
    assert inside[0]["start_ms"] == scene["start_ms"] and inside[-1]["end_ms"] <= scene["end_ms"]
    after = next(c for c in tl_["clips"] if c["line_id"] == lines[4]["id"])
    assert after["start_ms"] > scene["end_ms"]

    job = api.post(f"/projects/{pid}/export", {"options": {"formats": ["wav"], "stems": True, "subtitles": ["srt"],
                                                           "chapters": False, "transcript": []}})
    exp = api.wait_job(job["job_id"], timeout=180)
    assert exp["status"] == "done", exp
    outs = {o["label"]: o for o in exp["result"]["outputs"]}
    stem, _ = sf.read(outs["Stem — Scene"]["path"])
    sr = sf.info(outs["Stem — Scene"]["path"]).samplerate
    a, b = int(scene["start_ms"] * sr / 1000), int(scene["end_ms"] * sr / 1000)
    assert abs(stem[a:b]).max() > 0.01 and abs(stem[:a]).max() < 1e-4  # scene audio sits exactly in its slot
    srt = Path(outs["SRT"]["path"]).read_text(encoding="utf-8")
    assert "paddled" in srt and "Welcome" in srt

    # editing a line inside the scene makes it stale: the lines fall back to their own takes
    api.patch(f"/projects/{pid}/lines/batch", {"ops": [{"op": "update", "id": block[1], "text": "So what happened?"}]})
    sc2 = api.get(f"/projects/{pid}/scenes")["scenes"][0]
    assert sc2["stale"] and not sc2["valid"]
    assert api.get(f"/projects/{pid}/timeline")["scenes"] == []

    api.delete(f"/scenes/{sc['id']}")
    assert api.get(f"/projects/{pid}/scenes")["scenes"] == []


def test_scene_requires_a_dialogue_engine(api: Api) -> None:
    pid, lines = _project(api)
    api.put("/settings", {"show_mock_engine": False})  # only the mock is dialogue-native in tests
    r = api.raw("POST", f"/projects/{pid}/scenes", json={"line_ids": [ln["id"] for ln in lines[:2]]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "NO_DIALOGUE_ENGINE"
