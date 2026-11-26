"""Video sequences: segments chained by their hand-off frames, out-of-date tracking, takes, and stitching — against
the fake ComfyUI from test_video (real FFmpeg clips)."""

from __future__ import annotations

import subprocess
from array import array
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
    assert sq.keep_frames(5) == 120 and sq.keep_frames(0.1) == 24 and sq.keep_frames(99) == 1440
    assert all(sq.keep_frames(d) % 8 == 0 for d in (1, 2.3, 4.9, 7.7, 13.1, 20))


def test_long_segments_split_into_even_parts() -> None:
    assert sq.split_keep(120, 240) == [120]
    assert sq.split_keep(240, 96) == [80, 80, 80]
    assert sq.split_keep(1440, 240) == [240] * 6
    assert sq.split_keep(264, 240) == [136, 128]  # never a stub at the end
    assert all(sum(sq.split_keep(k, m)) == k and max(sq.split_keep(k, m)) <= m
               for k in range(8, 1448, 8) for m in (96, 192, 240, 480))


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
    assert "img1" not in g1 and "saveaudio" not in g1 and "mask" in g1  # one start image, silent audio kept
    # segment 2 continues from segment 1's last 8 frames + hand-off frame, and drops those 8 again
    assert "img8" in g2 and "img9" not in g2 and g2["pre"]["inputs"]["image"] == ["batch8", 0]
    assert g2["empty"]["inputs"]["length"] == 8 + 48 + 1 and g2["keep"]["inputs"]["batch_index"] == 8
    assert {f"podsmith_video_ctx_{k}.png" for k in range(1, 9)} <= set(fake.uploads)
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


def _pixel(path: str | Path, frame: int) -> tuple[int, ...]:
    raw = subprocess.run([ffmpeg._exe("ffmpeg"), "-v", "error", "-i", str(path), "-vf",  # noqa: SLF001
                          f"select=eq(n\\,{frame}),scale=1:1", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24",
                          "-"], capture_output=True, check=True).stdout
    return tuple(raw[:3])


def _tone(path: str | Path, at_s: float) -> float:
    """Frequency of a sine around ``at_s`` (zero crossings in 0.2 s)."""
    raw = subprocess.run([ffmpeg._exe("ffmpeg"), "-v", "error", "-ss", f"{at_s}", "-t", "0.2", "-i", str(path),  # noqa: SLF001
                          "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"], capture_output=True, check=True).stdout
    s = array("h", raw)
    return sum(1 for a, b in zip(s, s[1:], strict=False) if (a < 0) != (b < 0)) / 2 / 0.2


def _audio_s(path: str | Path) -> float:
    return float(next(s for s in ffmpeg.probe(Path(path))["streams"] if s["codec_type"] == "audio")["duration"])


