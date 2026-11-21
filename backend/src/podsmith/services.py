"""Service container wiring config, registry, GPU manager, scheduler and helpers together."""

from __future__ import annotations

import contextlib
import logging
from dataclasses import dataclass, field
from typing import Any

from .config import Config
from .db import seed
from .engines.client import WorkerClient
from .engines.gpu_manager import GpuManager
from .engines.registry import Registry
from .jobs.scheduler import Scheduler

log = logging.getLogger("podsmith.services")


@dataclass
class Services:
    cfg: Config
    registry: Registry
    gpu: GpuManager
    scheduler: Scheduler | None = None
    extras: dict[str, Any] = field(default_factory=dict)

    def tools_engine_id(self, for_engine: str | None = None) -> str | None:
        """Tools worker used for transcription/QA. Mock TTS output is always checked by the mock tools."""
        if for_engine == "mock":
            return "mock" if "mock" in self.registry.engines else None
        preferred = seed.get_setting("tools_engine", "tools")
        if self.registry.available(preferred):
            return preferred
        return None

    def tools(self, for_engine: str | None = None) -> WorkerClient | None:
        engine_id = self.tools_engine_id(for_engine)
        if engine_id is None:
            return None
        model = None
        with contextlib.suppress(Exception):
            model = self.registry.manifest(engine_id).default_model
        return self.gpu.ensure(engine_id, model)

    def on_job_failed(self, job: dict[str, Any], message: str) -> None:
        from .jobs.handlers import synthesize

        if job["type"] == "synthesize" and job.get("ref_id"):
            synthesize.mark_line_error(job["ref_id"], message)


_services: Services | None = None


def init(cfg: Config) -> Services:
    global _services
    registry = Registry(cfg)
    registry.discover()
    gpu = GpuManager(registry, cfg.vram_budget_mb)
    _services = Services(cfg=cfg, registry=registry, gpu=gpu)
    return _services


def get() -> Services:
    if _services is None:
        raise RuntimeError("services not initialised")
    return _services
