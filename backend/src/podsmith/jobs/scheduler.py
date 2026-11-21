"""Lane-based job runner threads. GPU lane is serial and engine-affine to minimise model swaps."""

from __future__ import annotations

import logging
import threading
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ..errors import PodsmithError
from . import queue

log = logging.getLogger("podsmith.jobs")

_wake = threading.Event()


def wake() -> None:
    _wake.set()


class JobCancelled(Exception):
    pass


@dataclass
class JobContext:
    job: dict[str, Any]
    services: Any  # podsmith.services.Services

    @property
    def id(self) -> str:
        return str(self.job["id"])

    @property
    def payload(self) -> dict[str, Any]:
        return self.job.get("payload") or {}

    def progress(self, fraction: float, message: str | None = None) -> None:
        queue.progress(self.id, fraction, message)

    def check_cancelled(self) -> None:
        if queue.is_cancelled(self.id):
            raise JobCancelled()


Handler = Callable[[JobContext], dict[str, Any] | None]
HANDLERS: dict[str, Handler] = {}


def handler(job_type: str) -> Callable[[Handler], Handler]:
    def deco(fn: Handler) -> Handler:
        HANDLERS[job_type] = fn
        return fn

    return deco


class Scheduler:
    def __init__(self, services: Any, lanes: dict[str, int] | None = None):
        self.services = services
        self.lanes = lanes or {"gpu": 1, "cpu": 2, "io": 2}
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self.last_engine: str | None = None

    def start(self) -> None:
        queue.resume_interrupted()
        for lane, n in self.lanes.items():
            for i in range(n):
                t = threading.Thread(target=self._loop, args=(lane,), name=f"jobs-{lane}-{i}", daemon=True)
                t.start()
                self._threads.append(t)
        wake()

    def stop(self) -> None:
        self._stop.set()
        wake()
        for t in self._threads:
            t.join(timeout=3)

    def _loop(self, lane: str) -> None:
        while not self._stop.is_set():
            try:
                job = queue.claim_next(lane, self.last_engine if lane == "gpu" else None)
            except Exception:
                log.exception("claim failed")
                job = None
            if job is None:
                _wake.wait(timeout=1.0)
                _wake.clear()
                continue
            self._run(job, lane)

    def _run(self, job: dict[str, Any], lane: str) -> None:
        fn = HANDLERS.get(job["type"])
        ctx = JobContext(job=job, services=self.services)
        if fn is None:
            queue.fail(job["id"], f"No handler for job type {job['type']}", "NO_HANDLER")
            return
        t0 = time.time()
        try:
            if lane == "gpu":
                with self.services.gpu.exclusive():
                    result = fn(ctx)
                if job.get("engine"):
                    self.last_engine = job["engine"]
            else:
                result = fn(ctx)
            if not queue.is_cancelled(job["id"]):
                queue.finish(job["id"], result or {})
            log.info("job %s %s done in %.1fs", job["type"], job["id"], time.time() - t0, extra={"job_id": job["id"]})
        except JobCancelled:
            log.info("job %s cancelled", job["id"])
        except PodsmithError as e:
            log.warning("job %s failed: %s", job["id"], e.message, extra={"job_id": job["id"]})
            queue.fail(job["id"], e.message, e.code)
            self._on_failure(job, e.message)
        except Exception as e:
            log.error("job %s crashed: %s\n%s", job["id"], e, traceback.format_exc(), extra={"job_id": job["id"]})
            queue.fail(job["id"], f"{type(e).__name__}: {e}", "INTERNAL")
            self._on_failure(job, str(e))

    def _on_failure(self, job: dict[str, Any], message: str) -> None:
        hook = getattr(self.services, "on_job_failed", None)
        if hook:
            try:
                hook(job, message)
            except Exception:
                log.exception("failure hook crashed")