def test_generated_sound_seed_lock_and_soundtrack_mix(api: Api, tmp_path: Path, fake: FakeComfy) -> None:
    v = api.post("/sequences", {"name": "Market", "size": "768x768"})
    sid, s1 = v["id"], v["segments"][0]["id"]
    api.put(f"/sequences/{sid}/segments/{s1}", {"prompt": "a busy market", "duration_s": 2})
    v = api.put(f"/sequences/{sid}", {"sound": "generate"})
    assert v["settings"]["sound"] == "generate"
    s2 = api.post(f"/sequences/{sid}/segments", {"prompt": "a vendor shouts"})["segments"][1]["id"]
    _render(api, sid)
    g1, g2 = fake.prompts
    assert "saveaudio" in g1 and "aud" not in g1  # LTX makes the sound
    a, b = api.get(f"/sequences/{sid}")["segments"]
    # each take's clip carries its own sound (the kept frames only), for its player
    clip2 = Path(sq.get_segment(s2)["clip_path"])
    assert abs(_audio_s(clip2) - 2.0) < 0.05 and abs(_tone(clip2, 1.0) - 400) < 20

    out = api.post(f"/sequences/{sid}/stitch")["result"]
    assert out["frames"] == 96 and abs(_audio_s(out["path"]) - 4.0) < 0.05
    # segment 1's tone, then segment 2's: its lead-in sound crossfades under the end of segment 1
    assert abs(_tone(out["path"], 0.8) - 300) < 20 and abs(_tone(out["path"], 3.0) - 400) < 20

    # lock the seed: it starts from segment 1's, so only segment 2 goes out of date
    v = api.put(f"/sequences/{sid}", {"seed_lock": True})
    assert v["settings"]["seed"] == a["seed"] and [s["state"] for s in v["segments"]] == ["ready", "stale"]
    assert v["segments"][1]["seed"] == a["seed"]
    r = api.raw("POST", f"/sequences/{sid}/render", json={"segment_ids": [s1], "new_seed": True})
    assert r.status_code == 400 and "locked" in r.text
    _render(api, sid)
    assert fake.prompts[-1]["n1"]["inputs"]["noise_seed"] == a["seed"] and len(fake.prompts) == 3
    v = api.put(f"/sequences/{sid}", {"new_seed": True})
    assert all(s["state"] == "stale" for s in v["segments"])
    v = api.put(f"/sequences/{sid}", {"seed_lock": False})
    # unlocked, each segment has the seed of its selected take again (here the locked one), so nothing goes stale
    assert [s["state"] for s in v["segments"]] == ["ready", "ready"] and b["seed"] != a["seed"]
    assert [s["seed"] for s in v["segments"]] == [a["seed"], a["seed"]]

    # a soundtrack mixes under the generated sound, or replaces it
    tone = tmp_path / "music.wav"
    ffmpeg.run(["-f", "lavfi", "-i", "sine=frequency=1000:duration=10", str(tone)])
    api.raw("POST", f"/sequences/{sid}/soundtrack", files=[("file", ("music.wav", tone.read_bytes(), "audio/wav"))])
    api.put(f"/sequences/{sid}", {"soundtrack_mix": "replace"})
    out = api.post(f"/sequences/{sid}/stitch")["result"]
    assert abs(_tone(out["path"], 0.8) - 1000) < 30 and abs(_audio_s(out["path"]) - 4.0) < 0.05
    api.put(f"/sequences/{sid}", {"soundtrack_mix": "quiet"})
    out = api.post(f"/sequences/{sid}/stitch")["result"]
    assert abs(_tone(out["path"], 0.8) - 300) < 40  # the generated sound stays on top
    assert api.raw("PUT", f"/sequences/{sid}", json={"sound": "loud"}).status_code == 422

    # back to silent: every take was made with sound, so all are out of date
    v = api.put(f"/sequences/{sid}", {"sound": "silent"})
    assert all(s["state"] == "stale" for s in v["segments"])


def test_long_segment_is_made_in_parts_and_joined(api: Api, tmp_path: Path, fake: FakeComfy) -> None:
    v = api.post("/sequences", {"name": "Long", "size": "768x768"})
    sid, s1 = v["id"], v["segments"][0]["id"]
    v = api.put(f"/sequences/{sid}", {"sound": "generate", "part_s": 4})
    assert v["settings"]["part_s"] == 4
    v = api.put(f"/sequences/{sid}/segments/{s1}", {"prompt": "a long slow pan along the coast", "duration_s": 10})
    assert v["segments"][0]["parts"] == 3 and v["segments"][0]["seconds"] == 10
    res = _render(api, sid)
    assert res["rendered"] == 1 and len(fake.prompts) == 3  # 10 s in three parts of 80 frames
    g1, g2, g3 = fake.prompts
    assert "img8" not in g1 and "img8" in g2 and "img8" in g3  # parts 2 and 3 continue from the part before
    assert [g["keep"]["inputs"]["batch_index"] for g in fake.prompts] == [0, 8, 8]
    assert [g["empty"]["inputs"]["length"] for g in fake.prompts] == [81, 89, 89]
    seg = sq.get_segment(s1)
    take = sq.selected_take(seg)
    assert take["keep"] == 240 and take["skip"] == 0
    clip = Path(seg["clip_path"])
    assert int(_video(str(clip))["nb_frames"]) == 240 and abs(_audio_s(clip) - 10.0) < 0.05
    # each part's picture and sound, in order (green, blue, white; 300, 400, 500 Hz)
    assert _pixel(clip, 40)[1] > 100 and _pixel(clip, 120)[2] > 200 and min(_pixel(clip, 200)) > 200
    assert abs(_tone(clip, 1.5) - 300) < 20 and abs(_tone(clip, 5.0) - 400) < 20 and abs(_tone(clip, 8.5) - 500) < 20
    assert sorted(f.suffix for f in clip.parent.iterdir()) == [".flac", ".mp4", ".png"]  # the parts are cleaned up

    # a different part length would make it differently: out of date, and back again
    v = api.put(f"/sequences/{sid}", {"part_s": 20})
    assert v["segments"][0]["parts"] == 1 and v["segments"][0]["state"] == "stale"
    v = api.put(f"/sequences/{sid}", {"part_s": 4})
    assert v["segments"][0]["state"] == "ready"
    assert api.put(f"/sequences/{sid}", {"part_s": 99})["settings"]["part_s"] == 30

    # a segment continuing from the long one starts from its joined clip's last frames
    api.put(f"/sequences/{sid}", {"part_s": 4})
    api.post(f"/sequences/{sid}/segments", {"prompt": "the coast turns to cliffs", "duration_s": 2})
    _render(api, sid)
    assert len(fake.prompts) == 4 and "img8" in fake.prompts[3]
    out = api.post(f"/sequences/{sid}/stitch")["result"]
    assert out["frames"] == 288 and abs(_audio_s(out["path"]) - 12.0) < 0.05
    assert abs(_tone(out["path"], 11.0) - 600) < 20


