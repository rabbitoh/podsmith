# Podsmith

Local, offline-first voice studio for Windows: clone voices, design voices from a description, and produce multi-speaker podcasts, dialogues, narration and social clips, all on your own GPU.

## Requirements
- Windows 11, NVIDIA GPU (tested on RTX 4080 SUPER, 16 GB)
- Node.js 24+, [uv](https://docs.astral.sh/uv/), FFmpeg (shared build)
- ~60 GB free disk for models (default data folder `D:\Podsmith`)

## Quick start (development)
```powershell
powershell -ExecutionPolicy Bypass -File scripts/setup.ps1
npm run dev
```
Then open **Settings → Engines** and install the speech engines you want (Qwen3-TTS, VoxCPM2, Chatterbox, Tools).

## Tests
```powershell
npm run lint        # eslint + tsc + ruff
npm test            # renderer unit tests
npm run test:py     # backend tests (mock engine, no GPU)
npm run e2e         # Electron end-to-end tests
```

## Layout
- `apps/desktop`: Electron + React UI
- `backend`: Python orchestrator (FastAPI, SQLite, job queue, audio pipeline)
- `engines/*`: one isolated uv project per speech engine, plus `sdk` and `mock`
- `MASTER_PROMPT.md`: full build specification · `PROGRESS.md`: build log

See `docs/USER_GUIDE.md` for how to use the app.
