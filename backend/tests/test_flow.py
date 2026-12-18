"""End-to-end backend flows with the mock engine (no GPU): voices, projects, render, mix, export."""

from __future__ import annotations

import io
import json
import time
from pathlib import Path

import numpy as np
import soundfile as sf
from conftest import Api

from podsmith.audio import ffmpeg
from podsmith.audio.loudness import integrated_lufs
from podsmith.config import Config

SCRIPT = """# Chapter: Cold open
MIA: G'day and welcome back to the show, it's great to have you here.
JACK (excited, 0.8): Thanks Mia, I've been looking forward to this all week! [laugh]
MIA (bc): yeah
MIA: So tell everyone what happened at the beach last weekend.
JACK (over -300ms): Oh mate, you won't believe it, honestly.
# Chapter: The story
JACK: We paddled out at dawn and the swell was absolutely massive.
MIA: Did you actually catch any waves out there?
"""


def design_voice(api: Api, name: str) -> str:
    job = api.post("/voices/design", {"description": f"A friendly Australian voice called {name}", "engine": "mock", "n": 2})
    done = api.wait_job(job["job_id"])
    assert done["status"] == "done", done
    assert len(done["result"]["candidates"]) == 2
    v = api.post(f"/voices/design/{job['job_id']}/save", {"candidate_index": 1, "name": name, "accent": "en-AU"})
    return v["voice"]["id"]


def test_design_voice_anchor_is_candidate(api: Api, cfg) -> None:  # noqa: ANN001
    job = api.post("/voices/design", {"description": "Calm British narrator in his fifties", "engine": "mock", "n": 3})
    done = api.wait_job(job["job_id"])
    cands = done["result"]["candidates"]
    saved = api.post(f"/voices/design/{job['job_id']}/save", {"candidate_index": 2, "name": "Narrator"})["voice"]
    from podsmith.util.hashing import sha256_file

    assert saved["anchor_sha"] == sha256_file(Path(cands[2]["path"]))
    assert saved["kind"] == "designed" and saved["consent_source"] == "designed"


def _speech_wav(seconds: float = 6.0) -> bytes:
    sr = 44100
    t = np.arange(int(sr * seconds)) / sr
    x = 0.2 * np.sin(2 * np.pi * 180 * t) * (0.5 + 0.5 * np.sin(2 * np.pi * 3 * t))
    x[: int(sr * 0.5)] = 0  # leading silence
    buf = io.BytesIO()
    sf.write(buf, x.astype(np.float32), sr, format="WAV")
    return buf.getvalue()


def test_clone_flow_requires_consent_and_saves(api: Api) -> None:
    r = api.raw("POST", "/voices/clone/upload", files=[("files", ("me.wav", _speech_wav(), "audio/wav"))])
    assert r.status_code == 200, r.text
    up = r.json()
    done = api.wait_job(up["job_id"])
    assert done["status"] == "done", done
    draft = api.get(f"/voices/drafts/{up['draft_id']}")
    assert draft["anchor_url"] and draft["cleaned_url"]
    assert any(s["step"] == "denoise" for s in draft["steps"])
    bad = api.raw("POST", f"/voices/drafts/{up['draft_id']}/save", json={"name": "Me", "consent_source": "self"})
    assert bad.status_code == 422
    saved = api.post(f"/voices/drafts/{up['draft_id']}/save",
                     {"name": "Me", "consent_source": "self", "consent_confirmed": True, "default_engine": "mock",
                      "anchor_transcript": "hello there"})
    v = saved["voice"]
    assert v["kind"] == "cloned" and v["consent_source"] == "self"
    api.wait_job(saved["preview_job_id"])
    full = api.get(f"/voices/{v['id']}")
    assert full["preview_url"]
    assert {c["role"] for c in full["clips"]} == {"original", "cleaned"}


def test_clone_rejects_short_audio(api: Api) -> None:
    up = api.raw("POST", "/voices/clone/upload", files=[("files", ("x.wav", _speech_wav(1.5), "audio/wav"))]).json()
    done = api.wait_job(up["job_id"])
    assert done["status"] == "failed"
    assert "AUDIO_TOO_SHORT" in done["error"]


def test_voice_export_import_roundtrip(api: Api) -> None:
    vid = design_voice(api, "Roundtrip")
    api.patch(f"/voices/{vid}", {"effects": {"preset": "goblin", "reverb": 0.2}})
    orig = api.get(f"/voices/{vid}")
    exp = api.post(f"/voices/{vid}/export")
    data = Path(exp["path"]).read_bytes()
    api.delete(f"/voices/{vid}")
    assert all(v["id"] != vid for v in api.get("/voices"))
    r = api.raw("POST", "/voices/import", files=[("file", ("Roundtrip.podsmith-voice", data, "application/zip"))])
    assert r.status_code == 200, r.text
    imported = r.json()["voice"]
    assert imported["anchor_sha"] == orig["anchor_sha"]
    assert imported["name"] == "Roundtrip" and imported["accent"] == "en-AU"
    assert api.get(f"/voices/{imported['id']}")["effects"] == orig["effects"]  # effects travel with the voice
    assert orig["effects"]["preset"] == "goblin" and orig["effects"]["reverb"] == 0.2


