"""Long-form stress test (MASTER_PROMPT §12 Phase 10): ~1,800-line, 4-speaker, 2-hour project end to end.

Usage:
    uv run --project backend python scripts/stress-2h.py --engine mock            # fast pipeline test
    uv run --project backend python scripts/stress-2h.py --engine qwen3 --lines 120  # real-engine sample
"""

from __future__ import annotations

import argparse
import ctypes
import json
import random
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))

from fastapi.testclient import TestClient  # noqa: E402

from podsmith.config import Config, repo_root  # noqa: E402

TOKEN = "stress"
WORDS = ("so honestly the thing about coffee in melbourne is that everyone has an opinion and nobody agrees which "
         "makes it the perfect topic for a long conversation about history culture and the best little laneway cafes").split()


def peak_rss_mb() -> float:
    if sys.platform != "win32":
        import resource

        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024

    class PMC(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong), ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t)]

    pmc = PMC()
    pmc.cb = ctypes.sizeof(PMC)
    k32 = ctypes.windll.kernel32
    k32.GetCurrentProcess.restype = ctypes.c_void_p
    psapi = ctypes.windll.psapi
    psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(PMC), ctypes.c_ulong]
    psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb)
    return pmc.PeakWorkingSetSize / 2**20


def make_script(n_lines: int, speakers: list[str], seed: int = 7) -> str:
    rng = random.Random(seed)
    out = []
    count = 0
    chapter = 1
    while count < n_lines:
        if count % 150 == 0:
            out.append(f"# Chapter: Part {chapter}")
            chapter += 1
            if chapter == 2:
                out.append("{music: theme fade=2s}")
        spk = speakers[count % len(speakers)] if rng.random() > 0.3 else rng.choice(speakers)
        n = rng.randint(8, 30)
        text = " ".join(rng.choice(WORDS) for _ in range(n)).capitalize() + rng.choice([".", "?", "!", "."])
        mods = []
        if rng.random() < 0.15:
            mods.append(rng.choice(["excited, 0.8", "calm", "sarcastic", "serious"]))
        if rng.random() < 0.05:
            mods.append("over -250ms")
        out.append(f"{spk}{' (' + ', '.join(mods) + ')' if mods else ''}: {text}")
        count += 1
        if rng.random() < 0.08 and count < n_lines:
            other = rng.choice([s for s in speakers if s != spk])
            out.append(f"{other} (bc): {rng.choice(['yeah', 'mm-hm', 'right', 'totally'])}")
            count += 1
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="mock")
    ap.add_argument("--lines", type=int, default=1800)
    ap.add_argument("--data-dir", default="D:/Podsmith-qa/stress")
    ap.add_argument("--models-dir", default="D:/Podsmith/models")
    ap.add_argument("--kill-test", action="store_true", help="restart the app mid-render to test resume")
    args = ap.parse_args()

    from podsmith.app import create_app
    from podsmith.db import seed

    cfg = Config(data_dir=Path(args.data_dir), port=0, token=TOKEN, resources=repo_root(),
                 models_dir_override=Path(args.models_dir))
    app = create_app(cfg)
    state = seed.get_setting("engine_state", {}) or {}
    for e in ("qwen3", "tools", "voxcpm2", "chatterbox"):
        state.setdefault(e, {})["models_ready"] = True
    seed.put_settings({"engine_state": state, "tools_engine": "mock" if args.engine == "mock" else "tools"})
    h = {"Authorization": f"Bearer {TOKEN}"}
    report: dict[str, object] = {"engine": args.engine, "lines_requested": args.lines}
    with TestClient(app) as c:
        def post(p: str, body=None):  # noqa: ANN001, ANN202
            r = c.post(f"/api/v1{p}", json=body or {}, headers=h)
            if r.status_code >= 400:
                raise RuntimeError(r.text)
            return r.json()

        def get(p: str):  # noqa: ANN202
            return c.get(f"/api/v1{p}", headers=h).json()

        def wait(job_id: str):  # noqa: ANN202
            while True:
                j = get(f"/jobs/{job_id}")
                if j["status"] in ("done", "failed", "cancelled"):
                    return j
                time.sleep(0.25)

        t0 = time.time()
        voices = []
        for name in ("Mia", "Jack", "Priya", "Tom"):
            j = wait(post("/voices/design", {"description": f"Australian voice {name}", "engine": args.engine if args.engine != "chatterbox" else "qwen3", "n": 1})["job_id"])
            voices.append(post(f"/voices/design/{j['id']}/save", {"candidate_index": 0, "name": name, "default_engine": args.engine})["voice"]["id"])
        speakers = ["MIA", "JACK", "PRIYA", "TOM"]
        p = post("/projects", {"name": f"Stress {args.lines}", "type": "podcast",
                               "speakers": [{"name": s, "voice_id": v} for s, v in zip(speakers, voices, strict=True)]})
        pid = p["id"]
        script = make_script(args.lines, speakers)
        t_import = time.time()
        res = post(f"/projects/{pid}/import-script/json", {"content": script, "commit": True})
        report["import_s"] = round(time.time() - t_import, 2)
        report["lines_inserted"] = res["inserted"]
        t_render = time.time()
        r = post(f"/projects/{pid}/render", {})
        report["render_queued"] = r["queued"]

        last = time.time()
        while True:
            pending = get(f"/jobs?status=queued,running&project_id={pid}&limit=100000")
            if not pending:
                break
            if time.time() - last > 30:
                print(f"  {len(pending)} jobs left…", flush=True)
                last = time.time()
            time.sleep(1)
        report["render_s"] = round(time.time() - t_render, 1)
        lines = get(f"/projects/{pid}/lines")
        speech = [ln for ln in lines if ln["kind"] in ("speech", "backchannel")]
        report["lines_ready"] = sum(1 for ln in speech if ln["status"] == "ready")
        report["lines_failed"] = [ln["status"] for ln in speech if ln["status"] != "ready"][:20]
        tl = get(f"/projects/{pid}/timeline")
        report["timeline_s"] = round(tl["duration_ms"] / 1000, 1)
        t_exp = time.time()
        exp = wait(post(f"/projects/{pid}/export", {"preset": "podcast_mp3", "options": {"formats": ["mp3", "wav"], "subtitles": ["srt"]}})["job_id"])
        report["export_s"] = round(time.time() - t_exp, 1)
        report["export_status"] = exp["status"]
        if exp["status"] == "done":
            report["mix"] = exp["result"]["report"]
        else:
            report["export_error"] = exp["error"]
        report["total_s"] = round(time.time() - t0, 1)
        report["peak_rss_mb"] = round(peak_rss_mb(), 1)
        report["threads"] = threading.active_count()
    print(json.dumps(report, indent=2))
    (ROOT / "qa" / "listening").mkdir(parents=True, exist_ok=True)
    (ROOT / "qa" / f"stress-{args.engine}-{args.lines}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
