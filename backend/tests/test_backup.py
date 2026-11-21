from __future__ import annotations

from pathlib import Path

from conftest import Api
from test_flow import SCRIPT, _make_project


def test_backup_restore_roundtrip(api: Api) -> None:
    pid, _ = _make_project(api)
    api.post(f"/projects/{pid}/import-script/json", {"content": SCRIPT, "commit": True})
    api.post(f"/projects/{pid}/render", {})
    api.wait_idle(pid)
    before_lines = api.get(f"/projects/{pid}/lines")
    before_tl = api.get(f"/projects/{pid}/timeline")
    voices_before = len(api.get("/voices"))

    b = api.post(f"/projects/{pid}/backup")
    data = Path(b["path"]).read_bytes()
    r = api.raw("POST", "/projects/restore", files=[("file", ("ep.podsmith", data, "application/zip"))])
    assert r.status_code == 200, r.text
    new = r.json()
    assert new["name"].endswith("(restored)")
    # voices reused by anchor hash, not duplicated
    assert len(api.get("/voices")) == voices_before
    after = api.get(f"/projects/{new['id']}/lines")
    assert [(ln["kind"], ln["text"]) for ln in after] == [(ln["kind"], ln["text"]) for ln in before_lines]
    assert all(ln["status"] == "ready" for ln in after if ln["kind"] in ("speech", "backchannel"))
    bc = next(ln for ln in after if ln["kind"] == "backchannel")
    assert bc["parent_line_id"] in {ln["id"] for ln in after}
    tl = api.get(f"/projects/{new['id']}/timeline")
    # gap jitter is seeded by line id (new ids on restore) so timing may shift by at most ±70 ms per clip
    assert abs(tl["duration_ms"] - before_tl["duration_ms"]) <= 140 * len(tl["clips"])
    assert len(tl["clips"]) == len(before_tl["clips"])