def _make_project(api: Api) -> tuple[str, dict[str, str]]:
    mia = design_voice(api, "Mia")
    jack = design_voice(api, "Jack")
    p = api.post("/projects", {"name": "Beach Talk", "type": "podcast",
                               "speakers": [{"name": "MIA", "voice_id": mia}, {"name": "JACK", "voice_id": jack}]})
    return p["id"], {"MIA": mia, "JACK": jack}


def test_mvp_flow_import_render_export(api: Api) -> None:
    pid, _ = _make_project(api)
    preview = api.post(f"/projects/{pid}/import-script/json", {"content": SCRIPT})
    assert preview["mapping_needed"] == [] and not preview["warnings"]
    res = api.post(f"/projects/{pid}/import-script/json", {"content": SCRIPT, "commit": True})
    assert res["inserted"] == 9
    lines = api.get(f"/projects/{pid}/lines")
    bc = next(ln for ln in lines if ln["kind"] == "backchannel")
    assert bc["parent_line_id"] is not None

    r = api.post(f"/projects/{pid}/render", {})
    assert r["queued"] == 7
    api.wait_idle(pid)
    lines = api.get(f"/projects/{pid}/lines")
    speech = [ln for ln in lines if ln["kind"] in ("speech", "backchannel")]
    assert all(ln["status"] == "ready" for ln in speech), [(ln["text"][:20], ln["status"], ln.get("error")) for ln in speech]
    excited = next(ln for ln in speech if ln["text"].startswith("Thanks"))
    assert excited["take"]["qa"]["passed"]

    tl = api.get(f"/projects/{pid}/timeline")
    assert len(tl["clips"]) == 7 and len(tl["chapters"]) == 2
    over = next(c for c in tl["clips"] if c["text"].startswith("Oh mate"))
    assert over["overlap"]

    # editing one line re-renders only that line
    target = next(ln for ln in speech if ln["text"].startswith("Did you"))
    api.patch(f"/projects/{pid}/lines/batch", {"ops": [{"op": "update", "id": target["id"], "text": "Did you catch any big waves?"}]})
    r2 = api.post(f"/projects/{pid}/render", {})
    assert r2["queued"] == 1
    api.wait_idle(pid)
    assert len(api.get(f"/lines/{target['id']}/takes")) == 2

    # export podcast MP3 + full package
    job = api.post(f"/projects/{pid}/export", {"preset": "full_package"})
    done = api.wait_job(job["job_id"], timeout=180)
    assert done["status"] == "done", done
    outs = {o["label"]: o for o in done["result"]["outputs"]}
    mp3 = Path(outs["MP3"]["path"])
    info = ffmpeg.probe(mp3)
    assert len(info["chapters"]) == 2
    dur_ms = float(info["format"]["duration"]) * 1000
    assert abs(dur_ms - tl["duration_ms"]) < 900  # +600 ms tail + encoder padding
    wav = Path(outs["WAV"]["path"])
    x, sr = sf.read(str(wav))
    assert abs(integrated_lufs(x, sr) - (-16.0)) <= 1.0
    srt = Path(outs["SRT"]["path"]).read_text(encoding="utf-8")
    assert "-->" in srt and "G'day" in srt
    assert any(o["kind"] == "stem" for o in done["result"]["outputs"])
    assert json.loads(Path(outs["Chapters (JSON)"]["path"]).read_text())["chapters"][0]["title"] == "Cold open"


def test_script_export_roundtrip(api: Api) -> None:
    pid, _ = _make_project(api)
    api.post(f"/projects/{pid}/import-script/json", {"content": SCRIPT, "commit": True})
    r = api.raw("GET", f"/projects/{pid}/export-script?format=txt")
    exported = r.text
    p2 = api.post("/projects", {"name": "Copy", "type": "podcast"})
    api.post(f"/projects/{p2['id']}/import-script/json", {"content": exported, "commit": True})
    r2 = api.raw("GET", f"/projects/{p2['id']}/export-script?format=txt")
    assert r2.text == exported


def test_qa_retry_selects_passing_take(api: Api) -> None:
    pid, voices = _make_project(api)
    spk = api.get(f"/projects/{pid}/speakers")[0]
    api.patch(f"/projects/{pid}/speakers/{spk['id']}", {"engine_params": {"mock_fail": "wrong_text", "mock_fail_attempts": 1}})
    api.patch(f"/projects/{pid}/lines/batch", {"ops": [{"op": "insert", "speaker_id": spk["id"],
                                                         "text": "This line will fail quality checks the first time around."}]})
    api.post(f"/projects/{pid}/render", {})
    api.wait_idle(pid)
    ln = api.get(f"/projects/{pid}/lines")[0]
    assert ln["status"] == "ready"
    qa = ln["take"]["qa"]
    assert qa["passed"] and len(qa["attempts"]) == 2 and not qa["attempts"][0]["passed"]


