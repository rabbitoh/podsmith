"""MOSS-TTSD feasibility benchmark (MASTER_PROMPT §8.8, §12 Phase 11): does an 8B dialogue model fit in 14.5 GB?

Renders a 4-turn, 2-speaker scene with zero-shot cloning, following the MOSS-TTSD v1.0 model card's continuation
mode (speaker transcripts prefixed with [S1]/[S2], their concatenated audio as the assistant prompt).

Usage (from engines/moss_ttsd, HF_HOME pointing at the model cache):
    uv run python ../../scripts/bench-moss-ttsd.py --quant int8 --codec-device cuda --ref1 a.wav --text1 "..." ...
"""

from __future__ import annotations

import argparse
import contextlib
import json
import time
from pathlib import Path

import soundfile as sf
import torch
import torchaudio

MODEL_REPO = "OpenMOSS-Team/MOSS-TTSD-v1.0"
MODEL_REV = "c7cd852d87aff71cab5bd2b9b05509cedc0ef1ba"
CODEC_REPO = "OpenMOSS-Team/MOSS-Audio-Tokenizer"
CODEC_REV = "3cd226ba2947efa357ef453bcad111b6eafba782"

SCENE = [
    ("S1", "So I finally tried that new laneway cafe everyone keeps talking about."),
    ("S2", "And? Was it actually worth the queue, or is it just hype?"),
    ("S1", "Honestly, the flat white was the best I've had in months. Smooth, not bitter at all."),
    ("S2", "Right, that settles it. We're going there before work tomorrow."),
]


def gb(x: float) -> float:
    return round(x / 2**30, 2)


