"""Talking-head video through ComfyUI: shot/chunk planning, the LTX graph, a full render against a fake ComfyUI
(real mock-engine audio, real FFmpeg clips), resume from cache, and ejecting idle speech engines."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from conftest import Api
from test_flow import _make_project

from podsmith.audio import ffmpeg
from podsmith.engines.gpu_manager import GpuManager
from podsmith.video import ltx, planner, render
from podsmith.video.comfy import ComfyClient
from podsmith.video.planner import Segment, Shot

# ---- planning ----------------------------------------------------------------------------------------------------


def test_shots_follow_the_speaker_and_fold_quick_interjections() -> None:
    segs = [Segment("A", 500, 4000), Segment("A", 4100, 6000), Segment("B", 6300, 6900),  # 0.6 s "yeah" from B
            Segment("A", 7000, 9000), Segment("B", 9300, 15000)]
    shots = planner.plan_shots(segs, 16000, min_shot_ms=2000)
    # leading silence belongs to the first shot; B's interjection stays on A; the last shot runs to the end
    assert [(s.speaker_id, s.start_ms, s.end_ms) for s in shots] == [("A", 0, 9300), ("B", 9300, 16000)]
    assert planner.plan_shots([], 5000, fallback_speaker="A") == [Shot("A", 0, 5000)]
    assert planner.plan_shots([], 5000) == []


def test_split_frames_keeps_handoffs_on_the_8_frame_grid() -> None:
    for n in (5, 216, 217, 500, 1999, 4321):
        parts = planner.split_frames(n, 216)
        assert sum(parts) == n and max(parts) <= 216
        assert all(p % 8 == 0 for p in parts[:-1])


def test_chunks_cover_every_frame_and_say_where_to_start() -> None:
    shots = [Shot("A", 0, 20000), Shot("B", 20000, 23000), Shot("A", 23000, 30000)]
    chunks = planner.plan_chunks(shots, fps=24, max_chunk_s=9, continuity="speaker")
    assert planner.total_frames(chunks) == 720
    pos = 0
    for c in chunks:
        assert c.start_frame == pos and (c.frames - 1) % 8 == 0 and c.keep < c.frames <= c.keep + 8
        pos += c.keep
    assert [c.start_from for c in chunks] == ["portrait", "previous", "previous", "portrait", "speaker"]
    fresh = planner.plan_chunks(shots, fps=24, max_chunk_s=9, continuity="portrait")
    assert fresh[-1].start_from == "portrait"


def test_graph_trims_to_keep_and_hands_off_the_next_frame() -> None:
    spec = ltx.ChunkSpec(images=["i.png"], audio="a.wav", prompt="p", width=1280, height=704, frames=217, keep=210,
                         fps=24, seed=1, prefix="podsmith/x")
    g = ltx.build(spec)
    assert g["keep"]["inputs"]["length"] == 210
    assert g["last"]["inputs"]["batch_index"] == 210
    assert g["empty"]["inputs"]["width"] == 640 and g["empty"]["inputs"]["length"] == 217
    assert g["trim"]["inputs"]["duration"] == pytest.approx(216 / 24)
    assert g["pre"]["inputs"]["image"] == ["img", 0] and "saveaudio" not in g and "batch" not in g
    # ComfyUI's own video nodes (no VideoHelperSuite): H.264 into output/podsmith/
    assert g["video"]["inputs"] == {"images": ["keep", 0], "fps": 24.0}
    assert g["save"]["class_type"] == "SaveVideo" and g["save"]["inputs"]["format.codec"] == "h264"
    assert g["save"]["inputs"]["filename_prefix"] == "podsmith/podsmith/x"
    assert not any(n["class_type"].startswith("VHS_") for n in g.values())
    with pytest.raises(ValueError):
        ltx.build(SimpleNamespace(**{**spec.__dict__, "frames": 216}))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        ltx.build(SimpleNamespace(**{**spec.__dict__, "width": 1280, "height": 720}))  # type: ignore[arg-type]
    with pytest.raises(ValueError):  # start frames must fill whole latent frames: 1 + 8k
        ltx.build(SimpleNamespace(**{**spec.__dict__, "images": ["a.png", "b.png"]}))  # type: ignore[arg-type]


def test_graph_continues_from_frames_and_can_generate_sound() -> None:
    frames = [f"f{k}.png" for k in range(9)]
    spec = ltx.ChunkSpec(images=frames, audio=None, prompt="p", width=1280, height=704, frames=129, keep=120, fps=24,
                         seed=1, prefix="podsmith/x", skip=8)
    g = ltx.build(spec)
    # nine frames batched in order into the preprocess -> image-to-video nodes
    assert g["pre"]["inputs"]["image"] == ["batch", 0]
    assert g["batch"]["class_type"] == "BatchImagesNode"  # not the deprecated ImageBatch chain
    assert g["batch"]["inputs"] == {f"images.image{k}": ["img" if k == 0 else f"img{k}", 0] for k in range(9)}
    assert [g["img"]["inputs"]["image"]] + [g[f"img{k}"]["inputs"]["image"] for k in range(1, 9)] == frames
    # the 8 overlap frames are dropped; the hand-off is the frame after the kept ones
    assert g["keep"]["inputs"]["batch_index"] == 8 and g["keep"]["inputs"]["length"] == 120
    assert g["last"]["inputs"]["batch_index"] == 128
    # generated sound: an empty audio latent sampled with the video, decoded and saved
    assert g["av1"]["inputs"]["audio_latent"] == ["aempty", 0] and "aud" not in g and "mask" not in g
    assert g["aempty"]["inputs"]["frames_number"] == 129
    assert g["adec"]["inputs"]["samples"] == ["sep2", 1] and g["saveaudio"]["inputs"]["audio"] == ["adec", 0]
    with pytest.raises(ValueError):  # no frame left after the kept ones for the hand-off
        ltx.build(SimpleNamespace(**{**spec.__dict__, "keep": 121}))  # type: ignore[arg-type]


def test_saved_chunks_are_removed_from_a_local_comfyui_output_folder(tmp_path: Path) -> None:
    from podsmith.video.comfy import ComfyClient

    out = tmp_path / "ComfyUI-Shared" / "output"
    (out / "podsmith").mkdir(parents=True)
    keep_me = tmp_path / "ComfyUI-Shared" / "mine.mp4"
    keep_me.write_bytes(b"x")

    def stats(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"system": {"argv": ["main.py", "--output-directory", str(out)]}})

    c = ComfyClient("http://127.0.0.1:8000", transport=httpx.MockTransport(stats))
    chunk = out / "podsmith" / "chunk_00001_.mp4"
    chunk.write_bytes(b"x")
    c.remove_output({"filename": chunk.name, "subfolder": "podsmith", "type": "output"})
    assert not chunk.exists()
    c.remove_output({"filename": "mine.mp4", "subfolder": "..", "type": "output"})  # never outside the folder
    assert keep_me.exists()
    remote = ComfyClient("http://192.168.1.20:8188", transport=httpx.MockTransport(stats))
    chunk.write_bytes(b"x")
    remote.remove_output({"filename": chunk.name, "subfolder": "podsmith", "type": "output"})
    assert chunk.exists()  # another PC's folder: nothing to delete here


# ---- render against a fake ComfyUI ---------------------------------------------------------------------------------


class FakeComfy:
    """Implements the ComfyUI routes Podsmith uses; 'generates' each chunk as a solid-colour clip of ``keep`` frames."""

    def __init__(self, out: Path) -> None:
        self.out = out
        self.uploads: dict[str, bytes] = {}
        self.prompts: list[dict[str, Any]] = []
        self.history: dict[str, Any] = {}
        self.freed = 0

    def __call__(self, req: httpx.Request) -> httpx.Response:
        path = req.url.path
        if path == "/system_stats":
            return httpx.Response(200, json={"system": {"comfyui_version": "0.44.1"}, "devices": [{"name": "fake"}]})
        if path == "/upload/image":
            name = req.content.split(b'filename="')[1].split(b'"')[0].decode()
            self.uploads[name] = req.content
            return httpx.Response(200, json={"name": name, "subfolder": "", "type": "input"})
        if path == "/prompt":
            g = json.loads(req.content)["prompt"]
            pid = f"p{len(self.prompts)}"
            self.prompts.append(g)
            if "qsave" in g:  # Qwen Image: a solid-colour picture at the canvas size
                png = self.out / f"{pid}.png"
                e = g["qempty"]["inputs"]
                ffmpeg.run(["-f", "lavfi", "-i", f"color=c=yellow:s={e['width']}x{e['height']}", "-frames:v", "1", str(png)])
                self.history[pid] = {"status": {"status_str": "success", "completed": True},
                                     "outputs": {"qsave": {"images": [{"filename": png.name, "subfolder": "", "type": "temp"}]}}}
                return httpx.Response(200, json={"prompt_id": pid})
            keep, w, h = g["keep"]["inputs"]["length"], g["empty"]["inputs"]["width"] * 2, g["empty"]["inputs"]["height"] * 2
            mp4, png = self.out / f"{pid}.mp4", self.out / f"{pid}.png"
            colour = ["red", "green", "blue", "white"][len(self.prompts) % 4]
            ffmpeg.run(["-f", "lavfi", "-i", f"color=c={colour}:s={w}x{h}:r=24", "-frames:v", str(keep), "-c:v", "libx264",
                        "-pix_fmt", "yuv420p", str(mp4)])
            ffmpeg.run(["-f", "lavfi", "-i", f"color=c={colour}:s={w}x{h}", "-frames:v", "1", str(png)])
            outputs: dict[str, Any] = {
                "save": {"images": [{"filename": mp4.name, "subfolder": "podsmith", "type": "output",
                                     "metadata": {"kind": "video", "frame_count": keep}}], "animated": [True]},
                "savelast": {"images": [{"filename": png.name, "subfolder": "", "type": "temp"}]}}
            if "saveaudio" in g:  # generated sound: a tone per prompt, covering every generated frame (as LTX does)
                flac = self.out / f"{pid}.flac"
                dur = g["empty"]["inputs"]["length"] / 24
                ffmpeg.run(["-f", "lavfi", "-i", f"sine=frequency={200 + 100 * len(self.prompts)}:duration={dur}",
                            "-ar", "44100", "-ac", "2", str(flac)])
                outputs["saveaudio"] = {"audio": [{"filename": flac.name, "subfolder": "", "type": "temp"}]}
            self.history[pid] = {"status": {"status_str": "success", "completed": True}, "outputs": outputs}
            return httpx.Response(200, json={"prompt_id": pid})
        if path.startswith("/history/"):
            pid = path.rsplit("/", 1)[1]
            return httpx.Response(200, json={pid: self.history[pid]} if pid in self.history else {})
        if path == "/view":
            return httpx.Response(200, content=(self.out / req.url.params["filename"]).read_bytes())
        if path == "/free":
            self.freed += 1
            return httpx.Response(200, json={})
        if path in ("/interrupt", "/queue"):
            return httpx.Response(200, json={})
        if path.startswith("/object_info/"):
            node = path.rsplit("/", 1)[1]
            return httpx.Response(200, json={node: {"input": {"required": {}}}})
        return httpx.Response(404)


def _png(path: Path, colour: str) -> bytes:
    ffmpeg.run(["-f", "lavfi", "-i", f"color=c={colour}:s=600x800", "-frames:v", "1", str(path)])
    return path.read_bytes()


def test_render_video_end_to_end_and_resume(api: Api, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pid, _ = _make_project(api)
    script = "\n".join([
        "MIA: Welcome back to the show, today we are talking about flat whites and where they came from.",
        "JACK: Yeah.",
        "MIA: Most people say Melbourne, but Sydney has a pretty good claim as well, honestly.",
        "JACK: I reckon it was Wellington, and I will die on that hill, mate.",
    ])
    api.post(f"/projects/{pid}/import-script/json", {"content": script, "commit": True})
    api.post(f"/projects/{pid}/render", {})
    api.wait_idle(pid)
    speakers = {s["name"]: s["id"] for s in api.get(f"/projects/{pid}/speakers")}

    view = api.get(f"/projects/{pid}/video")
    assert view["plan"]["chunks"] == 0 and sorted(view["plan"]["missing_portraits"]) == ["JACK", "MIA"]
    for name, colour in (("MIA", "orange"), ("JACK", "purple")):
        r = api.raw("POST", f"/projects/{pid}/video/portraits/{speakers[name]}",
                    files=[("file", (f"{name}.png", _png(tmp_path / f"{name}.png", colour), "image/png"))])
        assert r.status_code == 200, r.text
    view = api.put(f"/projects/{pid}/video", {"size": "768x768", "max_chunk_s": 2.5, "scene": "a cosy studio"})
    plan = view["plan"]  # MIA (with JACK's quick "Yeah" folded in), then JACK
    assert plan["missing_portraits"] == [] and plan["shots"] == 2 and plan["chunks"] > plan["shots"]
    assert all(s["portrait_url"] for s in view["speakers"])

    fake = FakeComfy(tmp_path)
    monkeypatch.setattr(render, "ComfyClient", lambda url: ComfyClient(url, transport=httpx.MockTransport(fake)))
    job = api.post(f"/projects/{pid}/video/render", {})
    done = api.wait_job(job["job_id"], timeout=240)
    assert done["status"] == "done", done
    res = done["result"]
    assert res["rendered"] == res["chunks"] == plan["chunks"] and fake.freed == 1
    assert "a cosy studio" in fake.prompts[0]["pos"]["inputs"]["text"]
    video = Path(res["outputs"][0]["path"])
    info = ffmpeg.probe(video)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    a = next(s for s in info["streams"] if s["codec_type"] == "audio")
    frames = sum(g["keep"]["inputs"]["length"] for g in fake.prompts)
    assert int(v["nb_frames"]) == frames and (v["width"], v["height"]) == (768, 768)
    assert abs(float(a["duration"]) - frames / 24) < 0.1  # picture and the episode mix line up

    again = api.post(f"/projects/{pid}/video/render", {})
    done2 = api.wait_job(again["job_id"], timeout=120)
    assert done2["status"] == "done" and done2["result"]["reused"] == plan["chunks"] and done2["result"]["rendered"] == 0
    assert len(fake.prompts) == plan["chunks"]  # nothing re-generated

    api.put(f"/projects/{pid}/video", {"speakers": {speakers["JACK"]: {"prompt": "A grumpy barista talks."}}})
    third = api.wait_job(api.post(f"/projects/{pid}/video/render", {})["job_id"], timeout=240)
    assert third["result"]["reused"] == 0  # a prompt change invalidates the cache
    assert any("grumpy barista" in g["pos"]["inputs"]["text"] for g in fake.prompts[plan["chunks"]:])


def test_status_reports_comfy_down(api: Api) -> None:
    st = api.get("/video/status", params={"url": "http://127.0.0.1:9"})
    assert st["ok"] is False and "not running" in st["error"]


# ---- ejecting idle speech engines ---------------------------------------------------------------------------------


class _Proc:
    def __init__(self) -> None:
        self.alive = True

    def poll(self) -> int | None:
        return None if self.alive else 0


class _Registry:
    def __init__(self) -> None:
        self.workers = {"qwen3": SimpleNamespace(proc=_Proc()), "tools": SimpleNamespace(proc=_Proc())}
        self.stopped: list[str] = []

    def stop(self, engine_id: str) -> None:
        self.stopped.append(engine_id)
        self.workers.pop(engine_id).proc.alive = False


def test_eject_stops_workers_but_not_during_a_job(monkeypatch: pytest.MonkeyPatch) -> None:
    reg = _Registry()
    mgr = GpuManager(reg, budget_mb=14848)  # type: ignore[arg-type]
    monkeypatch.setattr(mgr, "_publish", lambda: None)
    mgr.loaded[("qwen3", "base")] = 4000
    started, release = threading.Event(), threading.Event()

    def job() -> None:
        with mgr.exclusive():
            started.set()
            release.wait(5)

    t = threading.Thread(target=job)
    t.start()
    started.wait(5)
    assert mgr.eject() == {"ejected": False, "busy": True, "stopped": []}
    release.set()
    t.join()
    res = mgr.eject()
    assert res["ejected"] and sorted(res["stopped"]) == ["qwen3", "tools"] and not mgr.loaded and not reg.workers


def test_idle_watch_ejects_after_the_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    reg = _Registry()
    mgr = GpuManager(reg, budget_mb=14848)  # type: ignore[arg-type]
    monkeypatch.setattr(mgr, "_publish", lambda: None)
    busy = {"v": True}
    mgr.last_activity = time.monotonic() - 3600
    mgr.start_idle_watch(lambda: 10, lambda: busy["v"], interval_s=0.02)
    try:
        time.sleep(0.2)
        assert reg.stopped == []  # GPU work queued: leave the engines alone
        busy["v"] = False
        deadline = time.time() + 5
        while reg.workers and time.time() < deadline:
            time.sleep(0.02)
        assert not reg.workers
    finally:
        mgr.stop_idle_watch()
    mgr2 = GpuManager(_Registry(), budget_mb=14848)  # type: ignore[arg-type]
    mgr2.start_idle_watch(lambda: 0, lambda: False, interval_s=0.02)  # 0 = never
    time.sleep(0.15)
    mgr2.stop_idle_watch()
    assert len(mgr2.registry.workers) == 2  # type: ignore[attr-defined]


# ---- background video (advanced audiogram) ------------------------------------------------------------------------


def test_overlay_toggles_are_independent() -> None:
    from podsmith.audio.audiogram import build_ass
    from podsmith.audio.captions import TimedWord

    words = [TimedWord("hello", 0, 400, "MIA"), TimedWord("there", 400, 900, "MIA")]

    def events(**kw: bool) -> list[str]:
        ass = build_ass(words, 1920, 1080, "My Show", "#f5a524", 2000, **kw)
        return [ln.split(",")[3] for ln in ass.splitlines() if ln.startswith("Dialogue:")]

    assert sorted(events()) == ["Cap", "Speaker", "Title"]
    assert events(captions=False) == ["Title", "Speaker"]  # the name still shows who's talking
    assert events(captions=False, speakers=False, show_title=False) == []
    assert events(speakers=False, show_title=False) == ["Cap"]


def test_background_video_loops_generated_footage_under_the_episode(api: Api, tmp_path: Path,
                                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    pid, _ = _make_project(api)
    script = "\n".join([
        "MIA: Welcome back to the show, today we are talking about flat whites and where they came from.",
        "JACK: I reckon it was Wellington, and I will die on that hill, mate, no matter what anyone says.",
    ])
    api.post(f"/projects/{pid}/import-script/json", {"content": script, "commit": True})
    api.post(f"/projects/{pid}/render", {})
    api.wait_idle(pid)
    view = api.put(f"/projects/{pid}/video", {"mode": "background", "size": "1280x704", "max_chunk_s": 2.5,
                                              "bg": {"prompt": "rain on a window", "loop_s": 3, "waveform": False}})
    assert view["settings"]["mode"] == "background" and view["bg"]["loop_s"] == 3 and view["bg"]["waveform"] is False
    assert view["plan"]["footage_s"] < view["plan"]["video_s"]  # a short clip that loops

    fake = FakeComfy(tmp_path)
    monkeypatch.setattr(render, "ComfyClient", lambda url: ComfyClient(url, transport=httpx.MockTransport(fake)))
    done = api.wait_job(api.post(f"/projects/{pid}/video/render", {})["job_id"], timeout=240)  # no portraits needed
    assert done["status"] == "done", done
    res = done["result"]
    assert res["looping"] is True and res["outputs"][0]["label"] == "Background video"
    bypass = [g["i2v1"]["inputs"]["bypass"] for g in fake.prompts]
    assert bypass[0] is True and not any(bypass[1:])  # text-to-video, then each chunk continues the last
    assert all(g["pos"]["inputs"]["text"] == "rain on a window" for g in fake.prompts)
    info = ffmpeg.probe(Path(res["outputs"][0]["path"]))
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    a = next(s for s in info["streams"] if s["codec_type"] == "audio")
    episode_s = api.get(f"/projects/{pid}/timeline")["duration_ms"] / 1000
    assert (v["width"], v["height"]) == (1920, 1080)
    # the whole mix (which runs a little past the last line) with the picture exactly as long
    assert float(a["duration"]) >= episode_s - 0.05 and abs(float(v["duration"]) - float(a["duration"])) < 0.1

    # whole episode instead of a loop, starting from an image: every chunk continues from a picture
    api.raw("POST", f"/projects/{pid}/video/background-image",
            files=[("file", ("bg.png", _png(tmp_path / "bg.png", "navy"), "image/png"))])
    n = len(fake.prompts)
    api.put(f"/projects/{pid}/video", {"bg": {"loop_s": 0}})
    done = api.wait_job(api.post(f"/projects/{pid}/video/render", {})["job_id"], timeout=240)
    assert done["status"] == "done" and done["result"]["looping"] is False
    assert not any(g["i2v1"]["inputs"]["bypass"] for g in fake.prompts[n:])
    frames = sum(g["keep"]["inputs"]["length"] for g in fake.prompts[n:])
    out2 = ffmpeg.probe(Path(done["result"]["outputs"][0]["path"]))
    mix_s = float(next(s for s in out2["streams"] if s["codec_type"] == "audio")["duration"])
    assert abs(frames / 24 - mix_s) < 0.1  # footage generated for the full length, no loop
