"""Mixer: ducking depth, stems, chapters with music cues (MASTER_PROMPT §12 Phase 8 acceptance)."""

from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import soundfile as sf
from conftest import Api
from test_flow import _make_project

from podsmith.audio.mixer import speech_envelope


def _music_wav(seconds: float = 40.0) -> bytes:
    sr = 44100
    t = np.arange(int(sr * seconds)) / sr
    x = 0.3 * np.sin(2 * np.pi * 330 * t) + 0.2 * np.sin(2 * np.pi * 495 * t)
    buf = io.BytesIO()
    sf.write(buf, np.stack([x, x], axis=1).astype(np.float32), sr, format="WAV")
    return buf.getvalue()


def test_envelope_attack_release() -> None:
    sr = 48000
    env = speech_envelope(sr * 4, [(sr * 1, sr * 2)])
    assert env[int(sr * 0.5)] == 0.0
    assert env[int(sr * 1.5)] == 1.0  # fully ducked mid-speech
    assert 0.0 < env[int(sr * 2.3)] < 1.0  # releasing
    assert env[int(sr * 3.5)] == 0.0


def test_music_bed_ducks_under_speech(api: Api) -> None:
    pid, _ = _make_project(api)
    script = "\n".join([
        "{pause: 4s}",
        "MIA: Welcome to the show, this is a line that runs for a few seconds at least.",
        "{pause: 4s}",
        "JACK: And here is another line spoken over the music bed for the ducking check.",
        "{pause: 4s}",
    ])
    api.post(f"/projects/{pid}/import-script/json", {"content": script, "commit": True})
    r = api.raw("POST", "/assets", files=[("file", ("bed.wav", _music_wav(), "audio/wav"))], data={"kind": "music", "project_id": pid})
    assert r.status_code == 200, r.text
    asset = r.json()
    api.post(f"/projects/{pid}/timeline-items", {"asset_id": asset["id"], "track": "music", "start_ms": 0, "duck": True,
                                                  "gain_db": 0, "loop": True, "end_ms": 60000})
    api.post(f"/projects/{pid}/render", {})
    api.wait_idle(pid)
    job = api.post(f"/projects/{pid}/export", {"options": {"formats": ["wav"], "stems": True, "chapters": False,
                                                           "subtitles": [], "transcript": []}})
    done = api.wait_job(job["job_id"], timeout=180)
    assert done["status"] == "done", done
    music = next(o for o in done["result"]["outputs"] if o["label"] == "Stem — Music")
    x, sr = sf.read(music["path"])
    x = x.mean(axis=1)
    tl = api.get(f"/projects/{pid}/timeline")
    speech = [(c["start_ms"], c["end_ms"]) for c in tl["clips"]]

    def rms_db(a: np.ndarray) -> float:
        return float(20 * np.log10(np.sqrt(np.mean(a**2)) + 1e-12))

    s0, s1 = speech[0]
    during = x[int((s0 + 500) * sr / 1000) : int((s1 - 300) * sr / 1000)]
    gap = x[int(1000 * sr / 1000) : int(3000 * sr / 1000)]
    assert rms_db(gap) - rms_db(during) >= 10.0
    assert Path(music["path"]).exists()
