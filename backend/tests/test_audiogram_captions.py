from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from podsmith.audio import ffmpeg
from podsmith.audio import io as aio
from podsmith.audio.audiogram import build_ass, render_audiogram
from podsmith.audio.captions import TimedWord, build_cues, chapters_ffmetadata, to_srt, to_vtt, words_for_clip


def _words() -> list[TimedWord]:
    text = "G'day and welcome back to the show, today we are talking about the best coffee in Australia."
    return words_for_clip(text, 0, 5000, None, 0, "Mia") + words_for_clip("Sounds great!", 5300, 6500, None, 0, "Jack")


def test_cues_respect_limits() -> None:
    cues = build_cues(_words(), speaker_labels=True)
    assert cues[0].text.startswith("[Mia]")
    for c in cues:
        rows = c.text.replace("[Mia] ", "").replace("[Jack] ", "").split("\n")
        assert len(rows) <= 2 and all(len(r) <= 48 for r in rows)
        assert 1000 <= c.end_ms - c.start_ms <= 7500
    assert all(a.end_ms <= b.start_ms for a, b in zip(cues, cues[1:], strict=False))
    assert to_srt(cues).startswith("1\n00:00:00,000 --> ")
    assert to_vtt(cues).startswith("WEBVTT")


def test_word_timings_from_qa_use_script_spelling() -> None:
    wt = [{"word": "gday", "start": 0.1, "end": 0.4}, {"word": "mate", "start": 0.5, "end": 0.8}]
    words = words_for_clip("G'day mate", 1000, 2000, wt, 0)
    assert [w.word for w in words] == ["G'day", "mate"] and words[0].start_ms == 1100


def test_chapters_metadata_escaping() -> None:
    meta = chapters_ffmetadata([{"title": "Intro; part=1", "start_ms": 0}, {"title": "Two", "start_ms": 5000}], 9000, "Ep")
    assert "title=Intro\\; part\\=1" in meta and "END=9000" in meta


def test_audiogram_renders(tmp_path: Path) -> None:
    t = np.arange(int(48000 * 3)) / 48000
    audio = aio.write(tmp_path / "a.wav", (0.2 * np.sin(2 * np.pi * 220 * t)).astype(np.float32))
    words = words_for_clip("Testing the audiogram export right now.", 0, 3000, None, 0, "Mia")
    ass = build_ass(words, 1080, 1920, "My Show", "#f5a524", 3000)
    assert "\\kf" in ass and "My Show" in ass
    out = render_audiogram(audio, tmp_path / "clip.mp4", words, "My Show", aspect="1x1")
    info = ffmpeg.probe(out)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert v["width"] == 1080 and v["height"] == 1080
    assert abs(float(info["format"]["duration"]) - 3.0) < 0.3


def test_clip_range_validates_and_clamps() -> None:
    import pytest

    from podsmith.errors import PodsmithError
    from podsmith.jobs.handlers.export import clip_range

    assert clip_range([2000, 8000], 10_000) == (2000, 8000)
    assert clip_range([-50, 99_000], 10_000) == (0, 10_000)  # clamped to the episode
    for bad in ([5000, 5500], [8000, 2000], [12_000, 15_000], ["a", 1], [1000]):
        with pytest.raises(PodsmithError):
            clip_range(bad, 10_000)


def test_social_clip_preset_exports_a_ranged_vertical_audiogram(api) -> None:  # noqa: ANN001
    from test_flow import SCRIPT, _make_project

    pid, _ = _make_project(api)
    api.post(f"/projects/{pid}/import-script/json", {"content": SCRIPT, "commit": True})
    api.post(f"/projects/{pid}/render", {})
    api.wait_idle(pid)
    preset = api.get("/settings")["export_presets"]["social_clip"]
    assert preset["audiogram"] == {"aspect": "9x16"} and preset["formats"] == []
    job = api.post(f"/projects/{pid}/export", {"options": {**preset, "range_ms": [1000, 5000]}})
    done = api.wait_job(job["job_id"], timeout=180)
    assert done["status"] == "done", done
    video = next(o for o in done["result"]["outputs"] if o["kind"] == "video")
    info = ffmpeg.probe(video["path"])
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert (v["width"], v["height"]) == (1080, 1920)
    assert abs(float(info["format"]["duration"]) - 4.0) < 0.4  # only the chosen range
    bad = api.raw("POST", f"/projects/{pid}/export", json={"options": {**preset, "range_ms": [5000, 5100]}})
    failed = api.wait_job(bad.json()["job_id"], timeout=60)
    assert failed["status"] == "failed" and "at least 1 second" in (failed.get("error") or "")


def test_new_builtin_presets_reach_existing_data_dirs(api) -> None:  # noqa: ANN001
    from podsmith.db import database, seed

    stored = dict(seed.EXPORT_PRESETS)
    stored.pop("social_clip")
    stored["podcast_mp3"] = {**stored["podcast_mp3"], "mp3_kbps": 128}  # a user edit
    with database.transaction() as conn:
        conn.execute("UPDATE settings SET value_json=? WHERE key='export_presets'", (json.dumps(stored),))
    seed.seed()
    after = seed.get_setting("export_presets")
    assert "social_clip" in after and after["podcast_mp3"]["mp3_kbps"] == 128
