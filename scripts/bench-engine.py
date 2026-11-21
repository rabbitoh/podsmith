"""Benchmark one engine directly (no backend): load time, per-line RTF, VRAM.

Usage: uv run --project engines/<engine> python scripts/bench-engine.py --engine qwen3 --anchor <wav> --transcript "<text>"
"""

from __future__ import annotations

import argparse
import importlib
import json
import time
from pathlib import Path

LINES = [
    "G'day everyone, and welcome back to the show.",
    "Mate, I've got a ripper of a story for you today, and honestly you won't believe it.",
    "So we drove up to Byron on Friday arvo, and the traffic was absolutely shocking the whole way.",
    "Did you still get a paddle in before dark?",
    "Bruised ego, mostly. A local bloke paddled my board back to me with a massive grin on his face.",
]

ADAPTERS = {
    "qwen3": ("qwen3_worker.adapter", "Qwen3Adapter"),
    "voxcpm2": ("voxcpm2_worker.adapter", "VoxCPM2Adapter"),
    "chatterbox": ("chatterbox_worker.adapter", "ChatterboxAdapter"),
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", required=True)
    ap.add_argument("--anchor", required=True)
    ap.add_argument("--transcript", default="")
    ap.add_argument("--out", default="D:/Podsmith-qa/bench")
    args = ap.parse_args()
    mod_name, cls_name = ADAPTERS[args.engine]
    from podsmith_engine_sdk import SynthRequest, VoiceRef

    adapter = getattr(importlib.import_module(mod_name), cls_name)()
    model = adapter.manifest.default_model
    t0 = time.time()
    lr = adapter.load(model)
    load_s = time.time() - t0
    voice = VoiceRef(anchor_path=args.anchor, anchor_transcript=args.transcript, anchor_sha="bench")
    out = Path(args.out) / args.engine
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for i, text in enumerate(LINES):
        t = time.time()
        r = adapter.synthesize(SynthRequest(text=text, voice=voice, seed=10 + i, out_path=str(out / f"line{i}.wav"), model=model))
        el = time.time() - t
        rows.append({"chars": len(text), "audio_s": r.duration_ms / 1000, "wall_s": round(el, 2), "rtf": round(el / (r.duration_ms / 1000), 3)})
    import torch

    peak = torch.cuda.max_memory_reserved() / 2**20 if torch.cuda.is_available() else 0
    warm = rows[1:]
    summary = {"engine": args.engine, "load_s": round(load_s, 1), "load_vram_mb": lr.vram_mb, "peak_vram_mb": int(peak),
               "rtf_first": rows[0]["rtf"], "rtf_warm_avg": round(sum(r["rtf"] for r in warm) / len(warm), 3), "lines": rows}
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