def test_render_requires_voice(api: Api) -> None:
    p = api.post("/projects", {"name": "No voice", "type": "dialogue", "speakers": [{"name": "A"}]})
    spk = api.get(f"/projects/{p['id']}/speakers")[0]
    api.patch(f"/projects/{p['id']}/lines/batch", {"ops": [{"op": "insert", "speaker_id": spk["id"], "text": "Hello"}]})
    r = api.raw("POST", f"/projects/{p['id']}/render", json={})
    assert r.status_code == 400 and r.json()["error"]["code"] == "NO_VOICE"


def test_crash_resume_requeues_running_jobs(api: Api) -> None:
    from podsmith.jobs import queue

    pid, _ = _make_project(api)
    api.post(f"/projects/{pid}/import-script/json", {"content": SCRIPT, "commit": True})
    # simulate a crash: mark a job running without a worker
    job_id = queue.enqueue("mix", {"project_id": pid}, project_id=pid)
    time.sleep(0.05)
    from podsmith.db import database

    with database.transaction() as conn:
        conn.execute("UPDATE jobs SET status='running' WHERE id=?", (job_id,))
    assert queue.resume_interrupted() >= 1
    done = api.wait_job(job_id, timeout=120)
    assert done["status"] in ("done", "failed")


def test_design_uses_sample_line_and_variation(api: Api) -> None:
    line = "By the old oak, I swear the river remembers every name."
    job = api.post("/voices/design", {"description": "An ancient, slow, deep and resonant storyteller voice",
                                      "engine": "mock", "n": 2, "text": line, "variation": "wild"})
    done = api.wait_job(job["job_id"])
    assert done["status"] == "done", done
    assert done["result"]["text"] == line  # candidates speak the user's line, not the default audition text
    from podsmith.jobs import queue

    assert queue.get(job["job_id"])["payload"]["variation"] == "wild"
    sidecar = Path(done["result"]["candidates"][0]["path"]).with_name("candidate_1.wav.mock.json")  # raw engine output
    assert json.loads(sidecar.read_text(encoding="utf-8"))["text"] == line
    bad = api.raw("POST", "/voices/design", json={"description": "A calm narrator voice", "engine": "mock",
                                                  "variation": "chaotic"})
    assert bad.status_code == 422


def test_eight_speakers_render_and_export_flac_m4a(api: Api) -> None:
    names = ["MIA", "JACK", "PRIYA", "TOM", "ANA", "LEO", "SOPHIE", "RAJ"]
    voice = design_voice(api, "Cast")
    p = api.post("/projects", {"name": "Big cast", "type": "podcast",
                               "speakers": [{"name": n, "voice_id": voice} for n in names]})
    script = "\n".join(f"{n}: Hello, this is {n.title()} speaking on the panel today." for n in names)
    api.post(f"/projects/{p['id']}/import-script/json", {"content": script, "commit": True})
    api.post(f"/projects/{p['id']}/render", {})
    api.wait_idle(p["id"], timeout=180)
    tl = api.get(f"/projects/{p['id']}/timeline")
    speaker_tracks = [t for t in tl["tracks"] if t["kind"] == "speaker"]
    assert len(speaker_tracks) == 8 and len({c["track"] for c in tl["clips"]}) == 8
    job = api.post(f"/projects/{p['id']}/export", {"options": {"formats": ["flac", "m4a"], "chapters": False,
                                                              "subtitles": [], "transcript": [], "stems": False}})
    done = api.wait_job(job["job_id"], timeout=180)
    assert done["status"] == "done", done
    for out in done["result"]["outputs"]:
        info = ffmpeg.probe(out["path"])
        assert float(info["format"]["duration"]) > 5
    codecs = {ffmpeg.probe(o["path"])["streams"][0]["codec_name"] for o in done["result"]["outputs"]}
    assert codecs == {"flac", "aac"}


def test_deleting_a_project_is_permanent(api: Api, cfg: Config) -> None:
    from podsmith.db import database

    pid, _ = _make_project(api)
    api.post(f"/projects/{pid}/import-script/json", {"content": "MIA: Hello there.\nJACK: Hi Mia.", "commit": True})
    api.post(f"/projects/{pid}/render", {})
    api.wait_idle(pid)
    take_url = api.get(f"/projects/{pid}/lines")[0]["take"]["url"]
    folder = cfg.data_dir / "projects" / pid
    assert any(folder.rglob("*.wav"))

    api.delete(f"/projects/{pid}")
    assert not folder.exists()
    assert all(p["id"] != pid for p in api.get("/projects"))
    assert api.raw("GET", f"/projects/{pid}").status_code == 404
    assert api.raw("GET", take_url.removeprefix("/api/v1")).status_code == 404
    with database.connect() as conn:
        for sql in ("SELECT COUNT(*) FROM projects WHERE id=?", "SELECT COUNT(*) FROM lines WHERE project_id=?",
                    "SELECT COUNT(*) FROM speakers WHERE project_id=?", "SELECT COUNT(*) FROM jobs WHERE project_id=?",
                    "SELECT COUNT(*) FROM files WHERE path LIKE '%' || ? || '%'"):
            assert conn.execute(sql, (pid,)).fetchone()[0] == 0, sql
        assert conn.execute("SELECT COUNT(*) FROM takes").fetchone()[0] == 0
