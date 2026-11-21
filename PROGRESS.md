# Podsmith progress

## Current phase: 12 — Social exports, packaging, first-run wizard, docs

## Completed phases
- Phase 0 — Scaffold, toolchain, app shell (2026-11-21)
- Phase 10 — Long-form hardening (2026-11-21; evidence in the Verification log)
- Phase 11 — MOSS-TTSD experimental scene mode (2026-11-21; engine **available**, evidence in the Verification log)
- Phases 1–9 — implemented and committed on 2026-11-21 (`159812e` phases 1–4 backend; `3f23a5e` UI, VoxCPM2/Chatterbox, timeline, mixer, AI writer). **Per-phase acceptance evidence was not recorded here at the time**; only the Phase 4 listening pack exists. Re-verify against §12 before release (see Known issues).

## Task log (current phase)
- [ ] Phase 12 not started as a phase. Drafts exist (audiogram export, electron-builder config, first-run wizard FFmpeg install and starter voices); verify them against the Phase 12 tasks first.

## Task log (Phase 11, complete)
- [x] `engines/moss_ttsd/` worker, pinned to HF revisions (model `c7cd852d87`, codec `3cd226ba29`); torch 2.9.1+cu128, transformers 5.0.0, bitsandbytes 0.50.2
- [x] int8 loading via a one-time pre-quantized checkpoint (int4 not needed: int8 fits)
- [x] Codec placement: CPU-resident, swapped to the GPU only to encode references and decode the result
- [x] `/dialogue` endpoint (SDK, existing) wired to the adapter; `moss_scene` job, scenes table (migration 002), scene API
- [x] Scene render UI: "Render as scene" on a multi-selection (eligibility explained), scene strip with status/QA/re-render/remove
- [x] Scene track on the timeline; scene audio in playback, mixdown (own bus and stem) and exports
- [x] Captions from engine segment timings, else from a word-timestamped transcription aligned to the turns, else estimated
- [x] A scene goes stale on any edit to its lines and they fall back to per-line takes

## Task log (Phase 10, complete)
- [x] `scripts/stress-2h.py` — 1,800-line, 4-speaker script with chapters, cues, backchannels; import → render → mix → export, reports timings and peak RSS
- [x] Bounded-memory mixing — mixdown streams in 30 s windows to disk (no whole-episode buffers); mastering measures loudness with a streaming BS.1770 meter instead of FFmpeg loudnorm; speaker buses run in parallel
- [x] Peaks caching (per-take `.peaks.json`); DB indices verified with `EXPLAIN QUERY PLAN` (`tests/test_query_plans.py`, 13 hot queries, no full scans)
- [x] Crash-resume — `tests/test_crash_kill.py` force-kills a real backend process mid-render and mid-export, restarts it on the same data dir
- [x] Script tools — search, status/speaker filters, bulk edit (speaker, emotion, engine), "Re-render failed", chapter navigator
- [x] Project backup/restore (`.podsmith`) and soft-delete purge on startup (30 days)
- [x] Real-engine sample: 120 lines on Qwen3 (run twice; see Verification log)
- [x] GPU manager reconciles against measured VRAM (found by the Qwen3 sample: 15.97 GB used vs a 14.5 GB budget)

