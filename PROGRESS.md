# Podsmith progress

## Current phase: 1 — GPU manager, job queue, Qwen3-TTS worker

## Completed phases
- Phase 0 — Scaffold, toolchain, app shell (2026-11-21)

## Task log (current phase)
- [ ] Qwen3 worker env + adapter
- [ ] Model download manager
- [ ] Fixture anchor voice
- [ ] Engines screen wired to install/self-test

## Decisions & deviations
- 2026-11-21 — **sqlite3 (stdlib) instead of SQLModel.** The schema lives in numbered SQL migrations; SQLModel would duplicate it. Thin data-access functions per domain instead. Rejected: SQLModel (dual schema definitions).
- 2026-11-21 — **TypeScript 6.0.3 instead of 7.0.2.** typescript-eslint 8.73 requires TS < 6.1. Rejected: TS 7 (lint toolchain incompatible).
- 2026-11-21 — **Hand-written renderer API types** (`src/renderer/src/api/types.ts`) instead of OpenAPI codegen: the backend returns dict payloads, so OpenAPI schemas would be empty. Rejected: openapi-typescript (no schema value).
- 2026-11-21 — **FFmpeg 9.1 shared build** (winget `Gyan.FFmpeg.Shared`). torchcodec compatibility is checked in Phase 5; if unsupported, a 7.x shared build goes on the voxcpm2 worker PATH only.
- 2026-11-21 — Engine workers announce their port on stdout (`PODSMITH_WORKER_READY port=N`); the backend does the same for Electron (`PODSMITH_BACKEND_READY port=N`). Avoids port races.
- 2026-11-21 — The mock engine also implements the tools endpoints (transcribe via sidecar JSON, VAD, pass-through denoise/separate), so the full QA pipeline is testable without a GPU.
- 2026-11-21 — Electron main walks up from the app path to find `backend/pyproject.toml` (dev/tests), and resolves `uv` to an absolute path while normalising PATH/Path env keys (Windows).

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
| mock | yes | 0 | – | contract tests pass |

## Listening checklist for the user
(none yet)

## Verification log
- Phase 0: `npm run lint` clean · vitest 3/3 · backend pytest 6/6 (incl. mock worker spawn + selftest job) · mock engine pytest 4/4 · Playwright e2e "app launches and connects" passes · no orphan python/uv processes after close.

## Known issues / follow-ups
- npm skipped Electron's postinstall on first install; `scripts/setup.ps1` runs `node node_modules/electron/install.js` if the binary is missing.
- When launched from VS Code's extension host, `ELECTRON_RUN_AS_NODE` may be set; e2e helpers and `scripts/dev.ps1` strip it.
