"""Per-voice effects: presets, filter chains, derived takes, playback URLs, mixdown and preview."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf
from conftest import Api
from test_flow import design_voice

from podsmith.audio import effects as fx


def test_from_dict_clamps_and_ignores_unknown() -> None:
    e = fx.from_dict({"preset": "giant"})
    assert (e.pitch, e.reverb) == (-4.0, 0.25) and e.extra  # preset defaults
    e = fx.from_dict({"preset": "giant", "pitch": -40, "reverb": 7, "formant": "weird"})
    assert (e.pitch, e.reverb, e.formant) == (-12.0, 1.0, "auto")
    assert fx.from_dict({"preset": "nope"}).preset == "none"
    assert not fx.from_dict(None).is_active()


def test_user_input_never_becomes_a_raw_filter() -> None:
    e = fx.from_dict({"preset": "none", "pitch": 2, "extra": ["amovie=evil.wav"]})
    chain = fx.build_filter(e) or ""
    assert "amovie" not in chain and "rubberband" in chain


def test_filter_chain_keeps_length_and_uses_formant_mode() -> None:
    chain = fx.build_filter(fx.from_dict({"preset": "goblin"}), duration_s=3.5) or ""
    assert "formant=shifted" in chain and chain.endswith("atrim=duration=3.500")
    natural = fx.build_filter(fx.from_dict({"preset": "deep"})) or ""
    assert "formant=preserved" in natural
    assert fx.build_filter(fx.from_dict({"preset": "none"})) is None
    assert fx.effect_hash(fx.from_dict({"preset": "giant"})) != fx.effect_hash(fx.from_dict({"preset": "goblin"}))


def _f0(path: str) -> float:
    x, sr = sf.read(path, dtype="float32")
    hop, win, vals = int(sr * 0.02), int(sr * 0.04), []
    for i in range(0, len(x) - win, hop):
        f = x[i:i + win] - x[i:i + win].mean()
        if np.sqrt(np.mean(f ** 2)) < 0.01:
            continue
        ac = np.correlate(f, f, "full")[win - 1:]
        lo, hi = int(sr / 500), int(sr / 50)
        k = lo + int(np.argmax(ac[lo:hi]))
        if ac[k] > 0.3 * ac[0]:
            vals.append(sr / k)
    return float(np.median(vals))


def test_voice_effects_apply_to_takes_playback_and_mix(api: Api, cfg) -> None:  # noqa: ANN001
    voice = design_voice(api, "Brannoch")
    p = api.post("/projects", {"name": "FX", "type": "dialogue", "speakers": [{"name": "GIANT", "voice_id": voice}]})
    script = "GIANT: Little traveller, you have walked a long way to wake me from my sleep.\nGIANT: Go home now."
    api.post(f"/projects/{p['id']}/import-script/json", {"content": script, "commit": True})
    api.post(f"/projects/{p['id']}/render", {})
    api.wait_idle(p["id"])
    dry = api.get(f"/projects/{p['id']}/lines")[0]["take"]

    api.patch(f"/voices/{voice}", {"effects": {"preset": "giant"}})
    api.wait_idle()  # apply_effects job
    assert api.get(f"/voices/{voice}")["effects"]["preset"] == "giant"
    wet = api.get(f"/projects/{p['id']}/lines")[0]["take"]
    assert wet["effects"] and wet["url"] != dry["url"]

    from podsmith import projects

    raw = projects.get_take(wet["id"])
    fx_path = fx.fx_file(Path(raw["path"]), fx.from_dict({"preset": "giant"}))
    assert fx_path.exists()
    assert abs(sf.info(str(fx_path)).duration - sf.info(raw["path"]).duration) < 0.05  # timing kept
    ratio = _f0(str(fx_path)) / _f0(raw["path"])
    assert 0.7 < ratio < 0.86  # about -4 semitones (0.79)

    # a new take of a voice with effects gets its effected copy straight away
    line = api.get(f"/projects/{p['id']}/lines")[1]
    api.post(f"/lines/{line['id']}/regenerate", {"seed": "new"})
    api.wait_idle(p["id"])
    assert api.get(f"/projects/{p['id']}/lines")[1]["take"]["effects"]

    job = api.post(f"/projects/{p['id']}/export", {"options": {"formats": ["wav"], "chapters": False, "subtitles": [],
                                                              "transcript": [], "stems": False}})
    assert api.wait_job(job["job_id"], timeout=180)["status"] == "done"

    prev = api.post(f"/voices/{voice}/effects/preview", {"effects": {"preset": "construct"}})
    assert prev["active"] and prev["url"]
    assert {x["id"] for x in api.get("/voices/effects/presets")} >= {"none", "giant", "goblin", "ghost", "construct"}

    api.patch(f"/voices/{voice}", {"effects": {"preset": "none"}})
    api.wait_idle()
    back = api.get(f"/projects/{p['id']}/lines")[0]["take"]
    assert not back["effects"] and back["url"] == dry["url"]
