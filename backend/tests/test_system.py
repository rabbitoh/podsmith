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


def test_selftest_fixture_ships_with_the_backend() -> None:
    import json

    from podsmith.jobs.handlers.selftest import FIXTURE_ANCHOR, SELFTEST_TEXT

    assert FIXTURE_ANCHOR.exists(), "fixture voice must ship inside the package (packaged builds exclude tests/)"
    assert FIXTURE_ANCHOR.with_suffix(".txt").read_text(encoding="utf-8").strip() == SELFTEST_TEXT
    meta = json.loads(FIXTURE_ANCHOR.with_suffix(".json").read_text(encoding="utf-8"))
    assert meta["engine"] == "qwen3" and meta["text"] == SELFTEST_TEXT


def test_selftest_dialogue_only_engine_renders_a_scene(api: Api) -> None:
    from podsmith import services

    caps = services.get().registry.manifest("mock").capabilities
    saved = (caps.clone, caps.design, caps.tools)
    caps.clone, caps.design, caps.tools = False, False, []  # make the mock look like MOSS-TTSD
    try:
        job = api.post("/engines/mock/selftest")
        done = api.wait_job(job["job_id"], timeout=120)
    finally:
        caps.clone, caps.design, caps.tools = saved
    assert done["status"] == "done", done
    assert done["result"]["mode"] == "dialogue" and done["result"]["duration_ms"] > 1500


def test_debug_bundle_has_logs_and_no_secrets(api: Api, cfg: Config) -> None:
    import json
    import zipfile

    from podsmith.diagnostics import redact

    assert redact({"anthropic_api_key": "sk-x", "nested": [{"token": "t", "ok": 1}]}) == {
        "anthropic_api_key": "<redacted>", "nested": [{"token": "<redacted>", "ok": 1}]}
    (cfg.data_dir / "logs").mkdir(parents=True, exist_ok=True)
    (cfg.data_dir / "logs" / "worker-test.log").write_text("hello from a worker\n", encoding="utf-8")
    api.put("/settings", {"ollama_api_token": "should-not-leak"})
    r = api.post("/system/debug-bundle")
    with zipfile.ZipFile(r["path"]) as z:
        names = set(z.namelist())
        assert {"system.json", "engines.json", "settings.json", "failed_jobs.json", "logs/worker-test.log"} <= names
        assert "should-not-leak" not in z.read("settings.json").decode()
        assert json.loads(z.read("system.json"))["health"]["status"] == "ok"
        assert not any(n.endswith((".wav", ".mp3", ".db")) for n in names)


def test_selftest_tools_engine_transcribes_the_fixture(api: Api, cfg: Config) -> None:
    import json

    from podsmith import services
    from podsmith.jobs.handlers.selftest import SELFTEST_TEXT

    # the mock transcriber reads a sidecar next to the audio; the real tools engine runs Whisper on the fixture
    out = cfg.data_dir / "cache" / "selftest" / "mock"
    out.mkdir(parents=True, exist_ok=True)
    (out / "selftest_anchor.wav.mock.json").write_text(json.dumps({"text": SELFTEST_TEXT}), encoding="utf-8")
    caps = services.get().registry.manifest("mock").capabilities
    saved = caps.clone
    caps.clone = False  # tools-only, like the real tools engine
    try:
        done = api.wait_job(api.post("/engines/mock/selftest")["job_id"], timeout=120)
        (out / "selftest_anchor.wav.mock.json").write_text(json.dumps({"text": "something else entirely"}), encoding="utf-8")
        bad = api.wait_job(api.post("/engines/mock/selftest")["job_id"], timeout=120)
    finally:
        caps.clone = saved
    assert done["status"] == "done", done
    assert done["result"]["wer"] == 0.0 and done["result"]["words"] > 5
    assert bad["status"] == "failed" and "transcription check failed" in bad["error"]


def test_selftest_design_only_engine_passes_on_design(api: Api) -> None:
    from podsmith import services

    caps = services.get().registry.manifest("mock").capabilities
    saved = (caps.clone, caps.dialogue_native, caps.tools)
    caps.clone, caps.dialogue_native, caps.tools = False, False, []  # design only, like Maya1
    try:
        done = api.wait_job(api.post("/engines/mock/selftest")["job_id"], timeout=120)
    finally:
        caps.clone, caps.dialogue_native, caps.tools = saved
    assert done["status"] == "done", done
    assert done["result"]["mode"] == "design" and done["result"]["duration_ms"] > 1000 and done["result"]["url"]
