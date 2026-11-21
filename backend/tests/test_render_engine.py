"""One engine for every line, chosen from the Render menu (project setting ``render_engine``)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from conftest import Api
from test_flow import _make_project

from podsmith.engines.delivery import NO_EMOTION_WARNING, delivery_warnings, normalize
from podsmith.engines.routing import pick_engine


class _Reg:
    def available(self, engine_id: str) -> bool:
        return True

    def manifest(self, engine_id: str) -> Any:
        caps = {"qwen3": dict(instruct=False, emotion_tags=False, nonverbal_tags={}),
                "voxcpm2": dict(instruct=True, emotion_tags=False, nonverbal_tags={})}[engine_id]
        return SimpleNamespace(capabilities=SimpleNamespace(**caps))


def test_engine_precedence() -> None:
    line: dict[str, Any] = {"text": "Hi", "delivery": {"emotion": "angry", "intensity": 0.9}}
    speaker = {"engine": "qwen3"}
    voice = {"default_engine": "qwen3"}
    assert pick_engine(line, speaker, voice, {}, _Reg()) == "qwen3"
    assert pick_engine(line, speaker, voice, {"smart_routing": True}, _Reg()) == "voxcpm2"
    assert pick_engine(line, speaker, voice, {"render_engine": "voxcpm2"}, _Reg()) == "voxcpm2"
    # one engine for the project beats smart routing; a per-line override beats both
    assert pick_engine(line, speaker, voice, {"render_engine": "qwen3", "smart_routing": True}, _Reg()) == "qwen3"
    assert pick_engine({**line, "engine_override": "voxcpm2"}, speaker, voice, {"render_engine": "qwen3"}, _Reg()) == "voxcpm2"


def test_one_actionable_warning_for_emotion_on_qwen3() -> None:
    caps = SimpleNamespace(instruct=False, emotion_tags=False)
    assert delivery_warnings(normalize({"emotion": "warm"}), caps) == [NO_EMOTION_WARNING]  # type: ignore[arg-type]
    assert "Render menu" in NO_EMOTION_WARNING


def test_render_with_one_engine_marks_other_takes_stale(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    pid, _ = _make_project(api)
    api.post(f"/projects/{pid}/import-script/json", {"content": "MIA: One.\nJACK: Two.\nMIA: Three.", "commit": True})
    api.post(f"/projects/{pid}/render", {})
    api.wait_idle(pid)
    assert all(ln["status"] == "ready" for ln in api.get(f"/projects/{pid}/lines"))

    r = api.raw("POST", f"/projects/{pid}/render", json={"engine": "qwen3"})  # not installed in tests
    assert r.status_code == 409

    res = api.post(f"/projects/{pid}/render", {"engine": "mock"})  # same engine as the takes: nothing to redo
    assert res["queued"] == 0 and api.get(f"/projects/{pid}")["settings"]["render_engine"] == "mock"

    from podsmith.api import lines as lines_api

    monkeypatch.setattr(lines_api, "_engine_for_line", lambda line: "voxcpm2")  # pretend the choice changed engine
    reg = lines_api.services().registry
    real_available = reg.available
    monkeypatch.setattr(reg, "available", lambda e: e == "voxcpm2" or real_available(e))
    res = api.post(f"/projects/{pid}/render", {"engine": None})
    assert res["queued"] == 3
    assert api.get(f"/projects/{pid}")["settings"]["render_engine"] is None
    api.wait_idle(pid)