def load_ref(path: str, sr: int) -> torch.Tensor:
    data, in_sr = sf.read(path, dtype="float32", always_2d=True)  # torchaudio.load needs torchcodec in 2.9
    wav = torch.from_numpy(data.mean(axis=1))[None, :]
    return torchaudio.functional.resample(wav, in_sr, sr) if in_sr != sr else wav


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quant", choices=["int8", "nf4", "bf16"], default="int8")
    ap.add_argument("--codec-device", choices=["cuda", "cpu"], default="cuda")
    ap.add_argument("--ref1", required=True)
    ap.add_argument("--text1", required=True)
    ap.add_argument("--ref2", required=True)
    ap.add_argument("--text2", required=True)
    ap.add_argument("--out", default="moss_scene.wav")
    ap.add_argument("--seed", type=int, default=1234)
    ap.add_argument("--model-path", help="pre-quantized checkpoint (skips on-the-fly quantization)")
    args = ap.parse_args()

    from huggingface_hub import snapshot_download
    from transformers import AutoModel, AutoProcessor, BitsAndBytesConfig

    report: dict[str, object] = {"quant": args.quant, "codec_device": args.codec_device}
    model_path = snapshot_download(MODEL_REPO, revision=MODEL_REV)
    codec_path = snapshot_download(CODEC_REPO, revision=CODEC_REV)
    torch.cuda.reset_peak_memory_stats()

    def stage(name: str) -> None:
        """Print memory after each stage so a crash (e.g. OOM) still leaves the numbers."""
        report[f"vram_{name}_gb"] = gb(torch.cuda.memory_reserved())
        report[f"vram_peak_{name}_gb"] = gb(torch.cuda.max_memory_reserved())
        print(json.dumps({"stage": name, "reserved_gb": report[f"vram_{name}_gb"],
                          "peak_gb": report[f"vram_peak_{name}_gb"]}), flush=True)

    on_gpu = args.codec_device == "cuda"
    # bf16 codec on the GPU receives float32 audio from the processor: autocast matches the dtypes
    codec_ctx = (lambda: torch.autocast("cuda", dtype=torch.bfloat16)) if on_gpu else contextlib.nullcontext

    t0 = time.time()
    processor = AutoProcessor.from_pretrained(model_path, codec_path=codec_path, trust_remote_code=True)
    codec = processor.audio_tokenizer
    report["codec_params_m"] = round(sum(p.numel() for p in codec.parameters()) / 1e6)
    codec_dtype = torch.bfloat16 if on_gpu else torch.float32
    processor.audio_tokenizer = codec.to(device=args.codec_device, dtype=codec_dtype).eval()
    report["codec_load_s"] = round(time.time() - t0, 1)
    stage("after_codec")

    quant = None
    if args.quant == "int8":
        # audio embeddings and the 17 output heads stay bf16: they are small and quality-critical
        quant = BitsAndBytesConfig(load_in_8bit=True, llm_int8_skip_modules=["lm_heads", "emb_ext"])
    elif args.quant == "nf4":
        quant = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.bfloat16,
                                   llm_int8_skip_modules=["lm_heads", "emb_ext"])
    t0 = time.time()
    if args.model_path:  # quantization settings come from the checkpoint's config
        report["model_path"] = args.model_path
        model = AutoModel.from_pretrained(args.model_path, trust_remote_code=True, dtype=torch.bfloat16,
                                          attn_implementation="sdpa", device_map="cuda:0")
    else:
        model = AutoModel.from_pretrained(model_path, trust_remote_code=True, dtype=torch.bfloat16,
                                          attn_implementation="sdpa", quantization_config=quant, device_map="cuda:0")
    model.eval()
    report["model_load_s"] = round(time.time() - t0, 1)
    torch.cuda.empty_cache()  # drop loader temporaries so "after_model" is the resident footprint
    stage("after_model")

    sr = int(processor.model_config.sampling_rate)
    wav1, wav2 = load_ref(args.ref1, sr), load_ref(args.ref2, sr)
    torch.manual_seed(args.seed)
    t0 = time.time()
    with torch.no_grad(), codec_ctx():
        reference_codes = processor.encode_audios_from_wav([wav1, wav2], sampling_rate=sr)
        prompt_audio = processor.encode_audios_from_wav([torch.cat([wav1, wav2], dim=-1)], sampling_rate=sr)[0]
    scene_text = " ".join(f"[{spk}] {text}" for spk, text in SCENE)
    full_text = f"[S1] {args.text1} [S2] {args.text2} {scene_text}"
    conversation = [processor.build_user_message(text=full_text, reference=reference_codes),
                    processor.build_assistant_message(audio_codes_list=[prompt_audio])]
    batch = processor([conversation], mode="continuation")
    report["encode_s"] = round(time.time() - t0, 1)
    stage("after_encode")

    words = len(scene_text.split())
    max_new = int(words / 2.5 * 12.5 * 2) + 200  # ~2.5 words/s, 12.5 tokens/s, 2x headroom
    t0 = time.time()
    with torch.no_grad():
        outputs = model.generate(input_ids=batch["input_ids"].to("cuda:0"),
                                 attention_mask=batch["attention_mask"].to("cuda:0"), max_new_tokens=max_new)
    report["generate_s"] = round(time.time() - t0, 1)
    stage("after_generate")

    t0 = time.time()
    with torch.no_grad(), codec_ctx():
        messages = processor.decode(outputs)
    report["decode_s"] = round(time.time() - t0, 1)
    stage("after_decode")
    msg = messages[0]
    if msg is None or not msg.audio_codes_list:
        report["error"] = "model returned no audio"
    else:
        audio = torch.cat([a.reshape(-1) for a in msg.audio_codes_list]).numpy()
        sf.write(args.out, audio, sr, subtype="FLOAT")
        dur = len(audio) / sr
        report.update(out=str(Path(args.out).resolve()), audio_s=round(dur, 2), segments=len(msg.audio_codes_list),
                      rtf=round((report["generate_s"] + report["decode_s"]) / max(dur, 0.01), 2))  # type: ignore[operator]
    report["scene_text"] = scene_text
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
