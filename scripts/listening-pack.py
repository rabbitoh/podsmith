"""Render listening packs with the real engines (MASTER_PROMPT §0 rule 9, §11.3).

Usage (from repo root):
    uv run --project backend python scripts/listening-pack.py --phase 04 [--engine qwen3]

Uses a separate QA data dir (D:/Podsmith-qa by default) so test voices never appear in the user's library,
but shares downloaded models with the main data dir.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))

from fastapi.testclient import TestClient  # noqa: E402

from podsmith.audio.loudness import integrated_lufs  # noqa: E402
from podsmith.config import Config, repo_root  # noqa: E402

TOKEN = "qa"
DIALOGUE = """# Chapter: Cold open
MIA: G'day everyone, and welcome back to Arvo Chats, the show where we talk about whatever's on our minds.
JACK (excited, 0.7): Mate, I've got a ripper of a story for you today. You won't believe it.
MIA: Go on then, I'm all ears. Is this about the surf trip?
JACK: It is! So we drove up to Byron on Friday arvo, right, and the traffic was absolutely shocking.
MIA (bc): oh no
JACK: Four hours to do what should've been two. By the time we got there, the sun was going down.
MIA: Did you still get a paddle in before dark?
JACK: Just a quick one. The water was freezing, but honestly, it was worth every second.
MIA: I love that. There's nothing like the first surf of a trip, is there?
JACK: Nothing at all. Anyway, Saturday morning is where it gets interesting.
# Chapter: The big wave
JACK: We're out the back at six a.m., the swell's building, and this massive set rolls in.
MIA (surprised, 0.6): How big are we talking?
JACK: Easily eight foot. Maybe more. Everyone else just paddled for the shoulder.
MIA: And you, being you, went straight for it.
JACK (over -250ms): Straight for it! I'm committed, I'm up, I'm flying down the face…
MIA: And then?
JACK: And then I completely nosedived. Full washing machine. Lost my board and everything.
MIA: [laugh] I knew there was a catch. Were you okay?
JACK: Bruised ego, mostly. A local bloke paddled my board back to me with a massive grin.
MIA: That's the best part. Alright, after the break, we're talking about the worst coffee in Australia.
"""


def client_for(data_dir: Path, models_dir: Path) -> TestClient:
    from podsmith.app import create_app
    from podsmith.db import seed

    cfg = Config(data_dir=data_dir, port=0, token=TOKEN, resources=repo_root(), models_dir_override=models_dir)
    app = create_app(cfg)
    state = seed.get_setting("engine_state", {}) or {}
    for e in ("qwen3", "tools", "voxcpm2", "chatterbox", "moss_ttsd"):
        state.setdefault(e, {})["models_ready"] = True
    seed.put_settings({"engine_state": state, "tools_engine": "tools"})
    return TestClient(app)


class Api:
    def __init__(self, c: TestClient):
        self.c = c
        self.h = {"Authorization": f"Bearer {TOKEN}"}

    def get(self, p: str):  # noqa: ANN201
        r = self.c.get(f"/api/v1{p}", headers=self.h)
        r.raise_for_status()
        return r.json()

    def post(self, p: str, body=None):  # noqa: ANN001, ANN201
        r = self.c.post(f"/api/v1{p}", json=body or {}, headers=self.h)
        if r.status_code >= 400:
            raise RuntimeError(r.text)
        return r.json()

    def wait(self, job_id: str, timeout: float = 3600):  # noqa: ANN201
        t0 = time.time()
        while time.time() - t0 < timeout:
            j = self.get(f"/jobs/{job_id}")
            if j["status"] in ("done", "failed", "cancelled"):
                if j["status"] != "done":
                    raise RuntimeError(f"job failed: {j['error']}")
                return j
            time.sleep(0.5)
        raise TimeoutError(job_id)

    def idle(self, pid: str, timeout: float = 7200) -> None:
        t0 = time.time()
        while time.time() - t0 < timeout:
            if not self.get(f"/jobs?status=queued,running&project_id={pid}"):
                return
            time.sleep(1)
        raise TimeoutError("render did not finish")


def design(api: Api, engine: str, description: str, name: str, out: Path, n: int = 3, accent: str = "en-AU") -> str:
    job = api.wait(api.post("/voices/design", {"description": description, "engine": engine, "n": n, "seed": 1000})["job_id"])
    for c in job["result"]["candidates"]:
        shutil.copyfile(c["path"], out / f"{name}-candidate-{c['index'] + 1}.wav")
    v = api.post(f"/voices/design/{job['id']}/save", {"candidate_index": 0, "name": name, "accent": accent,
                                                      "default_engine": engine})["voice"]
    return v["id"]


def report_file(path: Path) -> dict:
    x, sr = sf.read(str(path))
    return {"file": path.name, "seconds": round(len(x) / sr, 2), "lufs": round(integrated_lufs(x, sr), 2),
            "peak_dbfs": round(float(20 * np.log10(np.max(np.abs(x)) + 1e-12)), 2)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", default="04")
    ap.add_argument("--engine", default="qwen3")
    ap.add_argument("--data-dir", default="D:/Podsmith-qa")
    ap.add_argument("--models-dir", default="D:/Podsmith/models")
    ap.add_argument("--lines", type=int, default=0, help="limit dialogue lines (0 = all)")
    args = ap.parse_args()

    out = ROOT / "qa" / "listening" / f"phase-{args.phase}"
    out.mkdir(parents=True, exist_ok=True)
    data_dir = Path(args.data_dir)
    t_start = time.time()
    with client_for(data_dir, Path(args.models_dir)) as c:
        api = Api(c)
        timings: dict[str, float] = {}
        t0 = time.time()
        mia = design(api, args.engine, "A warm, friendly Australian woman in her thirties, clear and relaxed, natural "
                     "conversational pace, speaking with a natural Australian English accent.", "Mia", out)
        jack = design(api, args.engine, "An upbeat Australian man in his late twenties, slightly raspy, energetic and "
                      "laid-back, speaking with a broad natural Australian English accent.", "Jack", out)
        timings["design_two_voices_s"] = round(time.time() - t0, 1)

        p = api.post("/projects", {"name": f"QA phase {args.phase}", "type": "podcast",
                                   "speakers": [{"name": "MIA", "voice_id": mia}, {"name": "JACK", "voice_id": jack}]})
        script = DIALOGUE
        if args.lines:
            kept, count = [], 0
            for ln in DIALOGUE.splitlines():
                if ":" in ln and not ln.startswith("#"):
                    count += 1
                    if count > args.lines:
                        break
                kept.append(ln)
            script = "\n".join(kept)
        api.post(f"/projects/{p['id']}/import-script/json", {"content": script, "commit": True})
        t0 = time.time()
        r = api.post(f"/projects/{p['id']}/render", {})
        api.idle(p["id"])
        render_s = time.time() - t0
        lines = api.get(f"/projects/{p['id']}/lines")
        speech = [ln for ln in lines if ln["kind"] in ("speech", "backchannel")]
        audio_s = sum((ln["take"] or {}).get("duration_ms", 0) for ln in speech) / 1000
        timings.update({"render_lines": r["queued"], "render_wall_s": round(render_s, 1), "speech_audio_s": round(audio_s, 1),
                        "overall_rtf": round(render_s / max(1, audio_s), 3)})
        qa_rows = [{"text": ln["text"][:60], "status": ln["status"], "qa": (ln["take"] or {}).get("qa")} for ln in speech]
        exp = api.wait(api.post(f"/projects/{p['id']}/export", {"preset": "full_package"})["job_id"])
        files = []
        for o in exp["result"]["outputs"]:
            if o["kind"] in ("audio", "subtitles", "chapters"):
                dst = out / Path(o["path"]).name
                shutil.copyfile(o["path"], dst)
                files.append(dst.name)
        wav = next(out / f for f in files if f.endswith(".wav"))
        report = {
            "phase": args.phase, "engine": args.engine, "timings": timings, "mix": exp["result"]["report"],
            "master": report_file(wav), "lines": qa_rows,
            "qa_pass_rate": round(sum(1 for q in qa_rows if (q["qa"] or {}).get("passed")) / max(1, len(qa_rows)), 3),
            "engines": {e["id"]: e["measured"] for e in api.get("/engines")},
            "total_wall_s": round(time.time() - t_start, 1),
        }
        (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        (out / "README.md").write_text(
            f"# Listening pack — phase {args.phase} ({args.engine})\n\n"
            "Files:\n"
            "- `Mia-candidate-*.wav`, `Jack-candidate-*.wav`: voice design candidates (candidate 1 was saved).\n"
            f"- `{wav.name}` / `.mp3`: the full 20-line Australian dialogue, mastered to the podcast preset.\n"
            "- `.srt` / `.vtt` / `.chapters.json`: captions and chapters.\n\n"
            "Listen for:\n"
            "1. Do Mia and Jack sound **Australian** (not American)? Do they sound like two different people?\n"
            "2. Does each speaker keep the **same voice** across all their lines?\n"
            "3. Natural turn-taking: gaps feel conversational; the backchannel ('oh no') sits under Jack; the overlap "
            "('Straight for it!') cuts in slightly early.\n"
            "4. Any mispronunciations, cut-off words, artefacts or robotic delivery? Note the line.\n"
            "5. Loudness consistent between speakers; no clipping.\n\n"
            f"Automated numbers are in `report.json` (QA pass rate {report['qa_pass_rate'] * 100:.0f}%, "
            f"master {report['master']['lufs']} LUFS).\n", encoding="utf-8")
        print(json.dumps({k: report[k] for k in ("timings", "master", "qa_pass_rate", "total_wall_s")}, indent=2))


if __name__ == "__main__":
    main()
