from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from podsmith.config import Config, repo_root

TOKEN = "test-token"


class Api:
    def __init__(self, client: TestClient):
        self.c = client

    def _h(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {TOKEN}"}

    def get(self, path: str, **kw: Any) -> Any:
        r = self.c.get(f"/api/v1{path}", headers=self._h(), **kw)
        assert r.status_code < 400, r.text
        return r.json()

    def post(self, path: str, json: Any = None, **kw: Any) -> Any:
        r = self.c.post(f"/api/v1{path}", json=json, headers=self._h(), **kw)
        assert r.status_code < 400, r.text
        return r.json()

    def patch(self, path: str, json: Any = None) -> Any:
        r = self.c.patch(f"/api/v1{path}", json=json, headers=self._h())
        assert r.status_code < 400, r.text
        return r.json()

    def put(self, path: str, json: Any = None) -> Any:
        r = self.c.put(f"/api/v1{path}", json=json, headers=self._h())
        assert r.status_code < 400, r.text
        return r.json()

    def delete(self, path: str) -> Any:
        r = self.c.delete(f"/api/v1{path}", headers=self._h())
        assert r.status_code < 400, r.text
        return r.json()

    def raw(self, method: str, path: str, **kw: Any) -> Any:
        return self.c.request(method, f"/api/v1{path}", headers=self._h(), **kw)

    def wait_job(self, job_id: str, timeout: float = 60) -> dict[str, Any]:
        deadline = time.time() + timeout
        while time.time() < deadline:
            job = self.get(f"/jobs/{job_id}")
            if job["status"] in ("done", "failed", "cancelled"):
                return job
            time.sleep(0.05)
        raise AssertionError(f"job {job_id} did not finish: {job}")

    def wait_idle(self, project_id: str | None = None, timeout: float = 120) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            q = "?status=queued,running" + (f"&project_id={project_id}" if project_id else "")
            if not self.get(f"/jobs{q}"):
                return
            time.sleep(0.05)
        raise AssertionError("queue did not drain")


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    return Config(data_dir=tmp_path / "data", port=0, token=TOKEN, resources=repo_root())


@pytest.fixture
def api(cfg: Config) -> Iterator[Api]:
    from podsmith.app import create_app
    from podsmith.db import seed

    app = create_app(cfg)
    seed.put_settings({"tools_engine": "mock", "default_engine": "mock",
                       "engine_state": {"mock": {"models_ready": True}}})
    with TestClient(app) as client:
        yield Api(client)
