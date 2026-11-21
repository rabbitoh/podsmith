"""Hot-path queries must use an index (MASTER_PROMPT §12 Phase 10: DB indices verified with EXPLAIN QUERY PLAN).

A 2-hour project has ~1,800 lines, several thousand takes and jobs; a full table scan on any of these runs on every
render poll or timeline rebuild."""

from __future__ import annotations

import pytest
from conftest import Api

HOT_QUERIES = {
    "lines by project": ("SELECT * FROM lines WHERE project_id=? ORDER BY sort, rowid", ("p",)),
    "line by id": ("SELECT * FROM lines WHERE id=?", ("l",)),
    "next sort": ("SELECT MIN(sort) AS s FROM lines WHERE project_id=? AND sort > ?", ("p", 1.0)),
    "lines by status": ("SELECT id FROM lines WHERE project_id=? AND status=?", ("p", "ready")),
    "takes by line": ("SELECT * FROM takes WHERE line_id=? ORDER BY created_at DESC", ("l",)),
    "take by hash": ("SELECT * FROM takes WHERE line_id=? AND input_hash=? ORDER BY created_at DESC LIMIT 1", ("l", "h")),
    "take counts": ("SELECT line_id, COUNT(*) AS n FROM takes WHERE line_id IN (SELECT id FROM lines WHERE project_id=?)"
                    " GROUP BY line_id", ("p",)),
    "selected takes": ("SELECT t.* FROM takes t JOIN lines l ON l.selected_take_id = t.id WHERE l.project_id=?", ("p",)),
    "speakers by project": ("SELECT * FROM speakers WHERE project_id=? ORDER BY sort, rowid", ("p",)),
    "timeline items": ("SELECT * FROM timeline_items WHERE project_id=?", ("p",)),
    "next queued job": ("SELECT * FROM jobs WHERE status='queued' AND type IN (?) ORDER BY priority ASC, created_at ASC LIMIT 1",
                        ("synthesize",)),
    "pending jobs for project": ("SELECT * FROM jobs WHERE status IN ('queued','running') AND project_id=?", ("p",)),
    "job by id": ("SELECT * FROM jobs WHERE id = ?", ("j",)),
}


@pytest.mark.parametrize("name", sorted(HOT_QUERIES))
def test_hot_query_uses_index(api: Api, name: str) -> None:
    from podsmith.db import database

    sql, args = HOT_QUERIES[name]
    with database.connect() as conn:
        plan = [str(r["detail"]) for r in conn.execute(f"EXPLAIN QUERY PLAN {sql}", args).fetchall()]
    scans = [d for d in plan if d.startswith("SCAN ") and "USING" not in d]
    assert not scans, f"{name}: full scan in plan {plan}"
