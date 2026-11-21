"""Engine discovery, install state, and worker process lifecycle.

Engines live in ``<resources>/engines/<id>/`` with an ``engine.json`` and a uv project. Each runs as
its own process in its own venv (MASTER_PROMPT §5.3, §6.2).
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from podsmith_engine_sdk.protocol import EngineManifest

from ..audio import ffmpeg
from ..config import Config
from ..db import seed
from ..errors import PodsmithError
from ..events import bus
from ..util.procs import creationflags, kill_tree
from .client import WorkerClient

log = logging.getLogger("podsmith.engines")

READY_PREFIX = "PODSMITH_WORKER_READY port="


@dataclass
class EngineEntry:
    id: str
    dir: Path
    static: dict[str, Any]
    manifest: EngineManifest | None = None

    @property
    def entry(self) -> str:
        return str(self.static.get("entry", f"{self.id}-worker"))

    @property
    def kind(self) -> str:
        return str(self.static.get("kind", "tts"))


@dataclass
class WorkerProc:
    proc: subprocess.Popen[str]
    client: WorkerClient
    started_at: float = field(default_factory=time.time)


class Registry:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.engines: dict[str, EngineEntry] = {}
        self.workers: dict[str, WorkerProc] = {}
        self._lock = threading.RLock()
        self._start_locks: dict[str, threading.Lock] = {}

    # ---- discovery & state ----------------------------------------------------------------
    def discover(self) -> None:
        self.engines.clear()
        root = self.cfg.engines_dir
        for ej in sorted(root.glob("*/engine.json")):
            data = json.loads(ej.read_text(encoding="utf-8"))
            entry = EngineEntry(id=data["id"], dir=ej.parent, static=data)
            cached = self.state(entry.id).get("manifest")
            if cached:
                try:
                    entry.manifest = EngineManifest.model_validate(cached)
                except Exception:
                    entry.manifest = None
            self.engines[entry.id] = entry
        log.info("discovered engines: %s", ", ".join(self.engines))

    def get(self, engine_id: str) -> EngineEntry:
        e = self.engines.get(engine_id)
        if not e:
            raise PodsmithError("ENGINE_NOT_FOUND", f"Unknown engine '{engine_id}'", 404)
        return e

    def state(self, engine_id: str) -> dict[str, Any]:
        return dict(seed.get_setting("engine_state", {}).get(engine_id, {}))

    def set_state(self, engine_id: str, **updates: Any) -> None:
        with self._lock:
            all_state = seed.get_setting("engine_state", {}) or {}
            cur = all_state.get(engine_id, {})
            cur.update(updates)
            all_state[engine_id] = cur
            seed.put_settings({"engine_state": all_state})
        bus.publish("engine.status", engine=engine_id, **self.describe(engine_id))

    def env_dir(self, engine_id: str) -> Path:
        e = self.get(engine_id)
        if self.cfg.envs_in_data_dir:
            return self.cfg.data_dir / "envs" / engine_id
        return e.dir / ".venv"

    def env_installed(self, engine_id: str) -> bool:
        return (self.env_dir(engine_id) / "Scripts" / "python.exe").exists() or (
            self.env_dir(engine_id) / "bin" / "python"
        ).exists()

    def status(self, engine_id: str) -> str:
        st = self.state(engine_id)
        if st.get("status") == "unavailable":
            return "unavailable"
        if st.get("installing"):
            return "installing"
        if not self.env_installed(engine_id):
            return "not_installed"
        if not st.get("models_ready") and self.get(engine_id).kind != "mock":
            return "not_installed"
        if engine_id in self.workers:
            return "running"
        return "available"

    def describe(self, engine_id: str) -> dict[str, Any]:
        e = self.get(engine_id)
        st = self.state(engine_id)
        m = e.manifest
        return {
            "id": e.id,
            "name": (m.name if m else e.static.get("name", e.id)),
            "kind": e.kind,
            "status": self.status(engine_id),
            "licence": (m.licence if m else e.static.get("licence")),
            "watermark": (m.watermark if m else e.static.get("watermark")),
            "experimental": bool(m.experimental if m else e.static.get("experimental", False)),
            "description": (m.description if m else e.static.get("description", "")),
            "download_gb": e.static.get("download_gb"),
            "capabilities": m.capabilities.model_dump() if m else None,
            "models": [x.model_dump() for x in m.models] if m else [],
            "default_model": m.default_model if m else None,
            "measured": st.get("measured", {}),
            "error": st.get("error"),
            "loaded_models": [],
        }

    def list(self) -> list[dict[str, Any]]:
        return [self.describe(i) for i in self.engines]

    def manifest(self, engine_id: str) -> EngineManifest:
        e = self.get(engine_id)
        if e.manifest is None:
            if not self.env_installed(engine_id):
                raise PodsmithError("ENGINE_NOT_INSTALLED", f"Engine '{engine_id}' is not installed", 409)
            return self.fetch_manifest(engine_id)
        return e.manifest

    def available(self, engine_id: str) -> bool:
        return engine_id in self.engines and self.status(engine_id) in ("available", "running")

    # ---- process env ----------------------------------------------------------------------
    def _env(self, engine_id: str) -> dict[str, str]:
        env = dict(os.environ)
        hf = self.cfg.models_dir / "hf"
        hf.mkdir(parents=True, exist_ok=True)
        env["HF_HOME"] = str(hf)
        env["PODSMITH_MODELS_DIR"] = str(self.cfg.models_dir)
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["PODSMITH_DATA_DIR"] = str(self.cfg.data_dir)
        env.pop("VIRTUAL_ENV", None)
        if self.cfg.envs_in_data_dir:
            env["UV_PROJECT_ENVIRONMENT"] = str(self.env_dir(engine_id))
            env["UV_CACHE_DIR"] = str(self.cfg.sub("cache", "uv"))
        if ff := ffmpeg.ffmpeg_bin_dir():
            env["PATH"] = ff + os.pathsep + env.get("PATH", "")
        extra = self.get(engine_id).static.get("env", {})
        env.update({k: str(v) for k, v in extra.items()})
        return env

    def _uv(self, *args: str) -> list[str]:
        return [self.cfg.uv_exe, *args]

    # ---- install --------------------------------------------------------------------------
    def install(self, engine_id: str, progress: Callable[[float, str], None]) -> None:
        e = self.get(engine_id)
        log_path = self.cfg.sub("logs") / f"install-{engine_id}.log"
        self.set_state(engine_id, installing=True, error=None, status=None)
        try:
            progress(0.02, "Creating Python environment (this can take several minutes)…")
            sync = ["sync", "--project", str(e.dir), "--python", "3.12"]
            if self.cfg.envs_in_data_dir and (e.dir / "uv.lock").exists():
                sync += ["--frozen", "--no-dev"]  # packaged app: never rewrite the bundled lockfile
            self._run_logged(self._uv(*sync), engine_id, log_path)
            progress(0.45, "Reading engine manifest…")
            manifest = self.fetch_manifest(engine_id)
            progress(0.5, "Downloading model weights…")
            self._run_logged(self._uv("run", "--project", str(e.dir), "--no-sync", e.entry, "--download"),
                             engine_id, log_path)
            self.set_state(engine_id, models_ready=True, installing=False, manifest=manifest.model_dump())
            progress(1.0, "Installed")
        except Exception as exc:
            tail = log_path.read_text(encoding="utf-8", errors="replace")[-2000:] if log_path.exists() else ""
            self.set_state(engine_id, installing=False, error=f"{exc}\n{tail}")
            raise
        finally:
            st = self.state(engine_id)
            if st.get("installing"):
                self.set_state(engine_id, installing=False)

    def _run_logged(self, cmd: list[str], engine_id: str, log_path: Path) -> None:
        with open(log_path, "a", encoding="utf-8") as lf:
            lf.write(f"\n$ {' '.join(cmd)}\n")
            lf.flush()
            proc = subprocess.run(cmd, stdout=lf, stderr=subprocess.STDOUT, env=self._env(engine_id),
                                  creationflags=creationflags(), cwd=str(self.get(engine_id).dir))
        if proc.returncode != 0:
            raise PodsmithError("ENGINE_INSTALL_FAILED", f"Command failed ({proc.returncode}): {' '.join(cmd[:4])}…", 500)

    def fetch_manifest(self, engine_id: str) -> EngineManifest:
        e = self.get(engine_id)
        out = subprocess.run(
            self._uv("run", "--project", str(e.dir), "--no-sync", e.entry, "--manifest"),
            capture_output=True, text=True, encoding="utf-8", env=self._env(engine_id),
            creationflags=creationflags(), cwd=str(e.dir), timeout=600,
        )
        if out.returncode != 0:
            raise PodsmithError("ENGINE_MANIFEST_FAILED", out.stderr[-1500:], 500)
        line = [ln for ln in out.stdout.splitlines() if ln.strip().startswith("{")][-1]
        manifest = EngineManifest.model_validate_json(line)
        e.manifest = manifest
        self.set_state(engine_id, manifest=manifest.model_dump())
        return manifest

    def mark_unavailable(self, engine_id: str, error: str) -> None:
        self.set_state(engine_id, status="unavailable", error=error)

    def reset_unavailable(self, engine_id: str) -> None:
        self.set_state(engine_id, status=None, error=None)

    # ---- worker processes -----------------------------------------------------------------
    def client(self, engine_id: str) -> WorkerClient:
        with self._lock:
            w = self.workers.get(engine_id)
            if w and w.proc.poll() is None:
                return w.client
            if w:
                self.workers.pop(engine_id, None)
            lock = self._start_locks.setdefault(engine_id, threading.Lock())
        with lock:
            with self._lock:
                w = self.workers.get(engine_id)
                if w and w.proc.poll() is None:
                    return w.client
            return self._start(engine_id)

    def _start(self, engine_id: str) -> WorkerClient:
        e = self.get(engine_id)
        if not self.env_installed(engine_id):
            raise PodsmithError("ENGINE_NOT_INSTALLED", f"Engine '{engine_id}' is not installed", 409)
        token = os.urandom(16).hex()
        cmd = self._uv("run", "--project", str(e.dir), "--no-sync", e.entry, "--port", "0", "--token", token,
                       "--parent-pid", str(os.getpid()))
        log_file = open(self.cfg.sub("logs") / f"worker-{engine_id}.log", "a", encoding="utf-8")  # noqa: SIM115
        log_file.write(f"\n==== start {time.strftime('%Y-%m-%d %H:%M:%S')} ====\n")
        log_file.flush()
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=log_file, text=True, encoding="utf-8",
                                errors="replace", env=self._env(engine_id), creationflags=creationflags(),
                                cwd=str(e.dir))
        port: int | None = None
        deadline = time.time() + float(e.static.get("start_timeout_s", 300))
        assert proc.stdout is not None
        while time.time() < deadline:
            line = proc.stdout.readline()
            if not line:
                if proc.poll() is not None:
                    break
                continue
            log_file.write(line)
            log_file.flush()
            if line.startswith(READY_PREFIX):
                port = int(line[len(READY_PREFIX):].strip())
                break
        if port is None:
            kill_tree(proc.pid)
            raise PodsmithError("ENGINE_START_FAILED", f"Engine '{engine_id}' failed to start; see logs/worker-{engine_id}.log", 500)

        def pump() -> None:
            assert proc.stdout is not None
            for ln in proc.stdout:
                log_file.write(ln)
                log_file.flush()

        threading.Thread(target=pump, daemon=True, name=f"pump-{engine_id}").start()
        client = WorkerClient(engine_id, port, token)
        with self._lock:
            self.workers[engine_id] = WorkerProc(proc=proc, client=client)
        if e.manifest is None:
            try:
                e.manifest = EngineManifest.model_validate(client.manifest())
                self.set_state(engine_id, manifest=e.manifest.model_dump())
            except Exception:
                log.exception("manifest fetch failed for %s", engine_id)
        bus.publish("engine.status", engine=engine_id, status="running")
        log.info("worker %s started on port %s (pid %s)", engine_id, port, proc.pid)
        return client

    def stop(self, engine_id: str) -> None:
        with self._lock:
            w = self.workers.pop(engine_id, None)
        if not w:
            return
        w.client.shutdown()
        try:
            w.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            kill_tree(w.proc.pid)
        w.client.close()
        bus.publish("engine.status", engine=engine_id, status=self.status(engine_id))

    def stop_all(self) -> None:
        for engine_id in list(self.workers):
            try:
                self.stop(engine_id)
            except Exception:
                log.exception("failed stopping %s", engine_id)