## Decisions & deviations
- 2026-11-21 — **sqlite3 (stdlib) instead of SQLModel.** The schema lives in numbered SQL migrations; SQLModel would duplicate it. Thin data-access functions per domain instead. Rejected: SQLModel (dual schema definitions).
- 2026-11-21 — **TypeScript 6.0.3 instead of 7.0.2.** typescript-eslint 8.73 requires TS < 6.1. Rejected: TS 7 (lint toolchain incompatible).
- 2026-11-21 — **Hand-written renderer API types** (`src/renderer/src/api/types.ts`) instead of OpenAPI codegen: the backend returns dict payloads, so OpenAPI schemas would be empty. Rejected: openapi-typescript (no schema value).
- 2026-11-21 — **FFmpeg 9.1 shared build** (winget `Gyan.FFmpeg.Shared`). torchcodec compatibility is checked in Phase 5; if unsupported, a 7.x shared build goes on the voxcpm2 worker PATH only.
- 2026-11-21 — Engine workers announce their port on stdout (`PODSMITH_WORKER_READY port=N`); the backend does the same for Electron (`PODSMITH_BACKEND_READY port=N`). Avoids port races.
- 2026-11-21 — The mock engine also implements the tools endpoints (transcribe via sidecar JSON, VAD, pass-through denoise/separate), so the full QA pipeline is testable without a GPU.
- 2026-11-21 — Electron main walks up from the app path to find `backend/pyproject.toml` (dev/tests), and resolves `uv` to an absolute path while normalising PATH/Path env keys (Windows).
- 2026-11-21 — **Mastering without FFmpeg loudnorm.** loudnorm resamples to 192 kHz internally: ~190 s per pass on a 2.8 h episode, three passes per export. Replaced by a streaming BS.1770-4 meter in Python (K-weighting coefficients taken from pyloudnorm, matches it within 0.1 LU in tests) + linear `volume` + `alimiter`, re-measured and corrected if the limiter pulls the level. Mix time 724 s → 204 s. Rejected: keeping loudnorm (export alone would exceed the 10-minute budget).
- 2026-11-21 — **Windowed streaming mix instead of memmaps.** Memmap buffers still let the OS working set grow to 41 GB on a 2.8 h project; fixed 30 s windows written to WAV keep peak RSS under 1 GB.
- 2026-11-21 — **Batched synthesis.** Engines may declare `capabilities.batch_size`; the synthesize handler claims up to N−1 more queued lines for the same engine/model and renders them in one `/synthesize_batch` call. Qwen3 declares 4 (≈3.5× throughput, measured with `scripts/bench-qwen3-batch.py` in the previous session; not re-measured this session).
- 2026-11-21 — **Export folders are per job** (`<created-at>-<name>-<job id suffix>`) and cleared when the job starts, so an export resumed after a crash rewrites its own folder instead of leaving a partial one.
- 2026-11-21 — **VRAM budget checked against nvidia-smi, not just load-time accounting.** Workers report the memory a model reserves when it loads (weights only). Batched generation holds several GB more in PyTorch's caching allocator, plus a CUDA context per worker, so the first Qwen3 sample ran at 15.97 GB with the manager believing 10.4 GB was used. `GpuManager` now measures real usage (a) before every model load, evicting LRU models until usage + the new model fit, and (b) at most every 5 s when a loaded model is reused, evicting models idle ≥ 60 s. The idle guard stops TTS and QA transcription, which alternate every few seconds, from evicting each other. Rejected: `torch.cuda.empty_cache()` after every batch (hides the working set from the check without lowering the generation peak); a shorter idle guard (would evict Whisper during long cloning batches).
- 2026-11-21 — **MOSS-TTSD code comes from the HF model repos, pinned by revision**, not from a pinned GitHub commit. MOSS-TTSD now lives in the OpenMOSS/MOSS-TTS family repo, and its inference code ships inside the HF repos (`trust_remote_code`), so pinning `OpenMOSS-Team/MOSS-TTSD-v1.0@c7cd852d87` and `MOSS-Audio-Tokenizer@3cd226ba29` pins the exact code and weights. Rejected: llama.cpp/GGUF route (dialogue mode undocumented; build scripts are Linux/macOS only). Licence check: Apache-2.0 for both repos per HF metadata (`license: apache-2.0`), and the family README states all MOSS-TTS models are Apache-2.0; neither repo is gated (HF API `gated=False`).
- 2026-11-21 — **MOSS int8 from a pre-quantized checkpoint.** bitsandbytes int8 while loading works but leaves 3.6 GB of allocator fragmentation (16.2 GB resident, 18.6 GB requested at peak, spilling to system RAM, 11× real time). Quantizing once and saving a 9.2 GB int8 checkpoint brings the model to 9.1 GB, loads in ~6 s and renders at ~2.4× real time. Audio embeddings and output heads stay bf16.
- 2026-11-21 — **MOSS codec swapped onto the GPU only when needed.** Resident, model + codec measured 14,461 MiB for a 17 s scene, under budget but with the KV cache (~147 KB per audio token, ~1.1 GB for a 10-minute scene) still to add. The codec now lives on the CPU in bf16 and moves to the GPU for encode/decode (~1 s each way); generation runs with the model alone. Measured peak 13,872 MiB. Rejected: codec on the CPU in fp32 (slow), int4 (not needed; quality risk).
- 2026-11-21 — **Scene layout:** a ready, still-valid scene collapses its block into one layout entry. Its lines become sub-clips tagged `scene_id` (captions and the transcript work unchanged), and the mixer places the scene audio once on a "Scene" bus and stem. Validity is a hash of line ids, texts, speakers, voice anchors, engine and seed, so any edit falls back to per-line takes.
- 2026-11-21 — **Scene turn timings from transcription.** MOSS returns no segments; Whisper word timestamps are assigned to turns in proportion to each turn's script word count (robust to a missed or extra word), falling back to text-length estimates. The same transcript gives the scene's WER for QA.
- 2026-11-21 — **Out-of-order work:** parts of Phase 12 (audiogram export, electron-builder config, first-run wizard FFmpeg install and starter voices) were drafted before Phases 10–11 were complete. They are committed but unverified against Phase 12 acceptance.

