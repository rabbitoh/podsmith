"""Maya1 vs Qwen3/VoxCPM2 on character prompts, and how much of a Maya1 voice survives cloning.

For each prompt: design candidates on each design engine (same description; Maya-only tags are stripped for the
others), then clone Maya1's first candidate with every clone engine on a new line. Writes WAVs, a report and a
README to qa/listening/maya1/.

    uv run --project backend python scripts/maya1-compare.py
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))

PROMPTS = [
    ("villain", ("Dark villain character, male voice in his 40s with a British accent, low pitch, gravelly timbre, "
                 "slow and menacing delivery."), "You should not have come here. <laugh> Nobody leaves this place.",
     "I have waited a very long time for someone foolish enough to knock on my door."),
    ("goddess", "Mythical goddess character, female voice in her 30s, ethereal and calm, slow pacing, curious tone.",
     "Mortal. You carry a question older than you know.", "Rest now. The river will remember your name long after you."),
    ("goblin", "Goblin character, small raspy male voice, high pitch, fast and mischievous delivery.",
     "Shiny things! <giggle> Give them here, give them here!", "Nobody saw me take it, so it isn't stealing, is it?"),
    ("giant", "Ancient giant, enormous man with a very deep, slow, booming voice, gravelly and weary.",
     "Little traveller, you have walked a long way to wake me.", "The mountains were young when I first lay down here."),
]
DESIGNERS = ["maya1", "qwen3", "voxcpm2"]
CLONERS = ["qwen3", "voxcpm2", "chatterbox"]
_TAG = re.compile(r"<[a-z_]+>")


def plain(text: str) -> str:
    return " ".join(_TAG.sub(" ", text).split())


def measure(path: Path) -> dict[str, float]:
    x, sr = sf.read(str(path), dtype="float32")
    x = x.mean(axis=1) if x.ndim > 1 else x
    hop, win, f0 = int(sr * 0.02), int(sr * 0.04), []
    for i in range(0, len(x) - win, hop):
        f = x[i:i + win] - x[i:i + win].mean()
        if np.sqrt(np.mean(f ** 2)) < 0.02:
            continue
        ac = np.correlate(f, f, "full")[win - 1:]
        lo, hi = int(sr / 400), int(sr / 55)
        k = lo + int(np.argmax(ac[lo:hi]))
        if ac[k] > 0.3 * ac[0]:
            f0.append(sr / k)
    spec = np.abs(np.fft.rfft(x))
    freqs = np.fft.rfftfreq(len(x), 1 / sr)
    return {"f0": round(float(np.median(f0)) if f0 else 0.0), "bright": round(float((spec * freqs).sum() / spec.sum())),
            "seconds": round(len(x) / sr, 1)}


def main() -> None:
    from podsmith import services
    from podsmith.app import create_app
    from podsmith.config import Config, repo_root
    from podsmith.db import seed
    from podsmith.jobs.handlers.synthesize import run_qa, synthesize_text
    from podsmith.util.hashing import sha256_file
    from podsmith_engine_sdk.protocol import DesignRequest, VoiceRef

    cfg = Config(data_dir=Path("D:/Podsmith-qa/maya1"), port=0, token="m", resources=repo_root(),
                 models_dir_override=Path("D:/Podsmith/models"))
    create_app(cfg, start_scheduler=False)
    state = seed.get_setting("engine_state", {}) or {}
    for e in ("maya1", "qwen3", "voxcpm2", "chatterbox", "tools"):
        state.setdefault(e, {})["models_ready"] = True
    seed.put_settings({"engine_state": state, "tools_engine": "tools"})
    s = services.get()
    out = ROOT / "qa" / "listening" / "maya1"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    report: dict[str, object] = {}
    try:
        for name, desc, line, clone_line in PROMPTS:
            entry: dict[str, object] = {"description": desc, "line": line, "designs": {}, "clones": {}}
            for eng in DESIGNERS:
                m = next((x.id for x in s.registry.manifest(eng).models if x.role == "design"), None)
                client = s.gpu.ensure(eng, m)
                text = line if eng == "maya1" else plain(line)
                res = client.design(DesignRequest(description=desc, text=text, n=2, seed=21, model=m,
                                                  out_dir=str(cfg.sub("designs", name, eng))))
                files = []
                for i, r in enumerate(res):
                    dst = out / f"{name}-design-{eng}-{i + 1}.wav"
                    shutil.copyfile(r.out_path, dst)
                    files.append({"file": dst.name, **measure(dst)})
                entry["designs"][eng] = files  # type: ignore[index]
                print(name, eng, files, flush=True)
            anchor_path = out / f"{name}-design-maya1-1.wav"
            anchor = VoiceRef(anchor_path=str(anchor_path), anchor_sha=sha256_file(anchor_path),
                              anchor_transcript=plain(line))
            for eng in CLONERS:
                model = next((x.id for x in s.registry.manifest(eng).models if x.role == "clone"),
                             s.registry.manifest(eng).default_model)
                s.gpu.ensure(eng, model)
                dst = out / f"{name}-maya1-voice-cloned-by-{eng}.wav"
                res = synthesize_text(s, eng, anchor, clone_line, None, 7, dst)
                qa, _ = run_qa(s, eng, clone_line, res["audio"], dst, 1.0)
                entry["clones"][eng] = {"file": dst.name, "wer": qa.wer, **measure(dst)}  # type: ignore[index]
                print(name, "clone", eng, entry["clones"][eng], flush=True)  # type: ignore[index]
            report[name] = entry
    finally:
        s.gpu.unload_all()
        s.registry.stop_all()
    (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
