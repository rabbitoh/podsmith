"""VRAM budgeting (MASTER_PROMPT §6.2): load-time accounting plus reconcile against measured usage."""

from __future__ import annotations

from collections import OrderedDict
from types import SimpleNamespace
from typing import Any

import pytest

from podsmith.engines import gpu_manager
from podsmith.engines.gpu_manager import GpuManager, plan_evictions, plan_reconcile

DESIGN = ("qwen3", "qwen3-design-1.7b")
BASE = ("qwen3", "qwen3-base-1.7b")
WHISPER = ("tools", "whisper")


def _loaded() -> OrderedDict[tuple[str, str], int]:
    # LRU order, oldest first — the 2026-11-21 Qwen3 run: design, then clone, then QA transcription
    return OrderedDict([(DESIGN, 4112), (BASE, 3822), (WHISPER, 2500)])


def test_plan_evictions_fits_need_oldest_first() -> None:
    assert plan_evictions(_loaded(), need_mb=4000, budget_mb=14848) == []
    assert plan_evictions(_loaded(), need_mb=6000, budget_mb=14848) == [DESIGN]


def test_reconcile_noop_under_budget() -> None:
    assert plan_reconcile(_loaded(), keep=BASE, used_mb=12000, budget_mb=14848) == []


def test_reconcile_evicts_idle_lru_when_measured_over_budget() -> None:
    # accounting says 10.4 GB, the card really holds 15.97 GB (generation working memory)
    assert plan_reconcile(_loaded(), keep=BASE, used_mb=15974, budget_mb=14848) == [DESIGN]


def test_reconcile_never_evicts_the_model_about_to_run() -> None:
    assert plan_reconcile(_loaded(), keep=DESIGN, used_mb=15974, budget_mb=14848) == [BASE]
    only = OrderedDict([(BASE, 3822)])
    assert plan_reconcile(only, keep=BASE, used_mb=20000, budget_mb=14848) == []


def test_reconcile_evicts_several_when_far_over() -> None:
    assert plan_reconcile(_loaded(), keep=WHISPER, used_mb=22000, budget_mb=14848) == [DESIGN, BASE]


def test_reconcile_skips_recently_used_models_to_avoid_thrash() -> None:
    # clone + QA transcription alternate every few seconds; only the long-idle design model may go
    idle = {DESIGN: 600.0, BASE: 2.0, WHISPER: 0.0}
    assert plan_reconcile(_loaded(), keep=WHISPER, used_mb=22000, budget_mb=14848, idle_s=idle) == [DESIGN]
    idle[DESIGN] = 5.0
    assert plan_reconcile(_loaded(), keep=WHISPER, used_mb=22000, budget_mb=14848, idle_s=idle) == []


class _Client:
    def __init__(self, log: list[str], engine: str):
        self.log, self.engine = log, engine

    def load(self, model: str) -> Any:
        self.log.append(f"load {self.engine}/{model}")
        return SimpleNamespace(vram_mb=3000, load_ms=1)

    def unload(self, model: str | None) -> dict[str, Any]:
        self.log.append(f"unload {self.engine}/{model}")
        return {}


class _Registry:
    def __init__(self) -> None:
        self.log: list[str] = []
        self.states: dict[str, dict[str, Any]] = {}

    def client(self, engine_id: str) -> _Client:
        return _Client(self.log, engine_id)

    def manifest(self, engine_id: str) -> Any:
        return SimpleNamespace(default_model="m", models=[], kind="tts")

    def state(self, engine_id: str) -> dict[str, Any]:
        return self.states.setdefault(engine_id, {})

    def set_state(self, engine_id: str, **kw: Any) -> None:
        self.state(engine_id).update(kw)


def test_ensure_reconciles_before_running_a_loaded_model(monkeypatch: pytest.MonkeyPatch) -> None:
    reg = _Registry()
    mgr = GpuManager(reg, budget_mb=14848)  # type: ignore[arg-type]
    monkeypatch.setattr(mgr, "_publish", lambda: None)
    usage = {"used": 6000}
    clock = {"t": 1000.0}
    monkeypatch.setattr(gpu_manager, "query_gpu", lambda: {"vram_used_mb": usage["used"]})
    monkeypatch.setattr(gpu_manager.time, "monotonic", lambda: clock["t"])
    mgr.ensure(*DESIGN)
    mgr.ensure(*BASE)
    assert reg.log == ["load qwen3/qwen3-design-1.7b", "load qwen3/qwen3-base-1.7b"]
    usage["used"] = 15974  # batched generation grew the working set
    clock["t"] += 30  # design used 30 s ago: too recent to evict
    mgr.ensure(*BASE)
    assert list(mgr.loaded) == [DESIGN, BASE]
    clock["t"] += 60
    mgr.ensure(*BASE)
    assert reg.log[-1] == "unload qwen3/qwen3-design-1.7b"
    assert list(mgr.loaded) == [BASE]


def _manager(monkeypatch: pytest.MonkeyPatch, usage: dict[str, int], clock: dict[str, float]) -> tuple[GpuManager, _Registry]:
    reg = _Registry()
    mgr = GpuManager(reg, budget_mb=14848)  # type: ignore[arg-type]
    monkeypatch.setattr(mgr, "_publish", lambda: None)
    monkeypatch.setattr(gpu_manager, "query_gpu", lambda: {"vram_used_mb": usage["used"]})
    monkeypatch.setattr(gpu_manager.time, "monotonic", lambda: clock["t"])
    return mgr, reg


def test_loading_makes_room_against_measured_usage_even_for_recent_models(monkeypatch: pytest.MonkeyPatch) -> None:
    # design + clone resident with generation cache (12.8 GB measured); QA wants whisper (+4 GB estimate):
    # accounting alone (2 x 3 GB) would load it and spike past the budget
    usage, clock = {"used": 5000}, {"t": 1000.0}
    mgr, reg = _manager(monkeypatch, usage, clock)
    mgr.ensure(*DESIGN)
    clock["t"] += 10
    mgr.ensure(*BASE)
    usage["used"] = 12800
    clock["t"] += 10  # design used only 10 s ago, but the new model will not fit without evicting it
    mgr.ensure(*WHISPER)
    assert reg.log[-2:] == ["unload qwen3/qwen3-design-1.7b", "load tools/whisper"]
    assert list(mgr.loaded) == [BASE, WHISPER]


def test_reconcile_for_loaded_models_is_rate_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    usage, clock = {"used": 5000}, {"t": 1000.0}
    mgr, _ = _manager(monkeypatch, usage, clock)
    calls = {"n": 0}

    def counting_query() -> dict[str, int]:
        calls["n"] += 1
        return {"vram_used_mb": usage["used"]}

    monkeypatch.setattr(gpu_manager, "query_gpu", counting_query)
    mgr.ensure(*BASE)
    before = calls["n"]
    for _ in range(10):
        clock["t"] += 0.4
        mgr.ensure(*BASE)
    assert calls["n"] - before == 0
    clock["t"] += 5
    mgr.ensure(*BASE)
    assert calls["n"] - before == 1


def test_ensure_without_nvidia_smi_uses_accounting_only(monkeypatch: pytest.MonkeyPatch) -> None:
    reg = _Registry()
    mgr = GpuManager(reg, budget_mb=14848)  # type: ignore[arg-type]
    monkeypatch.setattr(mgr, "_publish", lambda: None)
    monkeypatch.setattr(gpu_manager, "query_gpu", lambda: None)
    mgr.ensure(*DESIGN)
    mgr.ensure(*BASE)
    assert list(mgr.loaded) == [DESIGN, BASE]
