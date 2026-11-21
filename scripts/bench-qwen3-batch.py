"""Measure Qwen3 batched cloning throughput vs sequential (decides whether batch synthesis is worth it)."""

from __future__ import annotations

import json
import sys
import time

import torch

sys.path.insert(0, "scripts")
from qwen3_worker.adapter import MODELS  # noqa: E402

LINES = [
    "G'day everyone, and welcome back to the show.",
    "Mate, I've got a ripper of a story for you today, and honestly you won't believe it.",
    "So we drove up to Byron on Friday arvo, and the traffic was absolutely shocking the whole way.",
    "Did you still get a paddle in before dark?",
    "Bruised ego, mostly. A local bloke paddled my board back to me with a massive grin on his face.",
    "Alright, after the break we're talking about the worst coffee in Australia.",
    "Four hours to do what should've been two. By the time we got there, the sun was going down.",
    "Nothing at all. Anyway, Saturday morning is where it gets interesting.",
]


def main() -> None:
    from qwen_tts import Qwen3TTSModel

    anchor, transcript = sys.argv[1], sys.argv[2]
    tts = Qwen3TTSModel.from_pretrained(MODELS["qwen3-base-1.7b"], device_map="cuda:0", dtype=torch.bfloat16,
                                        attn_implementation="sdpa")
    prompt = tts.create_voice_clone_prompt(ref_audio=anchor, ref_text=transcript, x_vector_only_mode=False)
    tts.generate_voice_clone(text=LINES[0], language="English", voice_clone_prompt=prompt)  # warm-up
    results = {}
    for bs in (1, 4, 8):
        torch.manual_seed(1)
        t = time.time()
        audio_s = 0.0
        for i in range(0, len(LINES), bs):
            batch = LINES[i : i + bs]
            wavs, sr = tts.generate_voice_clone(text=batch, language=["English"] * len(batch),
                                                voice_clone_prompt=prompt * len(batch))
            audio_s += sum(len(w) / sr for w in wavs)
        el = time.time() - t
        results[f"batch_{bs}"] = {"wall_s": round(el, 1), "audio_s": round(audio_s, 1), "rtf": round(el / audio_s, 3)}
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
