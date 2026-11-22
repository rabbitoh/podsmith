"""Video sequences: segments chained by their hand-off frames, out-of-date tracking, takes, and stitching — against
the fake ComfyUI from test_video (real FFmpeg clips)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from conftest import Api
from test_video import FakeComfy, _png

from podsmith.audio import ffmpeg
from podsmith.video import sequence as sq
from podsmith.video.comfy import ComfyClient


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeComfy:
    f = FakeComfy(tmp_path)
    monkeypatch.setattr(sq, "ComfyClient", lambda url: ComfyClient(url, transport=httpx.MockTransport(f)))
    return f


def _render(api: Api, sid: str, **body: Any) -> dict[str, Any]:
    r = api.post(f"/sequences/{sid}/render", body)
    assert r["job_id"], r
    done = api.wait_job(r["job_id"], timeout=120)
    assert done["status"] == "done", done
    return done["result"]


def _video(path: str) -> dict[str, Any]:
    return next(s for s in ffmpeg.probe(Path(path))["streams"] if s["codec_type"] == "video")


def test_keep_frames_stays_on_the_8_frame_grid() -> None:
    assert sq.keep_frames(5) == 120 and sq.keep_frames(0.1) == 24 and sq.keep_frames(99) == 480
    assert all(sq.keep_frames(d) % 8 == 0 for d in (1, 2.3, 4.9, 7.7, 13.1, 20))


def test_sequence_chains_segments_and_stitches(api: Api, tmp_path: Path, fake: FakeComfy) -> None:
    v = api.post("/sequences", {"name": "Lighthouse", "size": "768x768"})
    sid = v["id"]
    assert len(v["segments"]) == 1 and v["segments"][0]["state"] == "empty"
    r = api.raw("POST", f"/sequences/{sid}/image", files=[("file", ("start.png", _png(tmp_path / "s.png", "navy"), "image/png"))])
    assert r.status_code == 200, r.text
    first = r.json()["segments"][0]
    v = api.put(f"/sequences/{sid}/segments/{first['id']}", {"prompt": "waves crash on the rocks", "duration_s": 2})
    v = api.post(f"/sequences/{sid}/segments", {"prompt": "the camera rises to the lighthouse"})
    second = v["segments"][1]
    assert second["duration_s"] == 2 and second["state"] == "waiting"  # copies the length; needs segment 1 first
    api.put(f"/sequences/{sid}", {"style": "cinematic, golden hour"})

    # a request for segment 2 alone also generates segment 1, which it starts from
    res = _render(api, sid, segment_ids=[second["id"]])
    assert res["rendered"] == 2 and len(fake.prompts) == 2
    g1, g2 = fake.prompts
    assert g1["i2v1"]["inputs"]["bypass"] is False  # starts from the uploaded image
    assert g1["pos"]["inputs"]["text"] == "waves crash on the rocks\n\ncinematic, golden hour"
    assert g1["keep"]["inputs"]["length"] == 48 and g1["empty"]["inputs"]["length"] == 49
    assert g1["last"]["inputs"]["batch_index"] == 48  # the frame after the clip seeds segment 2
    v = api.get(f"/sequences/{sid}")
    s1, s2 = v["segments"]
    assert s1["state"] == s2["state"] == "ready"
    assert s2["start_url"] == s1["last_url"]  # segment 2 starts from segment 1's hand-off frame

    out = api.post(f"/sequences/{sid}/stitch")["result"]
    vid = _video(out["path"])
    assert int(vid["nb_frames"]) == 96 and (vid["width"], vid["height"]) == (768, 768) and out["stale"] == []
    assert not any(s["codec_type"] == "audio" for s in ffmpeg.probe(Path(out["path"]))["streams"])
    assert api.get(f"/sequences/{sid}")["exports"][0]["filename"] == out["filename"]

    # a new take of segment 1 puts segment 2 out of date (its start frame changed)
    _render(api, sid, segment_ids=[s1["id"]], new_seed=True)
    v = api.get(f"/sequences/{sid}")
    s1b, s2b = v["segments"]
    assert s1b["state"] == "ready" and len(s1b["takes"]) == 2 and s1b["seed"] != s1["seed"]
    assert s2b["state"] == "stale" and s2b["start_url"] != s2["start_url"]
    stale = api.post(f"/sequences/{sid}/stitch")["result"]  # allowed, but reported
    assert stale["stale"] == [2]

    res = _render(api, sid)  # "generate everything out of date" -> just segment 2
    assert res == {"rendered": 1, "reused": 0, "segments": 1}
    assert api.get(f"/sequences/{sid}")["segments"][1]["state"] == "ready"

    # back to segment 1's first take: segment 2's first take matches again and is reused, not regenerated
    api.post(f"/sequences/{sid}/segments/{s1['id']}/takes/{s1b['takes'][0]['id']}/select")
    v = api.get(f"/sequences/{sid}")
    assert v["segments"][0]["state"] == "ready" and v["segments"][1]["state"] == "stale"
    n = len(fake.prompts)
    assert _render(api, sid) == {"rendered": 0, "reused": 1, "segments": 1} and len(fake.prompts) == n
    assert api.get(f"/sequences/{sid}")["segments"][1]["take_id"] == s2["take_id"]

    # a soundtrack is trimmed/padded to exactly the picture length
    tone = tmp_path / "tone.wav"
    ffmpeg.run(["-f", "lavfi", "-i", "sine=frequency=440:duration=10", str(tone)])
    r = api.raw("POST", f"/sequences/{sid}/soundtrack", files=[("file", ("my song.wav", tone.read_bytes(), "audio/wav"))])
    assert r.status_code == 200 and r.json()["soundtrack"]["name"] == "my song.wav"
    out = api.post(f"/sequences/{sid}/stitch")["result"]
    a = next(s for s in ffmpeg.probe(Path(out["path"]))["streams"] if s["codec_type"] == "audio")
    assert abs(float(a["duration"]) - 96 / 24) < 0.05

    # a different size invalidates everything, and old-size clips can't be stream-copied together
    v = api.put(f"/sequences/{sid}", {"size": "1280x704"})
    assert all(s["state"] == "stale" for s in v["segments"])
    r = api.raw("POST", f"/sequences/{sid}/stitch")
    assert r.status_code == 400 and "different size" in r.text

    folder = Path(out["path"]).parents[1]
    api.delete(f"/sequences/{sid}")
    assert not folder.exists() and all(s["id"] != sid for s in api.get("/sequences"))


def test_text_only_start_and_validation(api: Api, fake: FakeComfy) -> None:
    v = api.post("/sequences", {"name": "No image"})
    sid, seg = v["id"], v["segments"][0]["id"]
    r = api.raw("POST", f"/sequences/{sid}/render", json={})
    assert r.status_code == 400 and "Write a prompt" in r.text  # nothing to generate from
    api.put(f"/sequences/{sid}/segments/{seg}", {"prompt": "fog rolls over a forest", "duration_s": 1})
    _render(api, sid)
    assert fake.prompts[0]["i2v1"]["inputs"]["bypass"] is True  # no image: text-to-video
    assert api.post(f"/sequences/{sid}/render", {})["nothing_to_do"] is True

    # deleting the middle segment re-links the chain: the third now starts from the first's frame
    api.post(f"/sequences/{sid}/segments", {"prompt": "b"})
    v = api.post(f"/sequences/{sid}/segments", {"prompt": "c"})
    _render(api, sid)
    a, b, c = api.get(f"/sequences/{sid}")["segments"]
    v = api.delete(f"/sequences/{sid}/segments/{b['id']}")
    assert [s["id"] for s in v["segments"]] == [a["id"], c["id"]]
    assert v["segments"][1]["state"] == "stale" and v["segments"][1]["start_url"] == a["last_url"]

    # inserting after the first puts the new one in the middle
    v = api.post(f"/sequences/{sid}/segments", {"after_id": a["id"], "prompt": "middle"})
    assert [s["prompt"] for s in v["segments"]] == ["fog rolls over a forest", "middle", "c"]
    assert api.get("/sequences")[0]["segments"] == 3


def test_failed_segment_records_the_error(api: Api, fake: FakeComfy, monkeypatch: pytest.MonkeyPatch) -> None:
    v = api.post("/sequences", {"name": "Broken"})
    sid, seg = v["id"], v["segments"][0]["id"]
    api.put(f"/sequences/{sid}/segments/{seg}", {"prompt": "a storm"})
    orig = fake.__call__

    def broken(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/prompt":
            return httpx.Response(400, json={"error": {"message": "Prompt outputs failed validation"}, "node_errors": {}})
        return orig(req)

    monkeypatch.setattr(sq, "ComfyClient", lambda url: ComfyClient(url, transport=httpx.MockTransport(broken)))
    job = api.wait_job(api.post(f"/sequences/{sid}/render", {})["job_id"])
    assert job["status"] == "failed"
    s = api.get(f"/sequences/{sid}")["segments"][0]
    assert s["state"] == "empty" and "rejected" in s["error"]


def test_speed_estimate_ignores_comfyui_cold_start(api: Api) -> None:
    """Real timings (RTX 4080 SUPER, 2026-11-22): 641 s for the first 5 s segment after ComfyUI opened (model load),
    then 111 s and 80 s warm."""
    from podsmith.db import seed
    from podsmith.video import render

    seed.put_settings({"video": {"sec_per_s": 20.0}})
    assert render.job_rate([(641, 5), (111, 5), (80, 5)]) == pytest.approx(19.1)  # first segment left out
    assert render.eta_rate([(641, 5)]) == 20.0  # no warm measurement yet: the stored speed
    render.remember_speed([(641, 5), (111, 5), (80, 5)])
    assert seed.get_setting("video")["sec_per_s"] == pytest.approx(19.55)
    render.remember_speed([(641, 5)])  # one cold segment on its own counts as at most twice as slow
    assert seed.get_setting("video")["sec_per_s"] == pytest.approx(29.33, abs=0.01)
