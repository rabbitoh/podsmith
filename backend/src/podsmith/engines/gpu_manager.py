"""VRAM budgeting and model residency (LRU) across engine workers. MASTER_PROMPT §6.2."""

from __future__ import annotations

import logging
import subprocess
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from ..events import bus
from ..util.procs import creationflags
from .client import WorkerClient
from .registry import Registry

log = logging.getLogger("podsmith.gpu")

DEFAULT_ESTIMATE_MB = 4000
RECONCILE_MIN_IDLE_S = 60.0
RECONCILE_INTERVAL_S = 5.0  # nvidia-smi costs ~50 ms; a render calls ensure() several times per line


def plan_evictions(loaded: OrderedDict[tuple[str, str], int], need_mb: int, budget_mb: int) -> list[tuple[str, str]]:
    """Pure: which LRU entries to evict so that need fits in budget (oldest first)."""
    used = sum(loaded.values())
    evict: list[tuple[str, str]] = []
    for key, mb in loaded.items():
        if used + need_mb <= budget_mb:
            break
        evict.append(key)
        used -= mb
    return evict


def plan_reconcile(loaded: OrderedDict[tuple[str, str], int], keep: tuple[str, str], used_mb: int,
                   budget_mb: int, idle_s: dict[tuple[str, str], float] | None = None,
                   min_idle_s: float = RECONCILE_MIN_IDLE_S) -> list[tuple[str, str]]:
    """Pure: LRU entries to evict when the card's *measured* usage is over budget.

    Load-time accounting only sees model weights; generation working memory (activations, KV cache held by
    PyTorch's caching allocator) and CUDA contexts grow on top of it. `keep` (the model about to run) is never
    evicted, nor is any model used within `min_idle_s` (models that take turns, like TTS and QA transcription,
    would otherwise evict each other on every job). Each eviction is assumed to free at least its accounted size."""
    idle_s = idle_s or {}
    evict: list[tuple[str, str]] = []
    for key, mb in loaded.items():
        if used_mb <= budget_mb:
            break
        if key == keep or idle_s.get(key, float("inf")) < min_idle_s:
            continue
        evict.append(key)
        used_mb -= max(mb, 1)
    return evict


def query_gpu() -> dict[str, object] | None:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total,memory.used", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5, creationflags=creationflags(),
        )
        if out.returncode != 0 or not out.stdout.strip():
            return None
        name, total, used = [x.strip() for x in out.stdout.strip().splitlines()[0].split(",")]
        return {"name": name, "vram_total_mb": int(total), "vram_used_mb": int(used),
                "vram_free_mb": int(total) - int(used)}
    except Exception:
        return None


