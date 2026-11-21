"""Per-engine GPU check (MASTER_PROMPT §11.2): three fixed sentences with the fixture voice, through the backend.

Each clone engine renders the sentences via the real pipeline (worker -> ingest -> Whisper QA). Asserts QA passes
(WER <= 0.2) and records load time, RTF and peak VRAM. Writes qa/engine-gpu.json.

    uv run --project backend python scripts/engine-gpu-check.py [--engines qwen3,voxcpm2,chatterbox]
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))

SENTENCES = [
    "G'day everyone, and welcome back to the show.",
    "We drove up the coast on Friday afternoon, and the traffic was shocking the whole way.",
    "Did you still manage to get a swim in before the sun went down?",
]
MAX_WER = 0.2


class VramSampler:
    """Whole-card peak memory (nvidia-smi) while an engine runs."""

    def __init__(self) -> None:
        self.peak = 0
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        from podsmith.engines.gpu_manager import query_gpu

        while not self._stop.is_set():
            g = query_gpu()
            if g:
                self.peak = max(self.peak, int(g["vram_used_mb"]))
            self._stop.wait(0.5)

    def __enter__(self) -> VramSampler:
        self._t.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        self._t.join(2)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engines", default="qwen3,voxcpm2,chatterbox")
    ap.add_argument("--data-dir", default="D:/Podsmith-qa/gpu-check")
    ap.add_argument("--models-dir", default="D:/Podsmith/models")
    args = ap.parse_args()

    from podsmith import services
    from podsmith.app import create_app
    from podsmith.config import Config, repo_root
    from podsmith.db import seed
    from podsmith.jobs.handlers.selftest import FIXTURE_ANCHOR
    from podsmith.jobs.handlers.synthesize import clone_model, run_qa, synthesize_text
    from podsmith.util.hashing import sha256_file
    from podsmith_engine_sdk.protocol import VoiceRef

    cfg = Config(data_dir=Path(args.data_dir), port=0, token="gpu", resources=repo_root(),
                 models_dir_override=Path(args.models_dir))
    create_app(cfg, start_scheduler=False)
    state = seed.get_setting("engine_state", {}) or {}
    for e in ("qwen3", "voxcpm2", "chatterbox", "tools"):
        state.setdefault(e, {})["models_ready"] = True
    seed.put_settings({"engine_state": state, "tools_engine": "tools"})
    s = services.get()
    anchor = VoiceRef(anchor_path=str(FIXTURE_ANCHOR), anchor_sha=sha256_file(FIXTURE_ANCHOR),
                      anchor_transcript=FIXTURE_ANCHOR.with_suffix(".txt").read_text(encoding="utf-8").strip())
    out_root = cfg.sub("gpu-check")
    report: dict[str, object] = {"sentences": SENTENCES, "max_wer": MAX_WER, "engines": {}}
    failed = False
    try:
        for engine in args.engines.split(","):
            s.gpu.unload_all()  # each engine measured on its own
            print(f"== {engine}", flush=True)
            entry: dict[str, object] = {"lines": []}
            with VramSampler() as vram:
                t0 = time.time()
                s.gpu.ensure(engine, clone_model(s, engine))
                entry["load_s"] = round(time.time() - t0, 1)
                total_audio = total_synth = 0.0
                for i, text in enumerate(SENTENCES):
                    out = out_root / f"{engine}_{i}.wav"
                    res = synthesize_text(s, engine, anchor, text, None, 1000 + i, out)
                    qa, _ = run_qa(s, engine, text, res["audio"], out, 1.0)
                    total_audio += res["duration_ms"] / 1000
                    total_synth += res["elapsed_s"]
                    line = {"text": text, "wer": qa.wer, "passed": qa.passed and (qa.wer or 0) <= MAX_WER,
                            "reasons": qa.reasons, "transcript": qa.transcript,
                            "seconds": round(res["elapsed_s"], 2), "audio_s": round(res["duration_ms"] / 1000, 2)}
                    entry["lines"].append(line)  # type: ignore[union-attr]
                    print(f"   {i}: WER {qa.wer} passed={line['passed']} {qa.transcript!r}", flush=True)
            entry["rtf"] = round(total_synth / max(total_audio, 0.01), 3)
            entry["peak_vram_mb"] = vram.peak
            entry["passed"] = all(ln["passed"] for ln in entry["lines"])  # type: ignore[union-attr]
            failed |= not entry["passed"]
            report["engines"][engine] = entry  # type: ignore[index]
            print(f"   load {entry['load_s']} s · RTF {entry['rtf']} · peak {vram.peak} MiB · passed={entry['passed']}",
                  flush=True)
    finally:
        s.gpu.unload_all()
        s.registry.stop_all()
    (ROOT / "qa" / "engine-gpu.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
