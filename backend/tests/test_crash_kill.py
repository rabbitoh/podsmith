"""Force-kill resume (MASTER_PROMPT §12 Phase 10): a real backend process is killed mid-render and mid-export,
restarted on the same data dir, and must finish with exactly one take per line and one export."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

TOKEN = "kill-token"
BACKEND_DIR = Path(__file__).resolve().parents[1]
N_LINES = 80


class Backend:
    """A real `podsmith.main` process (uvicorn), so a kill is as abrupt as a crash."""

    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.proc: subprocess.Popen[str] | None = None
        self.http: httpx.Client | None = None

    def start(self) -> None:
        env = {k: v for k, v in os.environ.items() if k != "PODSMITH_PORT"}
        env.update({"PODSMITH_DATA_DIR": str(self.data_dir), "PODSMITH_TOKEN": TOKEN, "PYTHONUNBUFFERED": "1"})
        self.proc = subprocess.Popen([sys.executable, "-m", "podsmith.main"], cwd=BACKEND_DIR, env=env,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        assert self.proc.stdout is not None
        port = 0
        deadline = time.time() + 60
        while time.time() < deadline and not port:
            line = self.proc.stdout.readline()
            if not line and self.proc.poll() is not None:
                raise AssertionError(f"backend exited with {self.proc.returncode}")
            if line.startswith("PODSMITH_BACKEND_READY port="):
                port = int(line.strip().split("=", 1)[1])
        assert port, "backend did not announce its port"
        self.http = httpx.Client(base_url=f"http://127.0.0.1:{port}/api/v1",
                                 headers={"Authorization": f"Bearer {TOKEN}"}, timeout=30)
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                if self.http.get("/health").status_code == 200:
                    return
            except httpx.TransportError:
                pass
            time.sleep(0.1)
        raise AssertionError("backend never became healthy")

    def kill(self) -> None:
        """Hard kill (TerminateProcess / SIGKILL): no shutdown hooks run."""
        if self.http:
            self.http.close()
            self.http = None
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(timeout=30)

    def call(self, method: str, path: str, body: Any = None) -> Any:
        assert self.http is not None
        r = self.http.request(method, path, json=body)
        assert r.status_code < 400, r.text
        return r.json()

    def wait(self, cond: Any, timeout: float, what: str) -> Any:
        deadline = time.time() + timeout
        while time.time() < deadline:
            v = cond()
            if v:
                return v
            time.sleep(0.1)
        raise AssertionError(f"timed out waiting for {what}")

    def job(self, job_id: str) -> dict[str, Any]:
        return self.call("GET", f"/jobs/{job_id}")

    def pending(self, pid: str) -> list[dict[str, Any]]:
        return self.call("GET", f"/jobs?status=queued,running&project_id={pid}&limit=100000")


@pytest.fixture
def backend(tmp_path: Path) -> Iterator[Backend]:
    b = Backend(tmp_path / "data")
    b.start()
    yield b
    b.kill()


def _script(n: int) -> str:
    words = ["so", "the", "thing", "about", "the", "swell", "this", "morning", "is", "that", "nobody", "expected", "it", "to", "be", "quite", "this", "big"]
    out = ["# Chapter: One"]
    for i in range(n):
        spk = "MIA" if i % 2 == 0 else "JACK"
        out.append(f"{spk}: Line {i + 1}, " + " ".join(words[(i % 5) : (i % 5) + 10]) + ".")
    return "\n".join(out)


def _setup_project(b: Backend) -> str:
    b.call("PUT", "/settings", {"tools_engine": "mock", "default_engine": "mock",
                                "engine_state": {"mock": {"models_ready": True}}})
    voices = []
    for name in ("Mia", "Jack"):
        job = b.call("POST", "/voices/design", {"description": f"Australian voice {name}", "engine": "mock", "n": 1})
        done = b.wait(lambda j=job: (x := b.job(j["job_id"]))["status"] in ("done", "failed") and x, 60, "design")
        assert done["status"] == "done", done
        saved = b.call("POST", f"/voices/design/{job['job_id']}/save", {"candidate_index": 0, "name": name})
        voices.append(saved["voice"]["id"])
    p = b.call("POST", "/projects", {"name": "Crash Test", "type": "podcast",
                                     "speakers": [{"name": "MIA", "voice_id": voices[0]},
                                                  {"name": "JACK", "voice_id": voices[1]}]})
    b.call("POST", f"/projects/{p['id']}/import-script/json", {"content": _script(N_LINES), "commit": True})
    return str(p["id"])


def _ready(b: Backend, pid: str) -> int:
    return sum(1 for ln in b.call("GET", f"/projects/{pid}/lines") if ln["status"] == "ready")


def test_force_kill_mid_render_and_mid_export_resumes(backend: Backend) -> None:
    b = backend
    pid = _setup_project(b)

    # --- kill mid-render
    assert b.call("POST", f"/projects/{pid}/render", {})["queued"] == N_LINES
    b.wait(lambda: _ready(b, pid) >= 10, 120, "first renders")
    assert b.pending(pid), "render finished before the kill; nothing was interrupted"
    b.kill()
    b.start()
    b.wait(lambda: not b.pending(pid), 300, "render to resume and drain")
    lines = [ln for ln in b.call("GET", f"/projects/{pid}/lines") if ln["kind"] == "speech"]
    assert len(lines) == N_LINES
    assert all(ln["status"] == "ready" for ln in lines), [(ln["text"][:12], ln["status"]) for ln in lines if ln["status"] != "ready"]
    take_counts = {ln["id"]: len(b.call("GET", f"/lines/{ln['id']}/takes")) for ln in lines}
    assert set(take_counts.values()) == {1}, f"duplicate takes after resume: {take_counts}"

    # --- kill mid-export
    job = b.call("POST", f"/projects/{pid}/export", {"preset": "podcast_mp3"})
    b.wait(lambda: (j := b.job(job["job_id"]))["status"] == "running" and (j.get("progress") or 0) > 0.02, 120, "export start")
    assert b.job(job["job_id"])["status"] == "running", "export finished before the kill; nothing was interrupted"
    b.kill()
    b.start()
    done = b.wait(lambda: (j := b.job(job["job_id"]))["status"] in ("done", "failed", "cancelled") and j, 300, "export resume")
    assert done["status"] == "done", done
    exports = b.call("GET", f"/projects/{pid}/exports")
    assert len(exports) == 1, exports
    for out in done["result"]["outputs"]:
        assert Path(out["path"]).exists(), out
    folders = [d for d in (b.data_dir / "projects" / pid / "exports").iterdir() if d.is_dir()]
    assert len(folders) == 1, f"partial export folders left behind: {folders}"
    assert not any(f.name.startswith(".tmp") for f in folders[0].iterdir())