def test_new_shot_from_an_image_with_a_transition(api: Api, tmp_path: Path, fake: FakeComfy) -> None:
    v = api.post("/sequences", {"name": "Two places", "size": "768x768"})
    sid, s1 = v["id"], v["segments"][0]["id"]
    api.raw("POST", f"/sequences/{sid}/image", files=[("file", ("a.png", _png(tmp_path / "a.png", "navy"), "image/png"))])
    api.put(f"/sequences/{sid}/segments/{s1}", {"prompt": "a lighthouse at dusk", "duration_s": 2})
    v = api.post(f"/sequences/{sid}/segments", {"prompt": "a harbour at night", "start": "new", "transition": "fadeblack"})
    seg2 = v["segments"][1]
    # a new shot doesn't wait for the segment before
    assert seg2["start"] == "new" and seg2["state"] == "empty" and seg2["transition"] == "fadeblack"
    r = api.raw("POST", f"/sequences/{sid}/segments/{seg2['id']}/image",
                files=[("file", ("b.png", _png(tmp_path / "b.png", "orange"), "image/png"))])
    seg2 = r.json()["segments"][1]
    assert seg2["image_url"] and seg2["start_url"] == seg2["image_url"]
    v = api.put(f"/sequences/{sid}/segments/{seg2['id']}", {"transition_s": 0.5})
    assert v["total_s"] == pytest.approx((48 + 48 - 12) / 24)  # the transition overlaps the two clips

    _render(api, sid, segment_ids=[seg2["id"]])  # on its own: segment 1 isn't needed
    assert len(fake.prompts) == 1
    g = fake.prompts[0]
    assert g["i2v1"]["inputs"]["bypass"] is False and "img1" not in g and g["keep"]["inputs"]["batch_index"] == 0
    _render(api, sid)
    first_take = api.get(f"/sequences/{sid}")["segments"][1]["take_id"]
    _render(api, sid, segment_ids=[s1], new_seed=True)  # a new take of segment 1 doesn't touch the new shot
    v = api.get(f"/sequences/{sid}")
    assert [s["state"] for s in v["segments"]] == ["ready", "ready"] and v["segments"][1]["take_id"] == first_take

    api.put(f"/sequences/{sid}", {"fade_in_s": 0.5, "fade_out_s": 0.5})
    out = api.post(f"/sequences/{sid}/stitch")["result"]
    assert out["frames"] == 84 and int(_video(out["path"])["nb_frames"]) == 84
    assert sum(_pixel(out["path"], 0)) < 30  # fades in from black
    assert sum(_pixel(out["path"], 41)) < 60  # the middle of the fade through black
    assert sum(_pixel(out["path"], 24)) > 100 and sum(_pixel(out["path"], 60)) > 100

    # a new shot without an image is made from its prompt alone; a cut needs no re-encode
    api.delete(f"/sequences/{sid}/segments/{seg2['id']}/image")
    v = api.put(f"/sequences/{sid}/segments/{seg2['id']}", {"transition": "cut"})
    assert v["segments"][1]["state"] == "stale" and v["segments"][1]["start_url"] is None
    _render(api, sid)
    assert fake.prompts[-1]["i2v1"]["inputs"]["bypass"] is True
    api.put(f"/sequences/{sid}", {"fade_in_s": 0, "fade_out_s": 0})
    assert api.post(f"/sequences/{sid}/stitch")["result"]["frames"] == 96

    # switching back to continuing makes it depend on segment 1 again
    v = api.put(f"/sequences/{sid}/segments/{seg2['id']}", {"start": "continue"})
    assert v["segments"][1]["start"] == "continue" and v["segments"][1]["state"] == "stale"
    assert api.raw("PUT", f"/sequences/{sid}/segments/{seg2['id']}", json={"transition": "spin"}).status_code == 422


