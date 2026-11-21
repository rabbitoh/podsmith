"""Real-engine scene check (MASTER_PROMPT §12 Phase 11): render a 4-turn, 2-speaker scene through the app.

Backend -> moss_ttsd worker -> ingest -> tools transcription -> turn alignment -> QA -> timeline. Uses two existing
voices from the data dir (default: the stress-test library, which has Qwen3-designed voices).

    uv run --project backend python scripts/scene-moss.py [--voices Mia,Jack]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))

from fastapi.testclient import TestClient  # noqa: E402

from podsmith.config import Config, repo_root  # noqa: E402

TOKEN = "scene"
SCRIPT = """MIA: So I finally tried that new laneway cafe everyone keeps talking about.
JACK: And? Was it actually worth the queue, or is it just hype?
MIA: Honestly, the flat white was the best I've had in months. Smooth, not bitter at all.
JACK: Right, that settles it. We're going there before work tomorrow.
"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="D:/Podsmith-qa/stress")
    ap.add_argument("--models-dir", default="D:/Podsmith/models")
    ap.add_argument("--voices", default="Mia,Jack")
    ap.add_argument("--seed", type=int, default=1234)
    args = ap.parse_args()

    from podsmith.app import create_app
    from podsmith.db import seed

    cfg = Config(data_dir=Path(args.data_dir), port=0, token=TOKEN, resources=repo_root(),
                 models_dir_override=Path(args.models_dir))
    app = create_app(cfg)
    state = seed.get_setting("engine_state", {}) or {}
    for e in ("moss_ttsd", "tools", "qwen3"):
        state.setdefault(e, {})["models_ready"] = True
    seed.put_settings({"engine_state": state, "tools_engine": "tools"})
    h = {"Authorization": f"Bearer {TOKEN}"}
    with TestClient(app) as c:
        def call(method: str, p: str, body=None):  # noqa: ANN001, ANN202
            r = c.request(method, f"/api/v1{p}", json=body, headers=h)
            if r.status_code >= 400:
                raise RuntimeError(r.text)
            return r.json()

        names = args.voices.split(",")
        # the stress library also holds mock-designed voices with the same names (synthetic babble anchors):
        # use the newest voice of each name made by a real engine
        real = [v for v in call("GET", "/voices") if v.get("design_engine") not in (None, "mock")]
        real.sort(key=lambda v: v.get("created_at") or "")
        lib = {v["name"]: v["id"] for v in real}
        missing = [n for n in names if n not in lib]
        if missing:
            raise SystemExit(f"no real-engine voice named {missing}")
        speakers = [{"name": n.upper(), "voice_id": lib[n]} for n in names]
        p = call("POST", "/projects", {"name": f"MOSS scene {time.strftime('%H%M%S')}", "type": "dialogue",
                                       "speakers": speakers})
        pid = p["id"]
        call("POST", f"/projects/{pid}/import-script/json", {"content": SCRIPT, "commit": True})
        lines = call("GET", f"/projects/{pid}/lines")
        ids = [ln["id"] for ln in lines]
        check = call("POST", f"/projects/{pid}/scenes/check", {"line_ids": ids})
        if not check["ok"]:
            raise SystemExit(f"scene check failed: {check}")
        t0 = time.time()
        res = call("POST", f"/projects/{pid}/scenes", {"line_ids": ids, "engine": "moss_ttsd", "seed": args.seed})
        while True:
            job = call("GET", f"/jobs/{res['job_id']}")
            if job["status"] in ("done", "failed", "cancelled"):
                break
            time.sleep(1)
        report: dict[str, object] = {"job_status": job["status"], "wall_s": round(time.time() - t0, 1)}
        if job["status"] != "done":
            report["error"] = job.get("error")
        else:
            sc = call("GET", f"/projects/{pid}/scenes")["scenes"][0]
            tl = call("GET", f"/projects/{pid}/timeline")
            report.update(scene_id=sc["id"], valid=sc["valid"], duration_ms=sc["duration_ms"], path=sc["path"],
                          segments_source=sc["segments_source"], qa=sc["qa"],
                          segments=[{k: s[k] for k in ("line_id", "start_ms", "end_ms")} for s in sc["segments"]],
                          timeline_scenes=len(tl["scenes"]),
                          engine_state=seed.get_setting("engine_state", {}).get("moss_ttsd", {}).get("measured"))
    print(json.dumps(report, indent=2, default=str))
    (ROOT / "qa" / "scene-moss.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
