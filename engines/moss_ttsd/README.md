# MOSS-TTSD worker (experimental)

Renders a whole multi-speaker scene in one pass with [MOSS-TTSD v1.0](https://huggingface.co/OpenMOSS-Team/MOSS-TTSD-v1.0)
(OpenMOSS, Apache-2.0, 8B, built on Qwen3-8B), cloning each speaker from its reference clip. Used by scene mode
(MASTER_PROMPT §8.8); it does not render single lines.

## Pins

| What | Repo | Revision |
|---|---|---|
| Model + remote code | `OpenMOSS-Team/MOSS-TTSD-v1.0` | `c7cd852d87aff71cab5bd2b9b05509cedc0ef1ba` |
| Codec (MOSS-Audio-Tokenizer, 1.78B, 24 kHz) | `OpenMOSS-Team/MOSS-Audio-Tokenizer` | `3cd226ba2947efa357ef453bcad111b6eafba782` |

The inference code ships in the model repos (`trust_remote_code`), so the GitHub repo
([OpenMOSS/MOSS-TTS](https://github.com/OpenMOSS/MOSS-TTS)) is not a dependency. torch 2.9.1+cu128, transformers 5.0.0,
bitsandbytes 0.50.2.

## Fitting a 16 GB card (measured on an RTX 4080 SUPER, 2026-11-21)

| Setup | Resident (PyTorch reserved) | Peak (whole card, nvidia-smi) | 17 s scene |
|---|---|---|---|
| bf16 | ~16 GB weights alone | does not fit | — |
| int8 quantized while loading, codec on GPU | 16.2 GB (18.6 GB requested at peak) | 15,903 MiB, with the rest spilled to system RAM | 186 s |
| **int8 pre-quantized checkpoint, codec on GPU** | 13.7 GB | 14,461 MiB | 45 s |
| **int8 pre-quantized, codec swapped in only to encode/decode** (default) | 9.1 GB model (9,320 MiB at load) | 13,872 MiB | 41 s (engine), 58 s in the app incl. load + QA |

* Quantizing on load leaves ~3.6 GB of allocator fragmentation, so `download()` quantizes once and saves an int8
  checkpoint to `<models>/moss_ttsd/int8-c7cd852d87` (9.2 GB). Loading it takes ~6 s.
* Audio embeddings (`emb_ext`) and output heads (`lm_heads`) stay bf16.
* The codec lives on the CPU and moves to the GPU only for encoding references and decoding the result, so the KV
  cache of long scenes never stacks on top of it. `PODSMITH_MOSS_CODEC_DEVICE=cuda` keeps it resident (slightly
  faster, tighter memory); `=cpu` runs it in fp32 on the CPU.
* Speed: ~2.3–2.7× real time.

## Notes

* Speakers are tagged `[S1]`..`[S5]`. With a transcript for every reference the adapter uses the model card's
  continuation mode; otherwise it clones from audio only and warns.
* The model reports no per-turn timings. The backend aligns turns from a word-timestamped transcription.
* A reference whose audio does not match its transcript makes the model speak the transcript before the scene;
  the backend's scene QA (WER) catches this.
* `torchaudio.load` needs torchcodec in torchaudio 2.9, so references are read with soundfile.
