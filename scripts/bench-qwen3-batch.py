"""Measure Qwen3 batched cloning throughput vs sequential (decides whether batch synthesis is worth it)."""

from __future__ import annotations

import json
import sys
import time

import torch

from qwen3_worker.adapter import MODELS

LINES = [
    "G'day everyone, and welcome back to the show.",
    "Mate, I've got a ripper of a story for you today, and honestly you won't believe it.",
    "So we drove up to Byron on Friday arvo, and the traffic was absolutely shocking the whole way.",
    "Did you still get a paddle in before dark?",
]


def log(*a: object) -> None:
    print(*a, flush=True)


def main() -> None:
    from qwen_tts import Qwen3TTSModel

    anchor, transcript = sys.argv[1], sys.argv[2]
    tts = Qwen3TTSModel.from_pretrained(MODELS["qwen3-base-1.7b"], device_map="cuda:0", dtype=torch.bfloat16,
                                        attn_implementation="sdpa")
    log("loaded")
    for mode in ("icl", "xvec"):
        prompt = tts.create_voice_clone_prompt(ref_audio=anchor, ref_text=transcript if mode == "icl" else None,
                                               x_vector_only_mode=(mode == "xvec"))
        t = time.time()
        wavs, sr = tts.generate_voice_clone(text=LINES[0], language="English", voice_clone_prompt=prompt, max_new_tokens=400)
        log(mode, "single", round(time.time() - t, 1), "s for", round(len(wavs[0]) / sr, 1), "s audio")
        results = {}
        for bs in (1, 4):
            torch.manual_seed(1)
            t = time.time()
            audio_s = 0.0
            for i in range(0, len(LINES), bs):
                batch = LINES[i : i + bs]
                wavs, sr = tts.generate_voice_clone(text=batch, language=["English"] * len(batch),
                                                    voice_clone_prompt=prompt * len(batch), max_new_tokens=400)
                durs = [round(len(w) / sr, 1) for w in wavs]
                log(mode, f"bs={bs}", "batch durations", durs)
                audio_s += sum(len(w) / sr for w in wavs)
            el = time.time() - t
            results[f"{mode}_batch_{bs}"] = {"wall_s": round(el, 1), "audio_s": round(audio_s, 1), "rtf": round(el / audio_s, 3)}
            log(json.dumps(results[f"{mode}_batch_{bs}"]))


if __name__ == "__main__":
    main()