def _clip(path: Path, seconds: float = 2.0, size: str = "640x360", rate: int = 30, tone: int | None = 700) -> bytes:
    """A test video of your own: a different size and frame rate from the sequence, with a tone (or no sound)."""
    args = ["-f", "lavfi", "-i", f"testsrc=size={size}:rate={rate}:duration={seconds}"]
    if tone:
        args += ["-f", "lavfi", "-i", f"sine=frequency={tone}:duration={seconds}", "-c:a", "aac"]
    ffmpeg.run([*args, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-shortest", str(path)])
    return path.read_bytes()


def _upload_clip(api: Api, sid: str, seg_id: str, name: str, data: bytes) -> httpx.Response:
    return api.raw("POST", f"/sequences/{sid}/segments/{seg_id}/clip", files=[("file", (name, data, "video/mp4"))])


def test_own_video_in_a_segment(api: Api, tmp_path: Path, fake: FakeComfy) -> None:
    v = api.post("/sequences", {"name": "Mixed", "size": "768x768"})
    sid, s1 = v["id"], v["segments"][0]["id"]
    api.put(f"/sequences/{sid}/segments/{s1}", {"prompt": "a lighthouse at dusk", "duration_s": 2})
    s2 = api.post(f"/sequences/{sid}/segments", {"transition": "fade"})["segments"][1]["id"]
    v = api.put(f"/sequences/{sid}/segments/{s2}", {"source": "clip"})
    seg = v["segments"][1]
    assert seg["source"] == "clip" and seg["state"] == "empty" and seg["own"] is None and seg["start"] == "new"

    # your own video: 2 s at 30 fps, 640x360 -> fitted to 768x768 at 24 fps, all but its last frame in the clip
    r = _upload_clip(api, sid, s2, "my take.mp4", _clip(tmp_path / "mine.mp4"))
    assert r.status_code == 200, r.text
    seg = r.json()["segments"][1]
    assert seg["state"] == "ready" and seg["own"] == {"name": "my take.mp4", "has_sound": True}
    assert seg["seconds"] == pytest.approx(47 / 24, abs=0.001) and seg["clip_url"] and seg["last_url"]
    own = sq.get_segment(s2)["own"]
    seg2_dir = Path(own["clip"]).parent
    vid = _video(own["clip"])
    assert int(vid["nb_frames"]) == 47 and (vid["width"], vid["height"]) == (768, 768)
    assert abs(_tone(own["clip"], 1.0) - 700) < 20  # its sound, for the player
    assert r.json()["own_sound"] is True
    # the crossfade into it overlaps 1 s, at most half of either clip
    assert r.json()["total_s"] == pytest.approx((48 + 47 - 23) / 24)

    # a generated segment after it continues from your video's last frames; your video is never generated
    s3 = api.post(f"/sequences/{sid}/segments", {"prompt": "the camera drifts on", "duration_s": 2})["segments"][2]["id"]
    res = _render(api, sid)
    assert res == {"rendered": 2, "reused": 0, "segments": 2} and len(fake.prompts) == 2
    assert "img8" in fake.prompts[1] and "img8" not in fake.prompts[0]
    v = api.get(f"/sequences/{sid}")
    assert [s["state"] for s in v["segments"]] == ["ready", "ready", "ready"]
    assert v["segments"][2]["start_url"] == v["segments"][1]["last_url"]
    assert api.post(f"/sequences/{sid}/render", {})["nothing_to_do"] is True

    # stitched with a crossfade; the video is silent, but your video's sound is kept
    out = api.post(f"/sequences/{sid}/stitch")["result"]
    assert out["frames"] == 48 + 47 - 23 + 48 and int(_video(out["path"])["nb_frames"]) == out["frames"]
    assert abs(_audio_s(out["path"]) - out["frames"] / 24) < 0.05
    assert abs(_tone(out["path"], 2.6) - 700) < 20

    # a new video replaces the old one (and its files); without sound the stitch has none
    old = Path(own["clip"])
    r = _upload_clip(api, sid, s2, "quiet.mov", _clip(tmp_path / "quiet.mov", seconds=3, tone=None))
    assert r.status_code == 200, r.text
    assert r.json()["segments"][1]["own"] == {"name": "quiet.mov", "has_sound": False} and not old.exists()
    assert r.json()["segments"][2]["state"] == "stale"  # its start frame changed
    _render(api, sid)
    out = api.post(f"/sequences/{sid}/stitch")["result"]
    assert not any(s["codec_type"] == "audio" for s in ffmpeg.probe(Path(out["path"]))["streams"])

    # back to generating: the generated takes are kept; and back to your video again
    v = api.put(f"/sequences/{sid}/segments/{s2}", {"source": "generate", "prompt": "waves"})
    assert v["segments"][1]["source"] == "generate" and v["segments"][1]["state"] == "empty"
    assert v["segments"][2]["state"] == "stale"  # it has a clip, but segment 2 has nothing to continue from now
    v = api.put(f"/sequences/{sid}/segments/{s2}", {"source": "clip"})
    assert v["segments"][1]["state"] == "ready" and v["segments"][2]["state"] == "ready"

    # a different video size fits it again from the upload at the next stitch (the generated ones need regenerating)
    api.put(f"/sequences/{sid}/segments/{s1}", {"source": "clip"})
    _upload_clip(api, sid, s1, "first.mp4", _clip(tmp_path / "first.mp4"))
    api.delete(f"/sequences/{sid}/segments/{s3}")
    api.put(f"/sequences/{sid}", {"size": "1280x704"})
    out = api.post(f"/sequences/{sid}/stitch")["result"]
    vid = _video(out["path"])
    assert (vid["width"], vid["height"]) == (1280, 704)
    assert all(Path(f).exists() for f in (sq.get_segment(s1)["own"]["source"], sq.get_segment(s2)["own"]["source"]))
    assert len(list(Path(sq.get_segment(s2)["own"]["clip"]).parent.glob("own-*.mp4"))) == 1  # old fit removed

    # removing it leaves the segment waiting for a video
    v = api.delete(f"/sequences/{sid}/segments/{s2}/clip")
    assert v["segments"][1]["state"] == "empty" and v["segments"][1]["own"] is None
    r = api.raw("POST", f"/sequences/{sid}/stitch")
    assert r.status_code == 400 and "Add your video to segment 2" in r.text
    assert next(s for s in api.get("/sequences") if s["id"] == sid)["generated"] == 1

    # not a video / too short / wrong type
    assert _upload_clip(api, sid, s2, "notes.txt", b"hello").status_code == 400
    assert _upload_clip(api, sid, s2, "sound.mp4", Path(_wav(tmp_path)).read_bytes()).status_code == 400
    r = _upload_clip(api, sid, s2, "blink.mp4", _clip(tmp_path / "blink.mp4", seconds=0.3))
    assert r.status_code == 400 and "too short" in r.text
    assert list(seg2_dir.iterdir()) == []  # nothing left behind by the failed uploads


def _wav(tmp_path: Path) -> Path:
    p = tmp_path / "tone.m4a"
    ffmpeg.run(["-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-c:a", "aac", str(p)])
    return p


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
