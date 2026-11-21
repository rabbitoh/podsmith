from __future__ import annotations

import sqlite3

from conftest import Api

from podsmith.config import Config


def test_health_is_open(api: Api) -> None:
    r = api.c.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_auth_required(api: Api) -> None:
    r = api.c.get("/api/v1/settings")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "UNAUTHORIZED"


def test_schema_created(api: Api, cfg: Config) -> None:
    conn = sqlite3.connect(cfg.db_path)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for t in ("voices", "voice_clips", "projects", "speakers", "lines", "takes", "assets", "timeline_items",
              "sources", "ai_runs", "jobs", "exports", "settings", "files"):
        assert t in tables


def test_settings_roundtrip(api: Api) -> None:
    s = api.get("/settings")
    assert s["mastering_presets"]["podcast"]["lufs"] == -16.0
    api.put("/settings", {"audition_text": "Hello"})
    assert api.get("/settings")["audition_text"] == "Hello"


def test_engines_discovered(api: Api) -> None:
    ids = {e["id"] for e in api.get("/engines")}
    assert "mock" in ids


def test_mock_selftest_job(api: Api) -> None:
    job = api.post("/engines/mock/selftest")
    done = api.wait_job(job["job_id"], timeout=120)
    assert done["status"] == "done", done
    assert done["result"]["duration_ms"] > 500