## Pinned versions actually installed
| Package | Version |
|---|---|
| Electron | 45.4.1 |
| electron-vite | 6.0.0 |
| electron-builder | 26.18.0 |
| React | 19.3.1 |
| Vite | 8.3.8 |
| TypeScript | 6.0.3 |
| Tailwind | 4.3.5 |
| Vitest / Playwright | 5.1.1 / 1.65.1 |
| Python | 3.12.15 (uv-managed) |
| FastAPI / uvicorn / pydantic | 0.165.0 / 0.54.0 / 2.14.4 |
| anthropic / ollama | 2.12.0 / 0.6.3 |
| FFmpeg | 9.1 full_build-shared (gyan.dev) |

## Engine status
| Engine | Installed | VRAM | RTF | Notes |
|---|---|---|---|---|
| mock | yes | 0 | – | contract tests pass; declares batch_size 4 |
| qwen3 | yes (D:/Podsmith/models) | weights at load: design 4,112 MB, base 3,822 MB; with Whisper and batch-4 generation the card runs at ~12.2 GB (after the reconcile fix) | per-take median 0.70–0.76; wall-clock incl. QA 1.17–1.29 | batch_size 4 (≈90 % of lines batched); load ≈ 32 s per model |
| moss_ttsd (experimental) | yes (D:/Podsmith/models: 16 GB HF + 6.7 GB codec + 9.2 GB int8) | model 9,320 MiB; whole-card peak 13,872 MiB during a scene | 2.3–2.7 (scene) | dialogue only; Apache-2.0; [engines/moss_ttsd/README.md](engines/moss_ttsd/README.md) |
| voxcpm2, chatterbox, tools | see commit `3f23a5e` | not recorded | not recorded | numbers were never written here; re-measure |

## Listening checklist for the user
- [qa/listening/phase-04/README.md](qa/listening/phase-04/README.md) — MVP render/mix/export pack.
- [qa/listening/phase-11/README.md](qa/listening/phase-11/README.md) — MOSS-TTSD scene (speaker identity, turn-taking, int8 artefacts).
- Phase 10 changes mastering. Worth a listen: export any project and check the level matches earlier exports and there is no pumping or clipping on loud laughs (the limiter is now fed by a linear gain rather than loudnorm).

## Verification log
- Phase 0: `npm run lint` clean · vitest 3/3 · backend pytest 6/6 (incl. mock worker spawn + selftest job) · mock engine pytest 4/4 · Playwright e2e "app launches and connects" passes · no orphan python/uv processes after close.
- Phase 10 (2026-11-21):
  - Stress test `uv run --project backend python scripts/stress-2h.py --engine mock` ([qa/stress-mock-1800.json](qa/stress-mock-1800.json)): 1,800 lines → **2 h 49 min** episode (longer than the 2 h target) · render 194 s · export 262 s · **total 459 s** (< 600 s ✔) · **peak RSS 673 MB** (< 6 GB ✔) · **−16.0 LUFS**, −1.45 dBTP (target −16 ±1 ✔). Before this phase's fixes: 945 s, 41 GB.
  - Mix stage profile (2.8 h): place voices 51 s · buses 51 s (parallel; disk-bound on D:) · sum 53 s · master 48 s.
  - Force-kill mid-render and mid-export (`tests/test_crash_kill.py`): resumes, every line ready with exactly 1 take, 1 export record, 1 export folder ✔
  - Real-engine sample, `scripts/stress-2h.py --engine qwen3 --lines 120`, RTX 4080 SUPER (16 GB), ComfyUI closed:

    | Run | Speech audio | Render (incl. QA, retries) | Wall RTF | Per-take RTF (median) | QA pass | Median WER | Peak VRAM | **Projected 2 h render** |
    |---|---|---|---|---|---|---|---|---|
    | 1 — before reconcile fix ([json](qa/stress-qwen3-120-run1.json)) | 771 s | 903 s | 1.17 | 0.70 | 113/120 | 5.6 % | 15,974 MB (over budget throughout) | **2 h 21 min** |
    | 2 — reconcile, first version ([json](qa/stress-qwen3-120.json)) | 755 s | 977 s | 1.29 | 0.76 | 115/120 | 4.8 % | 15,265 MB for 1 s at the design→clone handover, then ~12.2 GB | **2 h 35 min** |

    Both exports at −16.0 LUFS. The run-to-run difference in speed is most likely sampling variance (different take lengths, 13 vs 7 single-line retries); `nvidia-smi` overhead (~50 ms per call, ~9 s per run) explains at most a small part, and is now rate-limited. All QA failures (7 and 5) are random-word lines from the stress script ("Cafes the the melbourne a culture cafes it conversation!"), likely because both Qwen3 and Whisper pull ungrammatical text toward normal English; not yet confirmed on a real script.
  - 16-line Qwen3 run with the final reconcile ([json](qa/stress-qwen3-16.json)): 16/16 ready, peak 14,082 MB in 1 s samples, 0 samples over budget; the manager logged one measured 15,610 MB moment and evicted the idle design model.
  - `npm run lint` clean · vitest 7/7 · backend pytest 74 passed, 1 deselected (live) · Playwright e2e 2/2.

