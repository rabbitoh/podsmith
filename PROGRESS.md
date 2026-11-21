# Podsmith progress

## Current phase: 10 — Long-form hardening (2-hour episodes)

## Completed phases
- Phase 0 — Scaffold, toolchain, app shell (2026-11-21)
- Phases 1–9 — implemented and committed on 2026-11-21 (`159812e` phases 1–4 backend; `3f23a5e` UI, VoxCPM2/Chatterbox, timeline, mixer, AI writer). **Per-phase acceptance evidence was not recorded here at the time**; only the Phase 4 listening pack exists. Re-verify against §12 before release (see Known issues).

## Task log (current phase)
- [x] `scripts/stress-2h.py` — 1,800-line, 4-speaker script with chapters, cues, backchannels; import → render → mix → export, reports timings and peak RSS
- [x] Bounded-memory mixing — mixdown streams in 30 s windows to disk (no whole-episode buffers); mastering measures loudness with a streaming BS.1770 meter instead of FFmpeg loudnorm; speaker buses run in parallel
- [x] Peaks caching (per-take `.peaks.json`); DB indices verified with `EXPLAIN QUERY PLAN` (`tests/test_query_plans.py`, 13 hot queries, no full scans)
- [x] Crash-resume — `tests/test_crash_kill.py` force-kills a real backend process mid-render and mid-export, restarts it on the same data dir
- [x] Script tools — search, status/speaker filters, bulk edit (speaker, emotion, engine), "Re-render failed", chapter navigator
- [x] Project backup/restore (`.podsmith`) and soft-delete purge on startup (30 days)
- [ ] Real-engine sample: 120 lines on Qwen3 — **blocked**: another app (ComfyUI) holds 15.2 of 16.4 GB VRAM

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
| qwen3 | env + weights present on D: | not re-measured | not re-measured | batch_size 4; Phase 10 real-engine sample pending (VRAM occupied) |
| voxcpm2, chatterbox, tools | see commit `3f23a5e` | not recorded | not recorded | numbers were never written here; re-measure |

## Listening checklist for the user
- [qa/listening/phase-04/README.md](qa/listening/phase-04/README.md) — MVP render/mix/export pack.
- Phase 10 changes mastering. Worth a listen: export any project and check the level matches earlier exports and there is no pumping or clipping on loud laughs (the limiter is now fed by a linear gain rather than loudnorm).

## Verification log
- Phase 0: `npm run lint` clean · vitest 3/3 · backend pytest 6/6 (incl. mock worker spawn + selftest job) · mock engine pytest 4/4 · Playwright e2e "app launches and connects" passes · no orphan python/uv processes after close.
- Phase 10 (2026-11-21):
  - Stress test `uv run --project backend python scripts/stress-2h.py --engine mock` ([qa/stress-mock-1800.json](qa/stress-mock-1800.json)): 1,800 lines → **2 h 49 min** episode (longer than the 2 h target) · render 194 s · export 262 s · **total 459 s** (< 600 s ✔) · **peak RSS 673 MB** (< 6 GB ✔) · **−16.0 LUFS**, −1.45 dBTP (target −16 ±1 ✔). Before this phase's fixes: 945 s, 41 GB.
  - Mix stage profile (2.8 h): place voices 51 s · buses 51 s (parallel; disk-bound on D:) · sum 53 s · master 48 s.
  - Force-kill mid-render and mid-export (`tests/test_crash_kill.py`): resumes, every line ready with exactly 1 take, 1 export record, 1 export folder ✔
  - `npm run lint` clean · vitest 7/7 · backend pytest 64 passed, 1 deselected (live) · Playwright e2e 2/2.

## Known issues / follow-ups
- npm skipped Electron's postinstall on first install; `scripts/setup.ps1` runs `node node_modules/electron/install.js` if the binary is missing.
- When launched from VS Code's extension host, `ELECTRON_RUN_AS_NODE` may be set; e2e helpers and `scripts/dev.ps1` strip it.
- Phase 10 acceptance still open: real-engine 120-line Qwen3 sample (RTF + projected 2-hour render time). Needs the GPU free.
- Phases 1–9 acceptance evidence (VRAM/RTF per engine, WER numbers, listening packs for phases 5–9) was never recorded; re-run before Phase 12 sign-off.
- The stress script's cue asset `theme` is not in the asset library, so the music-cue path is exercised only up to the warning; the music bed path is covered by `tests/test_mix.py`.
- `qa/stress-mock-300.json` is from before the mixer rewrite (peak RSS reads 0 because of an older measuring bug); left untracked.