class GpuManager:
    def __init__(self, registry: Registry, budget_mb: int):
        self.registry = registry
        self.budget_mb = budget_mb
        self.loaded: OrderedDict[tuple[str, str], int] = OrderedDict()
        self.last_used: dict[tuple[str, str], float] = {}
        self._last_reconcile = float("-inf")
        self._lock = threading.RLock()
        self._exclusive = threading.RLock()
        self.last_activity = time.monotonic()
        self._stop_watch = threading.Event()

    def estimate_mb(self, engine_id: str, model: str) -> int:
        measured = self.registry.state(engine_id).get("measured", {}).get(model, {})
        if measured.get("vram_mb"):
            return int(measured["vram_mb"])
        try:
            m = self.registry.manifest(engine_id)
            for info in m.models:
                if info.id == model:
                    return int(info.vram_gb_est * 1024) if info.vram_gb_est else (0 if m.kind == "mock" else DEFAULT_ESTIMATE_MB)
        except Exception:
            pass
        return DEFAULT_ESTIMATE_MB

    def ensure(self, engine_id: str, model: str | None = None) -> WorkerClient:
        with self._lock:
            client = self.registry.client(engine_id)
            if model is None:
                model = self.registry.manifest(engine_id).default_model
            key = (engine_id, model)
            now = time.monotonic()
            self.last_activity = now
            if key in self.loaded:
                if now - self._last_reconcile >= RECONCILE_INTERVAL_S:
                    self._reconcile(keep=key)
                self.last_used[key] = now
                self.loaded.move_to_end(key)
                return client
            need = self.estimate_mb(engine_id, model)
            for victim in plan_evictions(self.loaded, need, self.budget_mb):
                self._evict(victim)
            # about to load: make room against *measured* usage; anything but the new model may go
            self._reconcile(keep=key, need_mb=need, min_idle_s=0.0)
            self.last_used[key] = now
            res = client.load(model)
            vram = res.vram_mb or need
            self.loaded[key] = vram
            measured = self.registry.state(engine_id).get("measured", {})
            entry = dict(measured.get(model, {}))
            if res.vram_mb:
                entry["vram_mb"] = res.vram_mb
            entry["load_ms"] = res.load_ms
            measured[model] = entry
            self.registry.set_state(engine_id, measured=measured)
            self._publish()
            return client

    def _reconcile(self, keep: tuple[str, str], need_mb: int = 0, min_idle_s: float = RECONCILE_MIN_IDLE_S) -> None:
        """Evict models while the card's real usage (nvidia-smi) plus `need_mb` is over budget."""
        now = time.monotonic()
        self._last_reconcile = now
        if not self.loaded:
            return
        gpu = query_gpu()
        if not gpu:
            return
        used = int(gpu["vram_used_mb"]) + need_mb  # type: ignore[call-overload]
        idle = {k: now - t for k, t in self.last_used.items()}
        victims = plan_reconcile(self.loaded, keep, used, self.budget_mb, idle, min_idle_s)
        if not victims:
            return
        log.info("VRAM %s MB measured (+%s MB to load), over budget %s MB; evicting %s",
                 gpu["vram_used_mb"], need_mb, self.budget_mb, victims)
        for victim in victims:
            self._evict(victim)
        self._publish()

    def _evict(self, key: tuple[str, str]) -> None:
        engine_id, model = key
        log.info("evicting %s/%s", engine_id, model)
        try:
            self.registry.client(engine_id).unload(model)
        except Exception:
            log.exception("unload failed; restarting worker %s", engine_id)
            self.registry.stop(engine_id)
            for k in [k for k in self.loaded if k[0] == engine_id]:
                self.loaded.pop(k, None)
        self.loaded.pop(key, None)
        self.last_used.pop(key, None)

    def unload_all(self) -> None:
        with self._lock:
            for key in list(self.loaded):
                self._evict(key)
            self._publish()

    def forget_engine(self, engine_id: str) -> None:
        with self._lock:
            for k in [k for k in self.loaded if k[0] == engine_id]:
                self.loaded.pop(k, None)

    @contextmanager
    def exclusive(self) -> Iterator[None]:
        """Hold the GPU for a whole job (GPU lane, a local LLM call, or a ComfyUI video render)."""
        with self._exclusive:
            try:
                yield
            finally:
                self.last_activity = time.monotonic()

    def running_workers(self) -> list[str]:
        return [e for e, w in list(self.registry.workers.items()) if w.proc.poll() is None]

    def eject(self) -> dict[str, object]:
        """Free all of Podsmith's VRAM: stop every engine worker (models *and* CUDA contexts go with the process).

        Workers restart on their next use. Does nothing while a job holds the GPU (returns ``busy``)."""
        if not self._exclusive.acquire(blocking=False):
            return {"ejected": False, "busy": True, "stopped": []}
        try:
            with self._lock:
                stopped = self.running_workers()
                for engine_id in stopped:
                    try:
                        self.registry.stop(engine_id)
                    except Exception:
                        log.exception("stopping %s failed", engine_id)
                self.loaded.clear()
                self.last_used.clear()
                log.info("ejected speech engines: %s", stopped)
                self._publish()
            return {"ejected": True, "busy": False, "stopped": stopped}
        finally:
            self._exclusive.release()

    def start_idle_watch(self, minutes: Callable[[], float], busy: Callable[[], bool], interval_s: float = 30.0) -> None:
        """Eject automatically once nothing has used the GPU for ``minutes()`` (0 = never) and no GPU work is queued."""

        def loop() -> None:
            while not self._stop_watch.wait(interval_s):
                try:
                    limit = float(minutes() or 0)
                    if limit <= 0 or not (self.loaded or self.running_workers()):
                        continue
                    if time.monotonic() - self.last_activity < limit * 60 or busy():
                        continue
                    res = self.eject()
                    if res["ejected"]:
                        bus.publish("gpu.ejected", auto=True, stopped=res["stopped"])
                except Exception:
                    log.exception("idle watch failed")

        self._stop_watch.clear()
        threading.Thread(target=loop, daemon=True, name="gpu-idle-watch").start()

    def stop_idle_watch(self) -> None:
        self._stop_watch.set()

    def snapshot(self) -> dict[str, object]:
        return {
            "budget_mb": self.budget_mb,
            "loaded": [{"engine": k[0], "model": k[1], "vram_mb": v} for k, v in self.loaded.items()],
            "workers": self.running_workers(),
            "gpu": query_gpu(),
        }

    def _publish(self) -> None:
        bus.publish("gpu.vram", **self.snapshot())