- Phase 11 (2026-11-21), RTX 4080 SUPER, ComfyUI closed:
  - **Acceptance:** a 4-turn, 2-speaker scene renders through the app (`scripts/scene-moss.py`, [qa/scene-moss.json](qa/scene-moss.json)) with **WER 0.0** (limit 0.25) and **peak 13,872 MiB** for the whole card (limit 14.5 GB), 0 one-second samples over budget. 17.0 s of audio, RTF 2.36, 58 s wall time including model load and Whisper QA. Turn timings aligned from the transcript.
  - Benchmark (`scripts/bench-moss-ttsd.py`) and adapter matrix: int8 on-the-fly 186 s / 18.6 GB requested; pre-quantized + resident codec 45.5 s / 14,461 MiB; adapter with swap vs resident codec at seeds 1234 and 7: all four WER 0.0, identical durations per seed (17.04 s, 18.32 s).
  - The first app run used mock-designed voices by mistake (babble anchors). MOSS then spoke the reference transcript before the scene, and scene QA correctly failed it (WER 0.56). The script now picks real-engine voices.
  - Install path: the adapter's one-time quantize-and-save ran in 73 s, left no partial folder, and is a no-op on the second call.
  - `npm run lint` clean · vitest 7/7 · backend pytest 84 passed, 1 deselected (live; 10 new scene tests) · moss_ttsd pytest 5/5 · Playwright e2e 2/2 (now includes "Render as scene" with the mock dialogue engine).

## Known issues / follow-ups
- Scenes are not included in `.podsmith` project backups; restored projects use per-line takes.
- MOSS has no tag vocabulary: non-verbal tags (`[laugh]`) are dropped and delivery/emotion settings are ignored inside a scene.
- Scene length is capped at ~10 minutes. Only a 17–18 s scene has been measured; KV-cache growth for long scenes is estimated (~1.1 GB at 10 min), not measured.
- Scene mode needs ~24 GB of downloads plus a one-time ~15 GB GPU load to quantize (~75 s).
- npm skipped Electron's postinstall on first install; `scripts/setup.ps1` runs `node node_modules/electron/install.js` if the binary is missing.
- When launched from VS Code's extension host, `ELECTRON_RUN_AS_NODE` may be set; e2e helpers and `scripts/dev.ps1` strip it.
- VRAM can still exceed the 14.5 GB budget for up to ~60 s after voice design finishes (design model resident while cloning batches run), until the idle guard lets it be evicted. Measured once at 15.6 GB of 16 GB. Possible follow-up: unload the design model when a design job completes.
- Real-engine renders run at ~1.2–1.3× real time, so a 2-hour episode takes ~2.3–2.6 h to render on Qwen3. That is acceptable for v1, but the per-line QA transcription and retries are the next target (wall-clock RTF 1.17–1.29 vs per-take generation RTF 0.70–0.76, so render takes ~1.4–1.7× the generation time alone).
- Before running GPU work, check `nvidia-smi`: other apps (ComfyUI) can hold most of the card.
- Phases 1–9 acceptance evidence (VRAM/RTF per engine, WER numbers, listening packs for phases 5–9) was never recorded; re-run before Phase 12 sign-off.
- The stress script's cue asset `theme` is not in the asset library, so the music-cue path is exercised only up to the warning; the music bed path is covered by `tests/test_mix.py`.
- `qa/stress-mock-300.json` is from before the mixer rewrite (peak RSS reads 0 because of an older measuring bug); left untracked.
