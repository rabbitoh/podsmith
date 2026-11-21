"""VRAM budgeting and model residency (LRU) across engine workers. MASTER_PROMPT §6.2."""

from __future__ import annotations

import logging
import subprocess
import threading
from collections import OrderedDict
from collections.abc import Iterator
from contextlib import contextmanager

from ..events import bus
from ..util.procs import creationflags
from .client import WorkerClient
from .registry import Registry

log = logging.getLogger("podsmith.gpu")

DEFAULT_ESTIMATE_MB = 4000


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
        self._lock = threading.RLock()
        self._exclusive = threading.RLock()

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
            if key in self.loaded:
                self.loaded.move_to_end(key)
                return client
            need = self.estimate_mb(engine_id, model)
            for victim in plan_evictions(self.loaded, need, self.budget_mb):
                self._evict(victim)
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
        """Hold the GPU for a whole job (GPU lane, or an Ollama call)."""
        with self._exclusive:
            yield

    def snapshot(self) -> dict[str, object]:
        return {
            "budget_mb": self.budget_mb,
            "loaded": [{"engine": k[0], "model": k[1], "vram_mb": v} for k, v in self.loaded.items()],
            "gpu": query_gpu(),
        }

    def _publish(self) -> None:
        bus.publish("gpu.vram", **self.snapshot())
