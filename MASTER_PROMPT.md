# Podsmith — Master Build Prompt

> Version: 1.0 · Prepared: 2026-11-21 · Target agent: Claude Code (fully autonomous)
> Repo root: `C:\Users\Chris\TTS` · Target machine: Windows 11 Pro, RTX 4080 SUPER (16 GB VRAM), 63 GB RAM, Node 24.11, uv 0.13.5

Podsmith is a local, offline-first Windows desktop studio. It turns scripts into multi-speaker podcasts, dialogues, narration and social voiceovers. Voices come from three places: **cloned voices** (uploaded or recorded audio), **designed voices** (made from a text description), and **saved voice prompts** (a reusable reference clip plus transcript). All speech is generated on the local GPU with commercially licensed open-weight models.

---

## Contents
0. Agent operating instructions
1. Mission and context
2. Definition of done
3. Scope
4. Users and core flows
5. Tech stack
6. Architecture
7. Data model
8. Interfaces and integrations
9. UI/UX and design
10. Security, privacy and compliance
11. Testing and quality
12. Phased build plan
13. Conventions
14. Environment, config and deployment
15. Risks, assumptions and open questions
16. Research appendix

---

## 0. Agent operating instructions

**Autonomy level: fully autonomous.** Build end to end, phase by phase, without stopping for review. Stop only for the blockers listed under "Stop and ask" below.

1. **Read this whole file before writing any code.** Then read `PROGRESS.md` if it exists. It is your memory across restarts.
2. **Work phase by phase (§12).** Do not start phase N+1 until every acceptance criterion of phase N passes. Run the phase's **Verify** commands and paste the summarised output into `PROGRESS.md`.
3. **Keep `PROGRESS.md` at the repo root**, using this structure:
   ```markdown
   # Podsmith progress
   ## Current phase: <N — name>
   ## Completed phases: <list with date>
   ## Task log (current phase): - [x] task … - [ ] task …
   ## Decisions & deviations: <date — what — why — alternative rejected>
   ## Pinned versions actually installed: <table, updated when anything changes>
   ## Engine status: <engine — installed? — VRAM measured — RTF measured — notes>
   ## Listening checklist for the user: <files + what to listen for>  (see rule 9)
   ## Known issues / follow-ups
   ```
4. **Verify before you trust.** Anything marked **(verify)** in this file is a research-backed best guess that must be confirmed against the package's README, model card or source at implementation time: exact class names, call signatures, HF repo IDs, tag syntax and sample rates. Read the installed package source (`uv run python -c "import x, inspect; print(inspect.getsource(...))"`) rather than guessing. **Never invent an API, model ID or CLI flag.**
5. **Engines fail independently.** If one TTS engine cannot be installed or run after three genuinely different documented approaches, mark it `unavailable` in the engine registry and in `PROGRESS.md` with the exact error, then continue the build with the other engines. One broken engine must never block the build. The only exception is when **no** engine works at all (see "Stop and ask").
6. **Never:** silently swap a library or model listed in §5; add a model whose licence forbids commercial use; disable, skip or delete a failing test to make a phase pass; commit secrets or API keys; delete or overwrite user data (voices, projects, recordings) without an explicit user action; add telemetry or any network call that isn't listed in §8.4; strip or tamper with any model's built-in watermark.
7. **Commits:** `git init` in Phase 0. Make one commit per completed task, with a subject line under 50 characters in the imperative mood (e.g. `Add voice clone wizard`). The body explains *why*. Never commit `.env`, model weights, generated audio, or anything under the data directory.
8. **Tests accompany behaviour.** Every behaviour change adds or updates tests (§11). Keep functions small and single-purpose.
9. **You cannot hear audio, so make listening easy for the user.** At the end of every phase that changes audio output, write the sample files to `qa/listening/phase-NN/`, with a `README.md` that says what each file demonstrates and what to listen for. Link it from `PROGRESS.md` → "Listening checklist". Also run the automated audio QA (§11.3) and record its numbers.
10. **Stop and ask the user only when:**
    - no TTS engine at all can produce audio on this machine;
    - CUDA or the GPU is not usable from Python (`torch.cuda.is_available()` is false in every engine env after following §14);
    - a decision would require breaking a licence rule (§10.4) or changing the desktop stack (Electron + React + Python);
    - a model repo requires the user to accept terms on Hugging Face or to log in.

    For everything else, choose the default given in §15, record it under "Decisions & deviations", and carry on.
11. **When the Anthropic API key is absent**, build and unit-test the Claude provider against recorded fixtures. Mark its live tests `skipped (no key)`. Do not stop.

---

## 1. Mission and context

**What:** A desktop app called **Podsmith** with:
- a **Voice Library**: clone, design, record, clean, audition, save, tag, export and import voices;
- a **Script Studio**: write, import or AI-generate multi-speaker scripts with per-line emotion and delivery control;
- a **Timeline and Mixer**: realistic turn-taking, overlaps, backchannels, music and SFX, mastering;
- **Exports**: podcast-ready MP3/WAV, stems, chapters, subtitles, transcripts, social clips.

**Who:** a single power user (the owner) producing content in **Australian English and other English accents**, including **commercial content** (monetised podcasts, YouTube and client work). Typical outputs run from 30-second social clips to **2-hour episodes**.

**Why local:** it costs nothing per character, it's private, voices stay on the user's disk, and the RTX 4080 SUPER (16 GB) is strong enough to run current open TTS models at high quality.

**Product principles:**
1. **Quality and realism beat speed.** When they conflict, choose the slower, more natural result. Speed matters only where it affects the editing loop. Use caching and background rendering so the user rarely waits.
2. **Voice consistency is sacred.** A speaker must sound like the same person across a 2-hour episode, so the system defaults to one engine per speaker and to an anchored reference clip (see §6.5).
3. **Every line is re-generatable on its own.** Long-form work depends on fixing line 437 without re-rendering anything else.
4. **Engines are plug-ins.** The open TTS field changes monthly, so adding an engine must mean adding one adapter folder, not touching the core.

---

## 2. Definition of done (release 1)

Every item must be demonstrably true. Record the evidence in `PROGRESS.md`.

**Voices**
- [ ] The user can upload a WAV, MP3, M4A or FLAC (3 s – 10 min), or record from the microphone in-app, and get a cloned voice. The auto-clean pipeline (denoise, optional vocal isolation, trim, loudness) runs, with an A/B before/after preview, and a transcript is filled in automatically and editable.
- [ ] The user can type a voice description (e.g. *"relaxed Australian man in his 40s, warm gravelly voice, laid-back pace"*), get **3 candidate voices**, audition them, regenerate, and save one as a reusable voice.
- [ ] Saved voices show their type (cloned/designed), source, consent record, default engine, tags and a preview, and can be renamed, edited, duplicated, deleted (with confirmation), exported as `.podsmith-voice` and imported.
- [ ] Each voice works on every installed engine that supports cloning.

**Scripts and rendering**
- [ ] A line-based script editor: per line, choose speaker, text, emotion, intensity, speed, free-text direction, pause/overlap and non-verbal tags (`[laugh]`, `[sigh]`, …). Undo/redo, autosave and keyboard shortcuts all work.
- [ ] Import of `NAME: text` plain text, `.md`, `.txt` and `.docx` in the Podsmith script format (§8.3), with auto speaker detection and a cast-mapping dialog. Export back to the same format round-trips losslessly.
- [ ] AI script generation from a topic, URLs, PDF/DOCX/TXT/MD files and format presets, with a target length from 30 s to 120 min. Provider is switchable between Claude API and local Ollama. Flow: outline → user edits outline → segments generated into the editor.
- [ ] Rendering runs as a persistent background job queue. It caches per line, re-renders only changed lines, survives an app restart, shows progress and an ETA, auto-QAs each take, and auto-retries bad takes.
- [ ] Up to **8 speakers** per project, with natural turn-taking gaps, overlaps, interjections and backchannels.

**Production**
- [ ] A multi-track timeline (one track per speaker, plus music and SFX), with waveforms, scrubbing, playback, drag, trim, nudge, per-line regenerate and a take picker.
- [ ] Music and SFX import, intro/outro, background beds with automatic ducking under speech, fades.
- [ ] Mastering presets: Podcast (−16 LUFS / −1 dBTP stereo, −19 LUFS mono), Spotify/YouTube (−14 LUFS), Broadcast (−23 LUFS), Custom.
- [ ] Exports: MP3, WAV (24-bit), FLAC, M4A, per-speaker stems, chapters (embedded in MP3/M4A plus `chapters.json`), SRT/VTT subtitles, transcript (TXT/MD/DOCX), and a 9:16 / 1:1 / 16:9 audiogram MP4 with burned-in captions for social media.

**Performance and robustness**
- [ ] A synthetic **2-hour, 4-speaker** project (≈ 1,800 lines) renders end to end with no crash. It resumes after the app is force-killed mid-render, and the final mix measures within ±1 LU of the chosen target.
- [ ] The UI stays responsive (input latency < 100 ms) while rendering, and scrolling a 1,800-line script is smooth (virtualised list).
- [ ] All automated tests pass: `npm test`, `npm run e2e`, `uv run pytest` in backend and in each engine (§11). GPU tests pass for every engine marked `available`.
- [ ] `npm run dist` produces a Windows NSIS installer. On first run its setup wizard creates the Python environments, downloads models with progress, and runs a self-test.

---

## 3. Scope

**In scope (v1):** everything in §2, plus:
- engines: **Qwen3-TTS** (design, clone, instruct), **VoxCPM2** (design, clone, emotion tags), **Chatterbox Turbo and Chatterbox** (clone, paralinguistic tags, exaggeration), and **MOSS-TTSD v1.0** (experimental, native multi-speaker dialogue scenes);
- a mock engine for tests (deterministic tones, no GPU);
- the "Audition" panel: render one line on every engine side by side and pick a winner;
- project backup/restore as `.podsmith` zip.

**Out of scope (v1):**
- cloud TTS engines (ElevenLabs etc.);
- fine-tuning or training voices on long datasets;
- non-English UI, and QA for non-English output (the data model keeps a `language` field so this isn't blocked);
- real-time or streaming voice conversion, and live broadcasting;
- multi-user, accounts or cloud sync;
- mobile or macOS builds;
- an **app-added** audio watermark (the user declined; see §10.4 for Chatterbox's built-in one).

**Later (design so these aren't blocked):**
- a pronunciation dictionary (say-as substitutions, e.g. Australian place names); add a `text_transforms` hook in the synthesis pipeline now;
- speaker-similarity scoring of takes (speaker embeddings);
- per-voice fine-tuning;
- a cloud engine adapter;
- a word-level emphasis markup;
- more languages;
- RSS feed publishing.

---

## 4. Users and core flows

Single role: **Owner** (full access). There is no authentication UI because it's a local single-user app.

### Flow A — Clone a voice from audio
1. Voice Library → **New voice → Clone from audio**.
2. Drop files (multiple clips allowed) or click **Record**. Recording shows guided reading prompts: 8 phonetically varied sentences, including Australian vocabulary, plus an input level meter, a clip warning and a 48 kHz capture.
3. Consent step (required): choose the source (*My own voice* / *A person who consented* / *Licensed sample*), enter the person's name or licence reference, and tick *"I have the right to clone this voice."* The date is stored.
4. Auto-clean runs as a job with step progress: convert → optional vocal isolation (auto-suggested when music is detected) → denoise → VAD trim → loudness normalise → select best segments. The user sees **Before/After** waveforms with A/B toggles and can turn steps on or off and re-run.
5. A transcript is generated with faster-whisper and stays editable. Its accuracy matters for engines that use reference text.
6. The user names the voice, picks an accent tag (e.g. `en-AU`), tags and default engine. **Preview** renders a standard audition paragraph on the default engine.
7. Save. The voice appears in the library with its preview.

**Edge and error states:** a clip shorter than 3 s gives an error asking for more audio. Clips with heavy overlap or multiple speakers trigger a warning; the user can pick a segment manually in the waveform. No GPU memory free → the job queues behind the current job. Unsupported format → a clear message listing supported formats.

### Flow B — Design a voice from a description
1. **New voice → Design from description**.
2. Enter a description, or start from a preset chip (age, gender, accent, energy, texture, pace). The UI shows tips: be concrete, include accent and age.
3. Choose the design engine (Qwen3-TTS VoiceDesign by default, or VoxCPM2) and the number of candidates (default 3). Each candidate reads the same audition text.
4. Audition the candidates, **Regenerate** individual ones, or tweak the description and rerun.
5. **Save** the chosen candidate. Its audio becomes the voice's **anchor reference clip**, so all future lines are rendered by cloning this anchor. That is what keeps a designed voice consistent (§6.5). The description is stored as metadata.

### Flow C — Build a dialogue or podcast manually
1. **New project** → choose a type: Podcast / Dialogue-Scene / Narration / Social clip. Each type sets default gaps, mastering preset and export preset.
2. **Cast panel:** add speakers (name, colour, voice, engine).
3. Write lines in the Script Studio. `Tab` cycles the speaker, `Enter` starts a new line, and `Ctrl+Enter` renders the current line and plays it.
4. Set delivery per line: an emotion chip, an intensity slider, speed, direction text and tags. Mark lines as overlap or backchannel.
5. **Render all.** The job queue renders in the background while the user keeps editing, and changed lines are flagged *stale*.
6. Switch to the Timeline: review, nudge, regenerate lines, pick takes.
7. Mix: add intro music, a background bed and SFX, then choose a mastering preset.
8. **Export** with a preset.

### Flow D — AI-generated podcast
1. **New project → Generate with AI**.
2. Add sources (topic text, URLs, files), choose a format preset, target length, speakers (bound to cast voices, each with a persona line), tone, audience, and *Australian spelling and idiom* (on by default when any speaker is `en-AU`).
3. Choose the provider and model (Claude Opus 5.5 by default; Sonnet 5.5 or Haiku 5.5 to save cost; or an Ollama model).
4. Podsmith fetches and extracts sources and shows them as editable text cards.
5. **Generate outline**: segments with titles, goals, key points and minutes. The user edits, reorders or deletes segments.
6. **Generate script**: segments stream into the editor one by one, with per-segment progress. Each one is delivered as typed lines with delivery hints, backchannels and chapter markers.
7. Continue as in Flow C from step 4. **Regenerate segment** is available with an instruction ("make this punchier").

**Errors:** a URL fetch fails → the card shows the error and lets the user paste text manually. No API key → prompt to add one in Settings, or switch to Ollama. Ollama not running → a message with a "Retry" button. A refusal or `max_tokens` stop is shown with a retry option.

### Flow E — Long-form editing
- Search the script, filter by speaker or status (stale / failed QA / not rendered), jump to a chapter, bulk-change speaker or engine on selected lines, and "Re-render failed QA".
- Force-quit mid-render → on relaunch the queue resumes from the last completed line.

---

## 5. Tech stack

All versions were checked on **2026-11-21** with `npm view` and the PyPI JSON API (research log R1–R2). **Pin exact versions** in `package.json` / `pyproject.toml`. If an install fails on this exact pin, use the nearest working patch release and record it.

### 5.1 Desktop and UI (Node 24.11)
| Layer | Choice | Pinned version | Why | Rejected alternative |
|---|---|---|---|---|
| Desktop shell | Electron | 45.4.1 | Node is already installed, so there's no Rust toolchain to add. Mature mic, file and IPC support. | Tauri 2.12: needs Rust + MSVC, extra layer (user chose Electron) |
| Build tooling | electron-vite | 6.0.0 | Builds main, preload and renderer with Vite. | hand-rolled webpack |
| Bundler | Vite | 8.3.8 | electron-vite peer | — |
| Installer | electron-builder | 26.18.0 | NSIS installer, extraResources | electron-forge |
| UI | React | 19.3.1 | ecosystem, wavesurfer and dnd libs | Svelte |
| Language | TypeScript | 7.0.2 (verify) | Strict typing. TS 7 is the native-compiler release; if electron-vite, ESLint or Vitest tooling rejects it, pin the newest 5.x/6.x that works and record it. | JS |
| Styling | Tailwind CSS | 4.3.5 | design tokens through CSS variables | CSS-in-JS |
| Client state | Zustand | 5.1.0 | simple stores, undo middleware | Redux |
| Server state | @tanstack/react-query | 5.108.2 | caching and invalidation of backend data | SWR |
| Waveforms | wavesurfer.js | 8.1.0 | waveform rendering, regions plugin | custom canvas everywhere |
| Drag and drop | @dnd-kit/core | 6.3.1 | line reordering, timeline drags | react-dnd |
| Long lists | @tanstack/react-virtual | latest 3.x at install (record) | 1,800-line scripts | react-window |
| Validation | zod | 4.6.7 | validates API payloads in the renderer | — |
| Unit tests | Vitest | 5.1.1 | Vite-native | Jest |
| E2E tests | @playwright/test | 1.65.1 (Electron mode) | drives the real app | Spectron (dead) |

### 5.2 Backend orchestrator (Python 3.12 via uv)
| Layer | Choice | Pinned version | Why | Rejected |
|---|---|---|---|---|
| Runtime | CPython 3.12 (uv-managed) | 3.12.x | Qwen3-TTS recommends 3.12; `deepfilternet-rs` needs < 3.13 (R6, R12) | system Python 3.10.6 (too old for FastAPI 0.165) |
| Env manager | uv | 0.13.5 | fast, lockfiles, multiple isolated envs | conda, pip |
| API | FastAPI + uvicorn | 0.165.0 / 0.54.0 | async, WebSocket, pydantic | Flask |
| Models and validation | pydantic | 2.14.4 | — | — |
| DB | SQLite (WAL mode) via SQLModel | 0.0.50 | single-file local DB, typed models | Postgres (overkill) |
| HTTP client | httpx | 0.28.1 | calls engine workers, fetches URLs | requests |
| Audio I/O | soundfile, numpy | 0.14.0 / numpy as resolved | WAV/FLAC read and write | — |
| Loudness | pyloudnorm | 0.2.0 | per-line leveling and LUFS checks | — |
| DSP and encoding | **FFmpeg CLI** (shared build) | 7.1.x (verify torchcodec compatibility) | resample (soxr), filters, loudnorm, encoding, chapters, MP4 | pedalboard (GPL-3, avoided) |
| Claude | anthropic (Python SDK) | 2.12.0 | AI script writer | raw HTTP |
| Local LLM | ollama (Python client) | 0.6.3 | AI script writer offline | — |
| Web extraction | trafilatura | 2.3.1 | article text from URLs | readability-lxml |
| PDF text | pypdf | 7.1.1 | BSD licence | PyMuPDF (AGPL) |
| DOCX | python-docx | 1.2.0 | import/export | — |
| Lint/format | ruff | 0.17.6 | — | black+flake8 |
| Tests | pytest | 9.2.0 | — | — |

### 5.3 GPU workers (each in its own uv project and venv)
The engines **cannot share one environment**: `qwen-tts` 0.1.1 pins `transformers==4.57.3` while `chatterbox-tts` 0.1.7 pins `transformers==5.2.0`, `torch==2.6.0` and `numpy<2` (R2, R6, R7). Each worker is a separate process with its own venv, speaking the same HTTP protocol (§8.2).

| Worker | Package / source | Licence | Models (HF IDs, verify) | Approx. VRAM | Capabilities |
|---|---|---|---|---|---|
| `qwen3` | `qwen-tts` 0.1.1, `transformers==4.57.3`, `accelerate==1.12.0` | Apache-2.0 | `Qwen/Qwen3-TTS-12Hz-1.7B-Base` (clone), `Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign` (design), `Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice` (instruct; optional) | 6–8 GB per 1.7B model | design ✔, clone ✔, instruct ✔ (Base model instruct support **must be tested**, R5), streaming ✔ |
| `voxcpm2` | `voxcpm` 2.0.3 | Apache-2.0 | `openbmb/VoxCPM2` | measure (2B; est. 6–8 GB) | design ✔, clone ✔, emotion/pace/style via text tags ✔, 30 languages |
| `chatterbox` | `chatterbox-tts` 0.1.7 (`torch==2.6.0`, `transformers==5.2.0`) | MIT | Turbo (350M) via `ChatterboxTurboTTS.from_pretrained`; original via `ChatterboxTTS.from_pretrained` (verify) | ~3–5 GB | clone ✔, paralinguistic tags `[laugh] [sigh] [gasp] [cough]` + more (verify full list) on Turbo, exaggeration/cfg on the original. **Built-in PerTh watermark (kept).** |
| `moss_ttsd` (experimental) | from `github.com/OpenMOSS/MOSS-TTSD` (pin a commit hash) | Apache-2.0 | `OpenMOSS-Team/MOSS-TTSD-v1.0` + its audio codec (verify ID; ~7 GB) | bf16 ≈ 18 GB + codec (doesn't fit); **int8 ≈ 9 GB** (est.) | native multi-speaker dialogue with zero-shot cloning, long-form |
| `tools` | `faster-whisper` 1.2.1, `audio-separator` 0.48.0, `deepfilternet-rs` 0.1.1, `silero-vad` 6.2.3 | MIT / MIT / MIT / MIT | Whisper `large-v3-turbo` (CT2); a Mel-Band RoFormer vocals model from `audio-separator --list_models` (record the filename); DeepFilterNet3 | ~2–5 GB while active | transcribe (word timestamps), separate vocals, denoise, VAD, take QA |
| `mock` | none (numpy) | — | — | 0 | all capabilities faked deterministically, for tests |

**Torch and CUDA:** use uv explicit PyTorch indices per project. Chatterbox: `torch==2.6.0` + `torchaudio==2.6.0` from `https://download.pytorch.org/whl/cu126`. The other GPU workers start with the newest torch their packages accept from the cu128 index (start at `torch==2.8.0`, verify). If anything breaks, fall back to `2.6.0+cu126` and record it. Every worker env must pass `torch.cuda.is_available() and torch.cuda.get_device_name(0)` → `RTX 4080 SUPER`.

**Attention:** FlashAttention 2 does not build on Windows. Use PyTorch SDPA (`attn_implementation="sdpa"`) everywhere (R8).

---

## 6. Architecture

### 6.1 Component diagram
```mermaid
flowchart LR
  subgraph Electron["Electron app"]
    M[Main process<br/>spawns backend, safeStorage,<br/>file dialogs, mic permission]
    P[Preload<br/>contextBridge: backendUrl, token, dialogs]
    R[Renderer: React UI<br/>Script Studio, Voice Library,<br/>Timeline, Mixer, Settings]
  end
  subgraph Backend["Python orchestrator (FastAPI, 127.0.0.1)"]
    API[REST + WebSocket API]
    DB[(SQLite library.db)]
    JQ[Job queue + scheduler]
    GM[GPU manager<br/>VRAM budget, LRU]
    AUD[Audio pipeline<br/>mixer, mastering, export via FFmpeg]
    AI[Script writer<br/>Claude / Ollama, source ingest]
  end
  subgraph Workers["GPU workers (separate venvs, HTTP)"]
    Q[qwen3]
    V[voxcpm2]
    C[chatterbox]
    MO[moss_ttsd exp.]
    T[tools: whisper, separator,<br/>deepfilter, VAD, QA]
    MK[mock]
  end
  FS[(Data dir D:\\Podsmith<br/>voices, projects, takes,<br/>models, envs, logs)]
  R -- HTTP/WS + bearer token --> API
  M -- spawn/kill --> Backend
  API --> DB
  API --> JQ --> GM --> Workers
  JQ --> AUD
  AI -- HTTPS --> Claude[(Anthropic API)]
  AI -- HTTP --> Ollama[(Ollama localhost:11434)]
  Workers --> FS
  AUD --> FS
  DB --- FS
```

### 6.2 Responsibilities
- **Electron main:** single-instance lock. Starts the backend (`uv run` in dev; bundled `uv.exe` with the data-dir env in prod) with `PODSMITH_PORT` (free port), `PODSMITH_TOKEN` (random 32 bytes), `PODSMITH_DATA_DIR` and `ANTHROPIC_API_KEY` (decrypted from safeStorage when present). Waits for `/health`. On quit it calls `POST /shutdown`; after 5 s it runs `taskkill /PID <pid> /T /F`. Handles microphone permission (`session.setPermissionRequestHandler` allows `media` only for the app origin), native file dialogs and "reveal in Explorer".
- **Preload:** exposes `window.podsmith = { backendUrl, token, openFile(), saveFile(), revealPath(), secrets.set/get-status() }` via `contextBridge`. There is no Node in the renderer.
- **Renderer:** all UI. It talks directly to the backend over HTTP and the `/ws` WebSocket with `Authorization: Bearer <token>`. Playback uses the Web Audio API.
- **Backend orchestrator:** the single source of truth (DB + files). It owns the job queue and worker lifecycle. It never imports torch, so it stays light and starts in under 2 s.
- **GPU manager:**
  - Knows each worker's measured VRAM, budgeting **14.5 GB** of the 16 GB.
  - Starts a worker process on demand and calls `/load`. When a new model needs room it evicts the least recently used model with `/unload`, killing the process if memory isn't released.
  - Before an Ollama call it unloads all TTS models, then lets them reload lazily.
  - Workers can stay alive with models unloaded, which avoids paying Python import time again.
- **Job scheduler:** a persistent queue in SQLite. It groups pending synthesis jobs **by engine and model** to minimise model swaps. It runs one GPU job at a time by default, with an option for two concurrent jobs when the combined VRAM fits. CPU jobs (mixing, encoding) run in parallel threads.
- **Workers:** stateless apart from loaded models and cached voice prompts. They read inputs from paths the backend gives them and write WAV output to paths the backend chooses. Each one watches its parent PID every 2 s and exits if the backend is gone (prevents orphans).

### 6.3 Directory tree
```
C:\Users\Chris\TTS\
├─ MASTER_PROMPT.md            # this file
├─ PROGRESS.md                 # agent memory / progress log
├─ README.md                   # user-facing: install, run, troubleshoot
├─ package.json                # npm workspaces root; scripts: dev, test, e2e, lint, dist
├─ apps/desktop/               # Electron app (electron-vite)
│  ├─ electron.vite.config.ts
│  ├─ electron-builder.yml
│  ├─ src/main/                # index.ts, backend-process.ts, secrets.ts, permissions.ts, ipc.ts
│  ├─ src/preload/index.ts
│  └─ src/renderer/
│     ├─ index.html, main.tsx, App.tsx, routes.tsx
│     ├─ api/                  # typed client (generated types), ws.ts, queries.ts
│     ├─ stores/               # zustand: project, playback, ui, undo
│     ├─ features/
│     │  ├─ voices/            # VoiceLibrary, CloneWizard, DesignStudio, Recorder, VoiceCard
│     │  ├─ script/            # ScriptEditor, LineRow, DeliveryControls, ImportDialog, CastPanel
│     │  ├─ ai-writer/         # SourcesPanel, OutlineEditor, GenerateView
│     │  ├─ timeline/          # Timeline, Track, Clip, TakePicker, Transport
│     │  ├─ mixer/             # MixerPanel, MusicBed, MasteringPresets
│     │  ├─ export/            # ExportDialog, presets
│     │  ├─ audition/          # EngineCompare
│     │  ├─ jobs/              # JobsDrawer
│     │  └─ settings/          # Engines, Models, Paths, LLM providers, Diagnostics, FirstRunWizard
│     ├─ components/ui/        # Button, Slider, Chip, Dialog, Waveform, Meter, Toast…
│     └─ styles/tokens.css
├─ backend/                    # uv project "podsmith-backend"
│  ├─ pyproject.toml, uv.lock
│  ├─ src/podsmith/
│  │  ├─ main.py               # entrypoint: parse env, start uvicorn
│  │  ├─ api/                  # routers: voices, projects, lines, takes, jobs, engines, ai, assets, export, settings, ws
│  │  ├─ db/                   # models.py (SQLModel), session.py, migrations/ (numbered SQL), seed.py
│  │  ├─ engines/              # registry.py, client.py (worker HTTP), gpu_manager.py, routing.py, delivery.py, tags.py
│  │  ├─ jobs/                 # queue.py, scheduler.py, handlers/{synthesize,clean,design,mix,export,ai}.py
│  │  ├─ audio/                # ffmpeg.py, io.py, loudness.py, timeline.py (gap model), mixer.py, mastering.py, export.py, captions.py, audiogram.py
│  │  ├─ script/               # format.py (parser/serializer §8.3), importers/{txt,md,docx}.py
│  │  ├─ ai/                   # providers/{base,claude,ollama}.py, ingest.py, prompts/, schemas.py, writer.py
│  │  ├─ voices/               # service.py, pack.py (.podsmith-voice), anchor.py
│  │  └─ util/                 # paths.py, hashing.py, logging.py, procs.py
│  └─ tests/
├─ engines/
│  ├─ sdk/                     # uv project "podsmith-engine-sdk": FastAPI worker base, protocol models, watchdog
│  ├─ qwen3/  ├─ voxcpm2/  ├─ chatterbox/  ├─ moss_ttsd/  ├─ tools/  └─ mock/
│  │   each: pyproject.toml (path-dep on ../sdk), uv.lock, src/<name>_worker/adapter.py, engine.json, tests/
├─ shared/protocol/            # JSON Schemas for API + worker protocol; codegen → TS types
├─ scripts/                    # setup.ps1, dev.ps1, download-models.py, gen-types.ps1, stress-2h.py, listening-pack.py
├─ qa/listening/               # per-phase listening samples (gitignored except README.md)
└─ tests/e2e/                  # Playwright Electron tests (use mock engine)
```

### 6.4 Data directory (runtime, outside the repo)
Default `D:\Podsmith`, chosen in the first-run wizard. It falls back to `%LOCALAPPDATA%\Podsmith` when D: doesn't exist. Paths never assume a drive letter; they always come from the `PODSMITH_DATA_DIR` setting.
```
<data>/library.db              # SQLite (WAL)
<data>/voices/<voice_id>/      # original/, cleaned/, anchor.wav, preview.wav, voice.json (mirror)
<data>/projects/<project_id>/  # takes/<line_id>/<take_id>.wav, assets/, renders/, exports/, sources/
<data>/assets/                 # global music & SFX library
<data>/models/hf/              # HF_HOME for all workers
<data>/envs/<worker>/          # venvs (prod; UV_PROJECT_ENVIRONMENT)
<data>/cache/                  # engine voice-prompt caches, temp
<data>/logs/                   # backend.log, worker-<name>.log (rotating, 10 MB × 5)
```

### 6.5 Key design decisions (with why)
1. **Every voice is anchored to a reference clip.** Cloned voices use their cleaned clip. Designed voices use the chosen candidate's audio. Synthesis is then *zero-shot cloning from the anchor* on any engine. *Why:* rendering every line from a text description drifts in timbre between lines, while an anchor keeps a speaker consistent across 2 hours. A designed voice still keeps its description, and an advanced toggle *"Render from description each line"* is offered on engines that support it, defaulting off.
2. **One engine per speaker by default.** Each Speaker has an engine, inherited from the voice's default. A per-line override exists with a warning icon ("may sound slightly different"). An opt-in **Smart routing** project setting sends lines with non-verbal tags to Chatterbox Turbo and strongly emotional lines to VoxCPM2. *Why:* different engines produce subtly different timbres from the same anchor.
3. **Takes are immutable and content-addressed.** `input_hash = sha256(engine_id, engine_version, model_id, voice_anchor_sha, normalized_text, delivery_json, seed, params_json)`. When the inputs are unchanged, the existing take is reused. *Why:* instant re-renders, safe resumes and cheap undo.
4. **The timeline is derived, not hand-placed.** A clip's start is `previous.end + gap(line)`, where `gap` can be negative for overlaps. Users can pin a manual offset. Backchannels anchor to a parent line. *Why:* edits and regenerations ripple naturally, and nobody has to hand-place 1,800 clips.
5. **Isolated worker venvs speaking HTTP.** *Why:* dependency conflicts (§5.3) and crash isolation. A CUDA OOM in one engine never takes down the app.
6. **FFmpeg for all DSP and encoding.** *Why:* it's one battle-tested, permissively usable dependency for resampling (soxr), EQ, compression, de-essing, loudnorm, MP3/AAC, chapters and MP4. It avoids GPL Python wrappers.
7. **Internal audio format:** 48 kHz, 32-bit float, mono WAV for takes; 48 kHz stereo for mixes. Engine output is resampled with `aresample=resampler=soxr` on ingest.
8. **Watermark policy:** the app adds no watermark. Chatterbox's built-in Resemble PerTh watermark is left intact, because the user chose to keep it. It is inaudible and only on Chatterbox-rendered lines. Engine cards show a "Watermarked (PerTh)" badge.

### 6.6 State, caching and concurrency
- The backend DB is authoritative. The renderer mirrors it through React Query and writes optimistically. Script edits are debounced 400 ms and sent with `PATCH /lines/batch`.
- Undo/redo runs in the renderer (Zustand middleware with 200 steps). Each step is a list of line patches, applied through the same batch API.
- The WebSocket `/ws` pushes `job.progress`, `job.done`, `job.failed`, `take.created`, `line.status`, `engine.status` and `gpu.vram` events. The renderer invalidates queries on these events.
- Voice prompt caches: workers may compute an engine-specific prompt from the anchor (e.g. Qwen's `create_voice_clone_prompt`, R5). They cache it in memory keyed by `anchor_sha`, and on disk under `<data>/cache/<engine>/<anchor_sha>.*` when the engine supports serialising it.

---

## 7. Data model

SQLite in WAL mode with foreign keys ON. IDs are ULID strings. Timestamps are UTC ISO-8601. Migrations are numbered SQL files in `backend/src/podsmith/db/migrations/` and applied at startup inside a transaction; the `schema_version` table is the record. Before each migration, back the DB up to `library.db.bak-<version>`.

```text
settings          key TEXT PK, value_json TEXT

voices            id PK, name TEXT NOT NULL, kind TEXT CHECK(kind IN ('cloned','designed')),
                  description TEXT NULL,               -- design prompt or free notes
                  language TEXT DEFAULT 'en', accent TEXT NULL ('en-AU','en-GB','en-US',…),
                  gender TEXT NULL, age_range TEXT NULL, tags_json TEXT DEFAULT '[]',
                  anchor_path TEXT NOT NULL, anchor_sha TEXT NOT NULL, anchor_transcript TEXT NOT NULL,
                  anchor_duration_ms INT, preview_path TEXT NULL,
                  default_engine TEXT NOT NULL, default_delivery_json TEXT DEFAULT '{}',
                  consent_source TEXT CHECK(consent_source IN ('self','consented','licensed','designed')),
                  consent_subject TEXT NULL, consent_note TEXT NULL, consent_at TEXT NOT NULL,
                  design_engine TEXT NULL, design_seed INT NULL,
                  created_at, updated_at, deleted_at NULL   -- soft delete, purge after 30 days
                  INDEX(name), INDEX(kind)

voice_clips       id PK, voice_id FK→voices ON DELETE CASCADE, role TEXT ('original','cleaned','segment'),
                  path TEXT, sha TEXT, duration_ms INT, transcript TEXT NULL,
                  clean_steps_json TEXT NULL, created_at

projects          id PK, name, type TEXT ('podcast','dialogue','narration','social'),
                  settings_json TEXT   -- gap model, smart routing, mastering preset, pace, room tone, export defaults
                  cover_path NULL, created_at, updated_at, deleted_at NULL

speakers          id PK, project_id FK CASCADE, name TEXT, color TEXT, voice_id FK→voices,
                  engine TEXT, engine_params_json TEXT DEFAULT '{}', pan REAL DEFAULT 0, gain_db REAL DEFAULT 0,
                  sort INT, persona TEXT NULL   -- used by AI writer
                  UNIQUE(project_id, name)

lines             id PK, project_id FK CASCADE, sort REAL NOT NULL,   -- fractional index for cheap reorder
                  kind TEXT CHECK(kind IN ('speech','backchannel','chapter','music_cue','sfx_cue','pause')),
                  speaker_id FK NULL, text TEXT NOT NULL DEFAULT '',
                  delivery_json TEXT DEFAULT '{}',  -- {emotion,intensity,speed,direction}
                  gap_ms INT NULL,                  -- NULL = automatic; negative = overlap
                  parent_line_id FK→lines NULL, anchor_ratio REAL NULL,   -- backchannels
                  pinned_start_ms INT NULL,         -- manual timeline placement override
                  engine_override TEXT NULL, seed INT NULL,
                  selected_take_id FK→takes NULL,
                  status TEXT ('draft','stale','queued','rendering','ready','qa_failed','error'),
                  cue_json TEXT NULL,               -- for music/sfx cues: asset_id, gain, fade, duck
                  created_at, updated_at
                  INDEX(project_id, sort), INDEX(project_id, status)

takes             id PK, line_id FK CASCADE, input_hash TEXT, engine TEXT, model_id TEXT, engine_version TEXT,
                  seed INT, params_json TEXT, path TEXT, duration_ms INT, sample_rate INT,
                  trim_start_ms INT DEFAULT 0, trim_end_ms INT DEFAULT 0, gain_db REAL DEFAULT 0,
                  qa_json TEXT,   -- {wer, cps, clipping, silence_ms, passed, reasons[]}
                  word_timings_json TEXT NULL, created_at
                  INDEX(line_id), INDEX(input_hash)

assets            id PK, project_id FK NULL (NULL = global library), kind ('music','sfx','image'),
                  name, path, sha, duration_ms, loudness_lufs REAL, created_at

timeline_items    id PK, project_id FK CASCADE, asset_id FK, track TEXT ('music','sfx'),
                  start_ms INT, end_ms INT NULL, offset_ms INT DEFAULT 0, gain_db REAL DEFAULT 0,
                  fade_in_ms INT DEFAULT 0, fade_out_ms INT DEFAULT 0, duck BOOLEAN DEFAULT 1, loop BOOLEAN DEFAULT 0

sources           id PK, project_id FK CASCADE, kind ('topic','url','file'), title, uri NULL,
                  text TEXT, token_estimate INT, status ('ok','error'), error NULL, created_at

ai_runs           id PK, project_id FK, provider ('claude','ollama'), model, preset, params_json,
                  outline_json NULL, status, usage_json NULL, error NULL, created_at

jobs              id PK, type ('synthesize','clean_voice','design_voice','preview','transcribe','mix','export',
                  'ai_outline','ai_segment','audition','moss_scene'),
                  project_id NULL, ref_id NULL, payload_json, priority INT DEFAULT 5,
                  status ('queued','running','done','failed','cancelled'), progress REAL DEFAULT 0,
                  attempts INT DEFAULT 0, error NULL, engine NULL, created_at, started_at, finished_at
                  INDEX(status, priority, created_at)

exports           id PK, project_id FK, preset_json, outputs_json, created_at
```

**Delivery JSON** (shared by lines and voice defaults):
```json
{ "emotion": "neutral|happy|excited|sad|angry|fearful|surprised|calm|serious|sarcastic|whisper|warm|playful",
  "intensity": 0.5, "speed": 1.0, "direction": "optional free text, e.g. 'leaning in, conspiratorial'" }
```
**Seed data:** `seed.py` creates the default settings, mastering presets, export presets and a gap-model preset per project type. No voices are seeded, because voices must be created through Flow A or B. The first-run wizard *offers* to design four starter voices (Australian male/female, British female, American male) with the design engine.

---

## 8. Interfaces and integrations

### 8.1 Backend REST API (prefix `/api/v1`, bearer token required, JSON)
Errors use `{ "error": { "code": "VOICE_NOT_FOUND", "message": "...", "details": {} } }` with the matching HTTP status. All list endpoints accept `?limit&cursor`.

| Method & path | Purpose |
|---|---|
| `GET /health` | `{status, version, data_dir, gpu:{name,vram_total,vram_free}, ffmpeg:bool}` (no auth) |
| `POST /shutdown` | graceful stop: cancel running jobs, stop workers |
| `GET/PUT /settings` | app settings (data dir change requires restart) |
| `GET /engines` | registry: id, status (`available`/`not_installed`/`unavailable`/`loading`/`ready`), capabilities, licence, watermark, measured VRAM/RTF |
| `POST /engines/{id}/install` | job: `uv sync` the worker env + download models |
| `POST /engines/{id}/selftest` | job: synthesize a fixed sentence, return take |
| `GET /voices` · `POST /voices` · `GET/PATCH/DELETE /voices/{id}` | voice CRUD (`DELETE` = soft delete) |
| `POST /voices/clone` | multipart files + consent → job `clean_voice` → draft voice |
| `POST /voices/{id}/clean` | re-run cleanup with step toggles |
| `POST /voices/design` | `{description, engine, n, audition_text, seed?}` → job → candidates |
| `POST /voices/design/{job_id}/save` | `{candidate_index, name, tags, accent}` → voice |
| `POST /voices/{id}/preview` | render audition paragraph on engine |
| `POST /voices/{id}/export` · `POST /voices/import` | `.podsmith-voice` zip (voice.json + anchor + cleaned clips + preview) |
| `POST /recordings` | upload WebM/Opus or WAV blob from recorder → converted 48 kHz WAV |
| `GET/POST /projects` · `GET/PATCH/DELETE /projects/{id}` | projects |
| `POST /projects/{id}/duplicate` · `POST /projects/{id}/backup` · `POST /projects/restore` | `.podsmith` zip |
| `GET/POST/PATCH/DELETE /projects/{id}/speakers[/{sid}]` | cast |
| `GET /projects/{id}/lines` | ordered lines incl. selected take summary |
| `PATCH /projects/{id}/lines/batch` | `{ops:[{op:'insert'|'update'|'delete'|'move', …}]}` atomically; returns new versions, marks lines stale |
| `POST /projects/{id}/import-script` | `{format, content | file}` → parsed preview `{speakers_detected, lines, warnings}`; `?commit=true` applies with cast mapping |
| `GET /projects/{id}/export-script?format=txt|md|docx` | serialized script |
| `POST /projects/{id}/render` | `{line_ids?: [], only_stale: true}` → enqueue synth jobs |
| `POST /lines/{id}/regenerate` | `{seed?: 'new'|int, engine?: str}` → new take |
| `GET /lines/{id}/takes` · `POST /lines/{id}/select-take` | takes |
| `PATCH /takes/{id}` | trim/gain |
| `GET /projects/{id}/timeline` | computed layout: `[{line_id, track, start_ms, end_ms, take_id, overlap}]` + items + chapters + total duration |
| `POST /projects/{id}/audition` | `{line_id, engines:[...]}` → one take per engine |
| `GET/POST/PATCH/DELETE /assets` · `/projects/{id}/timeline-items` | music/SFX |
| `POST /projects/{id}/mix` | full mixdown preview → job → `renders/mix.wav` + loudness report |
| `POST /projects/{id}/export` | `{preset | custom}` → job → files |
| `POST /projects/{id}/ai/sources` | add topic/url/file → extraction |
| `POST /projects/{id}/ai/outline` · `PUT /projects/{id}/ai/outline` | generate / save edited outline |
| `POST /projects/{id}/ai/script` | `{segment_ids?}` → streams segments into lines (progress via WS) |
| `GET /ai/ollama/models` | proxy `/api/tags` of local Ollama |
| `GET /jobs?status=` · `POST /jobs/{id}/cancel` · `POST /jobs/{id}/retry` | queue |
| `GET /files/{opaque_id}` | streams audio/images by DB-registered path only (no raw paths; range requests supported) |
| `WS /ws?token=` | events (§6.6) |

Generate the TS types from FastAPI's OpenAPI with `openapi-typescript` (pin at install) via `scripts/gen-types.ps1`. The renderer uses only the generated types.

### 8.2 Worker protocol (backend → worker, `127.0.0.1:<port>`, header `X-Podsmith-Token`)
The engine SDK (`engines/sdk`) implements the HTTP server, auth, watchdog, logging and error mapping. Each adapter implements the `EngineAdapter` interface:

```python
class EngineAdapter(Protocol):
    def manifest(self) -> EngineManifest: ...        # static: from engine.json
    def load(self, model: str) -> LoadResult: ...    # returns measured VRAM
    def unload(self, model: str | None) -> None: ...
    def prepare_voice(self, anchor: VoiceRef) -> PreparedVoice: ...   # cache prompt
    def synthesize(self, req: SynthRequest) -> SynthResult: ...
    def design(self, req: DesignRequest) -> list[SynthResult]: ...    # if capability
    def synthesize_dialogue(self, req: DialogueRequest) -> DialogueResult: ...  # MOSS only
```

| Endpoint | Body → Response |
|---|---|
| `GET /manifest` | `EngineManifest {id, name, version, licence, watermark, models:[{id, hf_repo, size_gb, role}], capabilities:{clone, design, instruct, emotion_tags, nonverbal_tags:[...], speed_native, dialogue_native, max_chars, sample_rate, languages}}` |
| `GET /health` | `{ok, loaded_models, vram_used_mb}` |
| `POST /load` · `POST /unload` | `{model}` |
| `POST /synthesize` | `SynthRequest {text, voice:{anchor_path, anchor_transcript, anchor_sha}, delivery, nonverbal_tags_allowed, seed, params, out_path}` → `{out_path, sample_rate, duration_ms, engine_version, warnings[]}` |
| `POST /design` | `{description, text, n, seed, out_dir}` → `[{out_path, seed}]` |
| `POST /dialogue` | `{turns:[{speaker_key, text}], speakers:{key: VoiceRef}, seed, out_path}` → `{out_path, segments:[{turn_index, start_ms, end_ms}] | null}` |
| tools worker: `POST /transcribe` (`word_timestamps`), `/separate`, `/denoise`, `/vad`, `/qa` | see §8.5 |

Workers write WAV files themselves. The backend resamples them to 48 kHz float on ingest. Text longer than `max_chars` is split by the backend at sentence boundaries, rendered in pieces and joined with 60 ms crossfades. Splitting happens before the worker call.

### 8.3 Podsmith script format (import/export, also the AI target)
UTF-8 text. One element per line, blank lines ignored. The format must round-trip exactly (property-tested).
```
# Chapter: Cold open                       → chapter marker
{music: intro-theme fade=2s duck=off}      → music cue (asset by name)
{sfx: door-creak}                          → sfx cue
{pause: 1.5s}                              → pause element
MIA: G'day and welcome back to the show.   → speech; speaker = text before first ':' (case-insensitive match to cast)
JACK (excited, 0.8): No way, you actually did it? [laugh]
                                           → (emotion[, intensity][, speed=1.1][, "direction"]) ; inline [tags]
JACK (over -300ms): Hang on—               → overlap: starts 300 ms before previous ends
MIA (bc): yeah                             → backchannel on the previous line (anchor_ratio 0.6 default)
MIA (bc @0.3): mm-hm                       → backchannel at 30% of previous line
MIA (gap 800ms): So… where do we start?    → explicit gap
```
- Unknown speakers on import produce a mapping dialog (map to existing cast, or create a new speaker and pick a voice).
- Parse errors don't abort the import. They become warnings with line numbers, and the line is imported as plain text.
- Plain `NAME: text` scripts from anywhere import with no extra markup. Lines without `NAME:` attach to the previous speaker. A first line without any speaker goes to a "Narrator" speaker.
- DOCX import reads the paragraphs and applies the same rules. MD import strips markdown emphasis but keeps `#` chapters.

### 8.4 External integrations (the only allowed network calls)
| Service | When | Details |
|---|---|---|
| Hugging Face Hub | model install only | `huggingface_hub` downloads into `HF_HOME=<data>/models/hf`, with resume and a progress callback to the job. No token by default. If a repo is gated → stop-and-ask. |
| PyPI / PyTorch index / uv | env install only | `uv sync --frozen` per worker |
| Anthropic API | AI writer, when the user picks Claude | §8.6 |
| Ollama | AI writer, when the user picks Ollama | `http://127.0.0.1:11434` (configurable) |
| User-supplied URLs | AI source ingest | httpx GET, 20 s timeout, 10 MB cap, `User-Agent: Podsmith/1.0` (generic, no personal data), then trafilatura extraction |
| winget (optional) | first-run, if FFmpeg missing and user agrees | install a shared FFmpeg build (§14) |

### 8.5 Audio pipelines
**A. Voice cleanup** (tools worker plus FFmpeg; each step can be toggled and its outputs are stored):
1. Decode and convert to 48 kHz mono float.
2. Music and background detection: a simple heuristic based on the separator's instrumental-stem energy. Above −30 dBFS RMS, suggest step 3.
3. **Vocal isolation** (optional) with audio-separator and a Mel-Band RoFormer vocals model (R10).
4. **Denoise** with DeepFilterNet3 (`deepfilternet-rs`), at an attenuation limit of 18 dB by default so the voice doesn't sound robotic.
5. **VAD trim** with silero-vad: remove leading and trailing silence and collapse internal silences longer than 700 ms down to 300 ms.
6. **Loudness:** normalise to −20 LUFS integrated with a −3 dBTP ceiling.
7. **Segment selection:** choose the best contiguous 8–12 s window. Score it by speech ratio, SNR estimate, no clipping, and ending on a sentence boundary from the word timestamps. That window becomes the default `anchor.wav`, because Qwen3 recommends 3–10 s references (R5). The user can drag a region in the waveform to override it. Keep the full cleaned audio as well, for engines that benefit from longer references.
8. **Transcribe** the anchor (and the full clip) with faster-whisper `large-v3-turbo`, `language="en"` and word timestamps.

**B. Synthesis of a line:**
1. Normalise the text: smart quotes, numbers left as-is (engines handle them), and the `text_transforms` hook (a no-op in v1).
2. Map the tags (§8.7).
3. Map the delivery (§8.7).
4. Call the worker.
5. Ingest: resample, trim leading/trailing silence with VAD (keep 40 ms of padding), and add 5 ms fades.
6. Apply per-line leveling to −20 LUFS short-term, clamped to ±6 dB.
7. Run QA (C).
8. Save the take, and select it when it passes QA or when it's the first take.

**C. Take QA** (tools worker `/qa`):
- `wer`: transcribe the take and compare with the intended text (strip tags, normalise case and punctuation, numbers via `inflect`-style normalisation). **Fail if WER > 0.20** for lines of 4 words or more.
- `cps` (characters per second of spoken text): **fail if outside 6–25**. This catches truncation and rambling.
- `clipping`: fail if more than 0.1 % of samples are at |x| ≥ 0.999.
- `silence`: fail if there's an internal silence longer than 2.0 s.
- `duration_ratio` versus the estimated duration (`chars / 15 cps`): fail if below 0.4 or above 2.5.
- On failure, auto-retry with a new seed up to **2** times (configurable). Keep the best take by fewest failed checks, then lowest WER, and mark the line `qa_failed` if all attempts fail. Store the word timestamps from QA for captions.

**D. Timeline gap model** (`audio/timeline.py`, pure functions, fully unit-tested):
- Base gaps: same-speaker continuation **120 ms**; speaker change **280 ms**; after a question (`?`) **200 ms**; after a chapter marker **900 ms**; after a sentence ending in `…`/`—` **60 ms**.
- Jitter: a uniform ±70 ms, seeded by `line_id` so it's deterministic.
- Project **Pace** slider (0.6–1.6) multiplies all automatic gaps. Per-project-type defaults: podcast 1.0, dialogue 0.85, narration 1.3 (with 450 ms between sentences of the same speaker), social 0.7.
- An explicit `gap_ms` overrides the computed gap. A negative `gap_ms` is an overlap, clamped so a line can't start before the previous line's start + 150 ms.
- Backchannels are placed at `parent.start + anchor_ratio × parent.duration` on their own speaker track. They don't advance the main cursor and are mixed at −4 dB.
- `pinned_start_ms` overrides everything, and the following lines flow from the pinned clip's end.
- The model outputs the layout and total duration. The same function feeds the timeline UI, mixdown and captions, so there is one source of truth.

**E. Mixdown and mastering** (`audio/mixer.py`, `mastering.py`):
1. Per speaker track: place takes into a float32 buffer, using `numpy.memmap` for projects over 30 min. Apply the speaker's gain and pan (default centre; the "Podcast stereo" option pans hosts ±15 %).
2. Speaker bus chain (FFmpeg): `highpass=f=70`, a gentle de-esser (`deesser=i=0.4`), `acompressor=threshold=-20dB:ratio=2.5:attack=10:release=150`, and a light presence EQ. Each step can be toggled per project.
3. Music and SFX: place the timeline items. **Ducking:** build a speech-activity envelope from the placed takes (any speaker active, with a 150 ms look-ahead), then apply the configured duck (−12 dB by default) to duck-enabled items, with 250 ms attack and 600 ms release. This is deterministic and testable, unlike sidechaincompress.
4. Optional **room tone**: a low-level pink-noise bed (−60 dBFS), enabled by default for dialogue, to glue lines together.
5. Sum to stereo, then run **two-pass loudnorm** (`loudnorm=I=<target>:TP=<tp>:LRA=11:print_format=json`, measure, then apply with `linear=true`), then `alimiter` at the true-peak ceiling.
6. Write a loudness report (integrated LUFS, true peak, LRA). Verify it against the target with pyloudnorm, within ±1 LU.

**F. Exports** (`audio/export.py`):
- WAV 48 kHz 24-bit, FLAC, MP3 (libmp3lame, 192 kbps CBR stereo or 96 kbps mono by default), M4A (AAC 160 kbps).
- ID3/MP4 tags: title, show (album), artist, episode number, year, comment, cover art.
- **Chapters:** chapter-marker lines become an FFmpeg ffmetadata `[CHAPTER]` block, embedded in MP3 (ID3 CHAP) and M4A. A Podcasting 2.0 `chapters.json` is also written.
- **Stems:** one WAV per speaker, plus music and SFX, all the same length.
- **Subtitles:** SRT and VTT built from the line layout plus word timings, with at most 42 characters per row, 2 rows per cue and cues of 1–7 s, plus optional speaker labels.
- **Transcript:** TXT, MD or DOCX (speaker names, optional timestamps).
- **Audiogram MP4** (`audio/audiogram.py`): 1080×1920, 1080×1080 or 1920×1080; background colour or image; `showwaves` waveform; burned-in ASS captions with word-by-word highlight from the word timings; speaker name label; H.264 + AAC. The user selects a time range for clips.

### 8.6 AI script writer (`backend/src/podsmith/ai/`)
**Provider interface:** `generate_outline(ctx) -> Outline` and `generate_segment(ctx, outline, segment_id, running_summary) -> ScriptSegment`. Both return pydantic models defined in `ai/schemas.py`:
```python
class OutlineSegment(BaseModel):
    id: str; title: str; goal: str; key_points: list[str]; target_minutes: float; speakers: list[str]
class Outline(BaseModel):
    title: str; summary: str; segments: list[OutlineSegment]
class ScriptLine(BaseModel):
    kind: Literal["speech","backchannel","chapter","music_cue","sfx_cue","pause"]
    speaker: str | None            # must be a cast key
    text: str
    emotion: Literal[...same enum as delivery...] = "neutral"
    intensity: float = 0.5
    direction: str | None = None
    overlap_ms: int | None = None  # negative values = overlap
class ScriptSegment(BaseModel):
    segment_id: str; lines: list[ScriptLine]; summary_for_next: str
```
- **Length control:** target words = minutes × 150 wpm. The outline divides the minutes between segments. Each segment prompt states its word budget, and the writer checks ±20 % and re-prompts once if the result is outside that.
- **Presets** (`ai/prompts/presets/*.md`): Co-host chat, Interview, Debate, News roundup, Explainer, Storytelling/audio drama, Comedy banter, Narration (single voice), Social short (30/60/90 s hook-first). Each preset defines structure, pacing, backchannel density and tag usage.
- **Australian mode:** Australian spelling (colour, organise), natural idiom used sparingly and never as caricature, metric units, and AU date formats.
- **Non-verbal tags and backchannels:** use only tags in the union of the cast engines' supported tags, as passed in the prompt. Backchannels are optional per preset.
- **Source ingest:**
  - URLs go through trafilatura; PDFs through pypdf (text per page, with a warning for scanned PDFs that have no text); DOCX through python-docx; TXT/MD read directly.
  - Sources are stored as editable text.
  - If the total exceeds ~400k tokens (`count_tokens` for Claude), each source is summarised first with the selected model. Never silently truncate; tell the user (Common Pitfalls, R14).
- **Claude provider** (anthropic 2.12.0; read the SDK README before coding, R14):
  - Default model **`claude-opus-5-5`**. Settings list `claude-sonnet-5-5` and `claude-haiku-5-5` as cheaper options. Use exact IDs only, with no date suffixes.
  - Structured output via `client.messages.parse(..., output_format=Outline)`. Segments stream through the SDK's streaming helper with the same `output_format` model, so the UI shows progress (verify the helper's exact name in the installed SDK). Fall back to `output_config={"format": {"type":"json_schema", ...}}` if needed. **No assistant prefill** (it returns a 400 on current models).
  - `output_config={"effort": "medium"}` by default (Opus 5.5's default is medium; set it explicitly). Do not send `thinking` disabled, `budget_tokens`, `temperature` or `top_p`: they return 400s on current models.
  - `max_tokens`: 16,000 for the outline; 64,000 for streaming segment calls.
  - **Prompt caching:** the system prompt (preset + rules) followed by the source documents goes first as a stable prefix with `cache_control: {"type": "ephemeral"}`. The outline and every segment call reuse it. Never put timestamps or IDs in the prefix. Log `usage.cache_read_input_tokens` to verify.
  - **Refusal handling:** check `stop_reason` before reading content. Handle `refusal` (show `stop_details.explanation`) and `max_tokens` (offer retry with a higher limit or a smaller segment). Enable server-side fallbacks with `betas=["server-side-fallback-2026-07-01"]` and `fallbacks="default"` on the `client.beta.messages` path (verify the parse/stream helpers accept it; if not, omit fallbacks and document it).
  - Errors: catch most-specific first: `RateLimitError` (respect `retry-after`), then `APIStatusError`, then `APIConnectionError`. The SDK already retries twice.
  - The API key is stored with Electron `safeStorage` (Windows DPAPI) and passed to the backend through an env var at spawn. The renderer never sees the key after it's entered. `ant auth` profiles are also honoured if present.
- **Ollama provider:**
  - Use `ollama.Client(host).chat(model, messages, format=<JSON schema from the pydantic model>, options={"num_ctx": 32768}, keep_alive=0)`, then validate with pydantic and retry once on validation failure.
  - Before calling, the GPU manager unloads TTS models. `keep_alive=0` frees VRAM afterwards.
  - The model dropdown is populated from `/api/tags`. Recommend in the UI that a 14B–32B instruct model gives good scripts on 16 GB, but don't hard-code a model name.

### 8.7 Delivery and tag mapping (`engines/delivery.py`, `engines/tags.py`)
- **Unified non-verbal tags:** `[laugh] [chuckle] [sigh] [gasp] [breath] [cough] [clears throat] [hmm] [whisper]…[/whisper]`. Each engine manifest lists the tags it supports natively, with their native spelling. Unsupported tags are stripped before synthesis and recorded in `warnings`. The line row shows an amber "tag dropped by <engine>" badge.
- **Emotion and intensity mapping:**
  - **Qwen3:** an `instruct` string from the template `"{Emotion} tone{, intensity word}. {direction}"`, where the intensity words are slightly / clearly / very. Test whether the **Base (clone)** model honours instruct (R5). If it doesn't, Qwen3 cloned voices report `instruct: false`, the UI disables emotion controls for that speaker with a tooltip suggesting VoxCPM2 or Chatterbox, and `CustomVoice`/`VoiceDesign` instruct is used only where it applies.
  - **VoxCPM2:** its documented emotion, pace and style text-tag syntax (verify the exact syntax in the VoxCPM2 docs, R9).
  - **Chatterbox (original):** `exaggeration = 0.5` for neutral, otherwise `0.35 + 0.8 × intensity` (clamped 0.25–1.2), and `cfg_weight = 0.3` when exaggeration > 0.7, else 0.5 (verify the parameter names).
  - **Chatterbox Turbo:** tags only. Emotion falls back to a matching tag where natural (e.g. `excited` with high intensity adds nothing; `laughing` maps to `[laugh]`).
- **Speed:** use the native parameter when the engine has one. Otherwise apply post-synthesis `atempo` (0.5–2.0, pitch-preserving) on ingest, and include the speed in the take hash.

### 8.8 MOSS-TTSD scene mode (experimental, last phase)
- The user selects a contiguous block of speech lines (≤ 5 speakers, ≤ ~10 min) and chooses **Render as scene (MOSS)**.
- The backend builds `DialogueRequest` from the lines and speaker anchors and calls `/dialogue`. The result is one clip on a special "scene" track. If MOSS returns segment timings, the lines get sub-clip references for captions. Otherwise, captions come from transcribing the result.
- Load the model in **int8** (bitsandbytes ≥ 0.43 supports Windows, verify), or int4 if int8 doesn't fit. Run the codec on the GPU after the talker is offloaded, or on the CPU. If it cannot run within 14.5 GB, mark it `unavailable` with the measured numbers.

---

## 9. UI/UX and design

**Look:** a dark, professional audio tool (Descript/DAW feel) that's compact, keyboard-first and waveform-centric. **Accessibility target:** WCAG 2.2 AA contrast, full keyboard operation, visible focus rings, `aria-label` on icon buttons, and respect for `prefers-reduced-motion`.

### 9.1 Design tokens (`styles/tokens.css`, exposed to Tailwind via `@theme`)
```css
:root {
  --bg: #0e1014; --surface: #161920; --surface-2: #1d212a; --surface-3: #262b36;
  --border: #2b313d; --text: #e7e9ee; --text-muted: #9aa3b2; --text-faint: #6b7383;
  --accent: #f5a524; /* "on air" amber */ --accent-contrast: #1a1203;
  --success: #22c55e; --warning: #eab308; --danger: #ef4444; --info: #38bdf8;
  --spk-1: #60a5fa; --spk-2: #f472b6; --spk-3: #34d399; --spk-4: #fbbf24;
  --spk-5: #a78bfa; --spk-6: #fb923c; --spk-7: #2dd4bf; --spk-8: #f87171;
  --radius: 8px; --radius-sm: 5px; --space: 4px;
  --font-ui: "Inter", system-ui, sans-serif; --font-mono: "JetBrains Mono", ui-monospace, monospace;
}
```
Fonts are bundled locally (OFL licence) with no CDN. Base size 13 px, line rows 36 px, timecodes in mono.

### 9.2 Screens
| Screen | Purpose | Key components |
|---|---|---|
| **Home** | recent projects, new project, quick actions | ProjectCard grid, "New from AI", "New voice" |
| **Voice Library** | browse and manage voices | search, filter chips (kind, accent, engine, tags), VoiceCard (play preview, badges: cloned/designed, consent, licence), detail drawer |
| **Clone Wizard** | Flow A | Dropzone, Recorder (prompts, meter), ConsentStep, CleanupStep (A/B waveforms, step toggles, region select), TranscriptEditor, SaveStep |
| **Design Studio** | Flow B | description box + attribute chips, engine select, candidate grid with play/regenerate/save |
| **Project – Script** (default) | write and direct | CastPanel (left), virtualised ScriptEditor (centre) with LineRow (speaker pill, text, tag autocomplete on `[`, emotion chip, intensity slider, status dot, play, regenerate, takes count), Inspector (right: delivery, gap/overlap, engine override, seed, QA report) |
| **Project – Timeline** | arrange and review | Transport (play, loop, timecode, zoom), tracks per speaker + scene + music + SFX, Clip (waveform, drag, trim handles, context menu: regenerate, takes, pin/unpin), chapter ruler, playhead follows |
| **Project – Mix** | music, SFX, mastering | asset browser, item inspector (gain, fades, duck, loop), bus toggles, mastering preset, loudness meter, "Render mix" |
| **Export** | output | presets (Podcast MP3, Master WAV, Stems, Social clip, Subtitles only), options, output folder, progress, "Reveal" |
| **AI Writer** | Flow D | SourcesPanel (cards with status), preset + params form, OutlineEditor (drag-reorder segments, edit minutes), Generate view with per-segment progress |
| **Audition** | compare engines | grid of engine × take with play, QA scores, "Use this" |
| **Settings** | config | Engines (install, status, VRAM/RTF, licence, watermark badge, self-test), Models (sizes, location), Paths (data dir), LLM (Claude key, model, effort; Ollama host and model), Audio (input device, defaults), Diagnostics (logs viewer, GPU info, export debug bundle) |
| **Jobs drawer** | global | queue list with progress, ETA, cancel/retry; status bar shows GPU VRAM and active engine |
| **First-run wizard** | setup | data dir → GPU/FFmpeg checks → engine selection with sizes → install progress → self-test → optional starter voices |

### 9.3 Keyboard shortcuts
`Space` play/pause · `Ctrl+Enter` render and play current line · `Ctrl+Shift+Enter` render all stale · `Enter` new line · `Tab`/`Shift+Tab` next/previous speaker · `Alt+↑/↓` move line · `Ctrl+D` duplicate line · `Ctrl+R` regenerate (new seed) · `Ctrl+Z`/`Ctrl+Y` undo/redo · `Ctrl+F` search · `[` opens tag autocomplete · `J/K/L` timeline shuttle · `Ctrl+E` export.

### 9.4 States
Every list and panel has designed **empty** states (e.g. "No voices yet: clone one or design one"), **loading** skeletons, and **error** states with retry and a "copy details" button. Long jobs always show progress and an ETA. Destructive actions use a confirmation dialog that names the item. The app must never show a raw stack trace to the user.

---

## 10. Security, privacy and compliance

### 10.1 Local attack surface
- The backend and workers bind to **127.0.0.1 only**, on random ports. Every request needs the per-launch token (bearer header for the backend, `X-Podsmith-Token` for workers). CORS allows only the app origin.
- File access only through `GET /files/{opaque_id}` for DB-registered paths. Normalise and verify that every path is inside the data dir (prevents path traversal). Uploads are checked by magic bytes, with a 2 GB size cap.
- Electron: `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`, `webSecurity: true`, a strict CSP (`default-src 'self'; connect-src 'self' http://127.0.0.1:* ws://127.0.0.1:*; media-src 'self' blob: http://127.0.0.1:*; img-src 'self' data: blob: http://127.0.0.1:*`). No remote content is loaded and `window.open` is disabled.

### 10.2 Secrets
The Anthropic API key is kept only in Electron `safeStorage`. It is never written in plain text, never logged and never sent to the renderer after entry. Logs scrub anything matching `sk-ant-`. `.env` is gitignored, and `.env.example` holds only names.

### 10.3 Privacy
No telemetry, analytics or crash upload. Voice data never leaves the machine. URL fetches use a generic User-Agent. The "export debug bundle" feature excludes audio and keys unless the user ticks boxes to include them.

### 10.4 Licensing and responsible use
- **Commercial-use rule:** only engines and models whose weights *and* code allow commercial use: Qwen3-TTS (Apache-2.0), VoxCPM2 (Apache-2.0), Chatterbox (MIT), MOSS-TTSD (Apache-2.0). **Excluded:** XTTS-v2 (CPML non-commercial), F5-TTS (CC-BY-NC weights), Fish Audio S2 (research licence), Higgs Audio v2/v3 (custom or non-commercial), IndexTTS2 (custom licence with limits), VibeVoice-TTS (official code and weights withdrawn by Microsoft). Each engine manifest carries its licence, and the Engines screen shows it. Before adding any engine, check the LICENSE file and model card and record the result in §16.
- The app stores a **consent record** for every cloned voice (§4 Flow A step 3) and won't save a cloned voice without the attestation.
- **Watermarks:** the app adds none. Chatterbox's PerTh watermark remains intact (rule 0.6).
- Dependency licences: avoid GPL/AGPL Python dependencies in the shipped app (that's why pypdf replaces PyMuPDF and FFmpeg CLI replaces pedalboard). Use an LGPL/GPL **FFmpeg binary** only as an external executable. `npm run licenses` writes a third-party licence report into the installer's `resources/licenses/`.

### 10.5 Data safety
Soft delete with a 30-day purge for voices and projects. The DB is backed up before migrations. Takes are immutable. Atomic writes (temp file → rename) for every file the app produces.

---

## 11. Testing and quality

### 11.1 Commands
```powershell
npm run lint            # eslint + tsc --noEmit (all workspaces) + ruff check (backend, engines)
npm test                # vitest (renderer, main) 
npm run e2e             # playwright electron tests (mock engine, no GPU)
cd backend; uv run pytest -q                       # unit + integration (mock engine)
cd engines/<name>; uv run pytest -q -m "not gpu"   # adapter unit tests
cd engines/<name>; uv run pytest -q -m gpu         # real model tests (GPU, downloads required)
uv run python scripts/stress-2h.py --engine mock   # long-form pipeline test (fast)
uv run python scripts/stress-2h.py --engine qwen3 --lines 120   # real-engine sample
```

### 11.2 Required coverage
- **Pure logic, at least 90 % line coverage:** script parser/serializer (with property-based round-trip tests using `hypothesis`), gap model, take hashing, delivery/tag mapping, chapter/caption builders, loudness targets, VRAM budgeting/LRU decisions, job scheduler ordering and resume.
- **Integration (mock engine):** clone flow with fixture audio; design → save → render; import → render → mix → export, asserting file existence, duration ± 50 ms, LUFS within ±1 LU, chapters present (ffprobe) and SRT timings monotonic; crash-resume (kill the backend mid-queue and restart: no duplicate takes, the queue continues).
- **Worker contract tests:** a shared test suite in `engines/sdk/testing.py` that every adapter runs (manifest schema, load/unload idempotence, synthesize writes a valid WAV, unsupported tags are reported, seeds are deterministic where the engine supports it).
- **GPU tests (`-m gpu`)** per engine: synthesize 3 fixed sentences with a fixture anchor. Assert QA passes (WER ≤ 0.2) and record VRAM, RTF (real-time factor) and load time into `PROGRESS.md`.
- **Fixture audio:** commit no third-party voice audio. In the qwen3 phase, create `tests/fixtures/anchor_en_au.wav` by designing a voice with Qwen3 VoiceDesign, and store it (with its prompt) under `backend/tests/fixtures/`. Before that phase, use the mock engine and generated tones.
- **E2E (Playwright + Electron):** first-run wizard (mock engine), create a designed voice (mock), new project with 2 speakers and 5 lines, render all, timeline shows 5 clips, export MP3 exists. Also: import script with an unknown speaker → mapping dialog.

### 11.3 Audio QA in CI and phase checks
`scripts/listening-pack.py --phase NN` renders the listening set and writes `qa/listening/phase-NN/report.json` with WER, CPS, LUFS and clipping per file. The phase passes only when all automated checks pass. The user's subjective listening checklist goes into `PROGRESS.md` and doesn't block the build.

### 11.4 Lint, format and types
ESLint (typescript-eslint, react-hooks) and Prettier for TS. Ruff (lint + format) for Python, with `ruff check --select E,F,I,B,UP,SIM`. Pyright (basic mode) on backend and SDK. Treat warnings as errors in `npm run lint`.

### 11.5 CI
There is no remote CI in v1, because it's a local project with no GitHub remote. `npm run check` runs lint, unit and integration tests, and e2e. Run it before every phase is marked complete. Add `.github/workflows/check.yml` (Windows runner, mock engine only) so CI is ready if a remote is added later.

---

## 12. Phased build plan

Each phase leaves the app in a working state. Phases 0–4 are the **MVP milestone** (voices + dialogue render + MP3 export).

### Phase 0 — Scaffold, toolchain, app shell
**Goal:** a monorepo whose Electron window starts the Python backend and shows "Backend connected".
**Depends on:** nothing.
**Tasks:**
1. `git init`, `.gitignore` (node_modules, .venv, dist, out, `*.wav`, `qa/listening/**` except README, `.env`), `.editorconfig`, `PROGRESS.md` from the §0 template, `README.md` stub.
2. Root `package.json` with npm workspaces (`apps/*`) and scripts `dev`, `lint`, `test`, `e2e`, `check`, `dist`, `licenses`.
3. Scaffold `apps/desktop` with electron-vite (React + TS template). Pin all §5.1 versions. Set up Tailwind v4 with `tokens.css`, bundle the Inter and JetBrains Mono fonts locally, and build the dark app frame: sidebar nav (Home, Voices, Projects, Settings), status bar, toasts.
4. `backend/` uv project (Python 3.12) with FastAPI app, `/health`, token auth middleware, CORS, logging to `<data>/logs`, settings loader from env, SQLite init with migration runner (migration 001 = full §7 schema) and `seed.py`.
5. `engines/sdk/` uv project: worker server base (auth, `/manifest`, `/health`, `/load`, `/unload`, error envelope, parent-PID watchdog, logging) and `testing.py` contract suite.
6. `engines/mock/` worker. Synthesize = a deterministic sine/noise "babble" whose duration follows the text length (15 cps), with pitch derived from `anchor_sha` so different voices are distinguishable. Design = 3 variants. Supports all tags.
7. Electron main: `backend-process.ts` (spawn `uv run --project backend podsmith-backend` in dev, poll `/health` with backoff for 30 s, show an error screen with log excerpt if it fails), safeStorage secrets module, permissions handler, single-instance lock, clean shutdown with process-tree kill.
8. `scripts/setup.ps1`: checks Node, uv, NVIDIA driver (`nvidia-smi`) and FFmpeg, offers the winget shared-FFmpeg install (§14), runs `npm ci` and `uv sync` for backend, sdk and mock. `scripts/dev.ps1` runs everything.
9. Tooling: ESLint, Prettier, Ruff, Pyright, Vitest, Playwright (Electron), pytest. Add a first e2e test: the app launches and shows "Backend connected".
10. `scripts/gen-types.ps1`: OpenAPI → TS types.

**Acceptance criteria:**
- [ ] `npm run dev` opens the dark Podsmith window, and the status bar shows "Backend connected · GPU: NVIDIA GeForce RTX 4080 SUPER · FFmpeg ✓".
- [ ] Closing the window leaves no `python.exe`/`uv.exe` processes belonging to Podsmith (check with `Get-Process`).
- [ ] `library.db` is created in the data dir with all §7 tables.
- [ ] `npm run check` passes.

**Verify:**
```powershell
npm run check
Get-Process python, uv -ErrorAction SilentlyContinue   # after closing app: expected none from Podsmith
```
**Notes / pitfalls:**
- uv will download CPython 3.12. Don't use the system Python 3.10.6.
- Kill the process tree on Windows (`taskkill /T /F`), because `uv run` spawns a child python process (R11).
- If TypeScript 7.0 breaks a tool in the chain, pin the newest TS that works and record it.

### Phase 1 — GPU manager, job queue, Qwen3-TTS worker
**Goal:** the backend can synthesize and design speech with Qwen3-TTS through a persistent job queue.
**Depends on:** Phase 0.
**Tasks:**
1. `engines/registry.py`: discovers `engines/*/engine.json` (dev) or `<resources>/engines` (prod), tracks install status and spawns workers (`uv run --project engines/<id> <id>-worker --port … --token …` with `HF_HOME` set).
2. `gpu_manager.py`: VRAM budget (14.5 GB), measured VRAM per model (from `/load` and `nvidia-smi --query-gpu=memory.used`), LRU eviction, kill-on-leak (memory not freed within 10 s of `/unload` → restart worker), exposes a `gpu.vram` WS event.
3. `jobs/queue.py` + `scheduler.py`: persistent queue, priorities, grouping by engine/model, cancellation, retry with backoff, resume on startup (`running` → `queued`), progress events.
4. `engines/qwen3/`: uv project with pins (§5.3), cu128 torch (verify), `attn_implementation="sdpa"`. Adapter: load Base / VoiceDesign / CustomVoice lazily; `prepare_voice` via `create_voice_clone_prompt` (verify signature) cached by `anchor_sha`; `synthesize` via `generate_voice_clone` with seed pinning; `design` via `generate_voice_design` producing n candidates with different seeds; test whether instruct works on Base and set the `instruct` capability from the result.
5. Model download manager: `huggingface_hub.snapshot_download` with progress → job progress; disk-space check before download.
6. Text chunking for long lines (> `max_chars`) with crossfade join.
7. `POST /engines/{id}/install`, `/selftest`; the Settings → Engines screen lists engines with status, install button, progress, licence and self-test playback.
8. Create the fixture anchor voice (§11.2) with VoiceDesign: prompt *"Australian woman in her 30s, warm, clear, friendly, natural conversational pace"*.

**Acceptance criteria:**
- [ ] The Qwen3 self-test produces a WAV that passes WER ≤ 0.2 (transcription check can be deferred to Phase 2; in this phase assert duration and non-silence).
- [ ] Design produces 3 distinct candidates. Cloning from the fixture anchor produces speech.
- [ ] Measured VRAM, RTF and load time are recorded in `PROGRESS.md`.
- [ ] Killing the backend mid-job and restarting resumes the job.
- [ ] The worker contract suite passes for mock and qwen3.

**Verify:**
```powershell
cd engines/qwen3; uv run pytest -q -m "not gpu"; uv run pytest -q -m gpu
cd ../../backend; uv run pytest -q
uv run python ../scripts/listening-pack.py --phase 01
```
**Notes / pitfalls:**
- Qwen3 needs `transformers==4.57.3`; 5.x breaks loading (R6).
- Reviewers report Qwen3 output varies, so pin seeds and keep references at 3–10 s (R5, R13).
- `sox` binary warnings from qwen-tts can be ignored if synthesis works; record them if seen.

### Phase 2 — Tools worker: transcription, cleanup, QA
**Goal:** the audio cleanup pipeline (§8.5 A) and take QA (§8.5 C) work end to end.
**Depends on:** Phase 1.
**Tasks:**
1. `engines/tools/` uv project: faster-whisper 1.2.1 (`large-v3-turbo`, `compute_type="float16"`), audio-separator 0.48.0 (choose a Mel-Band RoFormer vocals model; record its name), deepfilternet-rs 0.1.1, silero-vad 6.2.3.
2. Windows CUDA DLLs for CTranslate2: install `nvidia-cublas-cu12` and `nvidia-cudnn-cu12` (versions matching CTranslate2's requirement, verify), then call `os.add_dll_directory()` for their `bin` folders before importing faster-whisper.
3. Endpoints `/transcribe`, `/separate`, `/denoise`, `/vad`, `/qa`, plus the contract tests.
4. Backend `jobs/handlers/clean.py` implementing §8.5 A with stored intermediate files and step toggles; best-segment selection.
5. Backend take QA + auto-retry logic (§8.5 C), wired into the Qwen3 synth path.
6. FFmpeg wrapper `audio/ffmpeg.py` (resample, convert, probe, loudnorm measure) with unit tests.

**Acceptance criteria:**
- [ ] A fixture made by mixing the anchor voice with pink noise at 10 dB SNR plus music cleans to an estimated SNR above 25 dB, and the transcript WER against the known text is ≤ 0.1.
- [ ] QA flags a deliberately truncated take (cps or duration check) and a take with the wrong text (WER).
- [ ] Auto-retry produces a passing take when the mock engine is configured to fail the first attempt.

**Verify:** `cd engines/tools; uv run pytest -q -m gpu` · `cd backend; uv run pytest -q -k "clean or qa"`
**Notes:** cuDNN/cuBLAS DLL loading is the most common faster-whisper failure on Windows (R15). Separation is slow on long files, so only run it when it's toggled on or suggested.

### Phase 3 — Voice Library (clone, record, design, manage)
**Goal:** Flows A and B complete in the UI.
**Depends on:** Phase 2.
**Tasks:**
1. Backend voices service and API (§8.1): clone (multipart), clean re-run, design/save, preview, CRUD, soft delete, `.podsmith-voice` export/import, anchor management (`voices/anchor.py`).
2. Recorder: `getUserMedia` (48 kHz, echoCancellation/noiseSuppression/autoGain **off**), MediaRecorder WebM/Opus → `POST /recordings` → FFmpeg to WAV. Guided prompts list (8 sentences incl. AU vocabulary: "arvo", "Melbourne", "barbecue", numbers and a question), live level meter, clip indicator, retake per prompt.
3. UI: Voice Library grid, filters, detail drawer; Clone Wizard (Dropzone, Recorder, Consent, Cleanup A/B with wavesurfer regions for manual segment selection, Transcript editor, Save); Design Studio (attribute chips that compose the description, candidate grid, regenerate one, save).
4. Preview job on save, using a standard audition paragraph (conversational, includes a question and an exclamation).
5. Tests: API integration (mock), Vitest component tests for wizard steps, e2e: design a voice (mock) → appears in library.

**Acceptance criteria:**
- [ ] A cloned voice from an uploaded file and one from an in-app recording both save with a consent record and play a preview.
- [ ] A designed voice is saved from candidate 2, and its anchor equals that candidate's audio (same sha).
- [ ] Export, delete and import of a voice round-trip with identical anchor sha and metadata.
- [ ] Listening pack: 2 cloned and 2 designed (Australian) voice previews in `qa/listening/phase-03/`.

**Verify:** `npm run check` · `cd backend; uv run pytest -q -k voice`

### Phase 4 — Script Studio, render queue, sequential mix, MP3 export (MVP)
**Goal:** create a multi-speaker project, write or import a script, render it, and export an MP3.
**Depends on:** Phase 3.
**Tasks:**
1. Projects, speakers and lines API with batch ops and fractional sort keys; stale marking on text, delivery or voice change.
2. `script/format.py` parser and serializer per §8.3, with property-based round-trip tests; TXT/MD/DOCX importers; import dialog with preview, warnings and cast mapping.
3. Script editor UI: virtualised list, LineRow, CastPanel, Inspector, delivery controls (emotion chips, intensity slider, speed slider 0.7–1.4, direction text), tag autocomplete, status dots, per-line play, keyboard shortcuts, undo/redo, autosave.
4. Render: `POST /render` (only stale), the synth handler with take hashing and reuse, QA, WS status updates; Jobs drawer with ETA (rolling average RTF per engine).
5. `audio/timeline.py` gap model (§8.5 D) and a first-pass `mixer.py` (speaker tracks, simple loudnorm to −16 LUFS) → `POST /mix`; MP3 export (192 kbps) with ID3 title.
6. Playback: Web Audio scheduler plays from the computed layout without a full mixdown (load clips around the playhead, ±60 s window).
7. e2e: new project → 2 speakers → 5 lines → render (mock) → export MP3 exists, and its duration matches the layout ± 50 ms.

**Acceptance criteria:**
- [ ] A 20-line, 2-speaker Australian dialogue renders on Qwen3 and exports an MP3 at −16 ± 1 LUFS.
- [ ] Editing one line re-renders only that line (verified by take count and job log).
- [ ] Importing a 200-line `NAME: text` script takes under 2 s, and exporting it back produces identical text.
- [ ] **MVP milestone recorded in `PROGRESS.md`.**

**Verify:** `npm run check` · `cd backend; uv run pytest -q` · listening pack `phase-04` (full dialogue MP3)

### Phase 5 — More engines: VoxCPM2 and Chatterbox; delivery mapping; Audition
**Goal:** three production engines with unified delivery and tags, plus engine comparison.
**Depends on:** Phase 4.
**Tasks:**
1. `engines/voxcpm2/` (voxcpm 2.0.3; note its `torchcodec` dependency needs FFmpeg shared DLLs on PATH; verify), adapter: design, clone, emotion and pace tags; record its output sample rate.
2. `engines/chatterbox/` (chatterbox-tts 0.1.7, `torch==2.6.0+cu126`, `transformers==5.2.0`, `numpy<2`), two models: `chatterbox-turbo` (tags) and `chatterbox` (exaggeration/cfg). Collect the full supported tag list from the source and put it in the manifest. Show the watermark badge.
3. `engines/delivery.py` and `tags.py` implementing §8.7, with unit tests per engine mapping; UI badges for dropped tags or unsupported emotion.
4. Per-speaker engine selection and per-line override (with warning icon); opt-in Smart routing project setting.
5. Audition panel (`POST /audition`): one take per available engine for a line, with QA numbers, "Use this" (sets the line's engine override and selects the take).
6. GPU manager tuning with 3 engines: verify grouping minimises swaps on a mixed project, and record swap counts.

**Acceptance criteria:**
- [ ] Each engine passes the contract suite and GPU tests, or is marked `unavailable` with the error recorded.
- [ ] A 10-line test script with emotions and `[laugh]`/`[sigh]` renders on each engine. Dropped tags are reported correctly.
- [ ] The same voice anchor renders on all 3 engines (listening pack `phase-05/compare/`).

**Verify:** each `engines/*: uv run pytest -q -m gpu` · `cd backend; uv run pytest -q -k "delivery or tags or routing"`

### Phase 6 — Dialogue realism: overlaps, backchannels, pace, room tone
**Goal:** conversations sound like real people talking, not reading in turn.
**Depends on:** Phase 5.
**Tasks:**
1. Complete gap model features: jitter, pace slider, per-type presets, question and ellipsis rules, explicit gaps, overlaps (negative gaps with clamping), pinned starts.
2. Backchannel lines: UI ("Add backchannel" on a line opens speaker + text + position slider), parser support `(bc)` / `(bc @0.3)`, mixing at −4 dB on their own track, with a library of quick backchannels per voice (pre-rendered "yeah", "mm-hm", "right", "totally", "oh wow" on demand and cached).
3. Overlap UI: drag the gap handle between lines in the script view (a small gap pill showing ms) and in the timeline.
4. Room tone option; per-line leveling (−20 LUFS short-term) to keep voices balanced.
5. Tests: layout snapshot tests for a fixture conversation (overlaps, backchannels, pins).

**Acceptance criteria:**
- [ ] The fixture conversation layout matches the snapshot. No two same-track clips overlap unless explicitly allowed.
- [ ] The listening pack `phase-06` contains the same 2-minute dialogue rendered "flat" (fixed 300 ms gaps) and "natural", for the user to compare.

### Phase 7 — Timeline editor
**Goal:** a visual multi-track editor for review and fine-tuning.
**Depends on:** Phase 6.
**Tasks:**
1. Timeline canvas: tracks per speaker, plus scene, music and SFX tracks; zoom 5 s – 2 h; virtualised clip rendering; peaks precomputed by the backend (`/takes/{id}/peaks?px=`, cached JSON) so wavesurfer doesn't decode 2 h of audio in the renderer.
2. Interactions: select, multi-select, drag (sets `pinned_start_ms` or `gap_ms` depending on the "Ripple" toggle), trim handles (take trim), nudge with arrow keys (10 ms / Shift 100 ms), context menu (regenerate, takes, unpin, open in script), chapter ruler, playhead with follow mode, loop region.
3. Take picker popover: list takes with QA scores, play each, select.
4. Sync between script and timeline selection.

**Acceptance criteria:**
- [ ] On a 300-line project, zoom and scroll stay at 60 fps or close (check with the Performance panel; record numbers), and dragging a clip updates the layout under 50 ms.
- [ ] Regenerating from the timeline replaces the clip in place when the take arrives.

### Phase 8 — Music, SFX, mastering, full exports
**Goal:** finished, publishable output.
**Depends on:** Phase 7.
**Tasks:**
1. Assets library (global and per project): import, loudness analysis, previews; drag onto the music/SFX tracks; cue lines `{music:…}`/`{sfx:…}` create timeline items.
2. Ducking envelope (§8.5 E3), fades, loops, intro/outro helpers ("Add intro: music 8 s → fade under first line").
3. Speaker bus chain, mastering presets, two-pass loudnorm + limiter, loudness report UI.
4. Export dialog and presets: MP3/WAV/FLAC/M4A, tags + cover art, chapters (ffmetadata + `chapters.json`), stems, SRT/VTT (word timings), transcript TXT/MD/DOCX.
5. Tests: ffprobe-based assertions for chapters, tags, stems lengths, LUFS ± 1, SRT validity.

**Acceptance criteria:**
- [ ] The podcast preset export of the phase-04 project with an intro, a music bed and 2 SFX measures −16 ± 1 LUFS and ≤ −1.0 dBTP.
- [ ] ffprobe shows the chapters, and the music bed is at least 10 dB quieter during speech than in gaps (measured from the stems).

### Phase 9 — AI script writer
**Goal:** Flow D works with both Claude and Ollama.
**Depends on:** Phase 8 (needs the full editor). The backend part can start after Phase 4 if convenient.
**Tasks:**
1. `ai/ingest.py`: URL (httpx + trafilatura), PDF (pypdf), DOCX, TXT/MD; source cards UI with edit and remove.
2. `ai/schemas.py`, presets, Australian mode, length budgeting, prompt templates (system prompt stable and cacheable).
3. Claude provider per §8.6 (parse + stream, caching, effort, refusal and max_tokens handling, fallbacks, typed error chain), with recorded-fixture tests and live tests when a key is present.
4. Ollama provider per §8.6 (schema-constrained JSON, validation retry, GPU unload before, keep_alive=0).
5. Outline editor UI, segment generation streaming into the script (WS progress), "Regenerate segment with instruction".
6. Settings → LLM: key entry (safeStorage), model select, effort select, Ollama host and model list.

**Acceptance criteria:**
- [ ] From a topic plus one URL plus one PDF, a 10-minute 2-host Co-host chat generates. The word count is within ±20 % of 1,500, every speaker is a valid cast key, and only supported tags appear.
- [ ] With Claude, the second and later segment calls show `cache_read_input_tokens > 0` (logged).
- [ ] With Ollama (any installed instruct model), the same flow completes, or fails with a clear UI message when Ollama isn't running.

**Verify:** `cd backend; uv run pytest -q -k ai` (live tests auto-skip without key or Ollama)

### Phase 10 — Long-form hardening (2-hour episodes)
**Goal:** reliable 2-hour projects.
**Depends on:** Phase 9.
**Tasks:**
1. `scripts/stress-2h.py`: generates a 1,800-line, 4-speaker synthetic script with chapters, cues and backchannels, imports it, renders it (mock or real engine), mixes and exports. Reports timings, memory, swaps and failures.
2. Memmap mixing for long projects; chunked FFmpeg processing; peaks caching; DB query indices verified (`EXPLAIN QUERY PLAN`).
3. Crash-resume tests (force-kill the backend and Electron mid-render and mid-export).
4. Script tools: search, filters (speaker/status), bulk edit (speaker, engine, emotion), "Re-render failed QA", chapter navigator.
5. Project backup/restore `.podsmith`; soft-delete purge job.

**Acceptance criteria:**
- [ ] The mock-engine 2-hour stress test completes in under 10 minutes, with peak backend RAM under 6 GB and final LUFS within ±1.
- [ ] A real-engine sample (120 lines on Qwen3) completes. Record RTF and the projected 2-hour render time in `PROGRESS.md`.
- [ ] A force-kill during render and during export resumes correctly with no duplicate takes.

### Phase 11 — MOSS-TTSD experimental scene mode
**Goal:** native multi-speaker scene rendering where it fits in VRAM.
**Depends on:** Phase 10.
**Tasks:** `engines/moss_ttsd/` (pinned commit), int8/int4 loading, codec placement, `/dialogue` endpoint, scene render UI (§8.8), scene track, captions via segment timings or transcription.
**Acceptance criteria:**
- [ ] Either: a 4-turn, 2-speaker scene renders and passes WER ≤ 0.25 with measured VRAM ≤ 14.5 GB. Or: the engine is marked `unavailable` with measured numbers and the reason in `PROGRESS.md`. Both outcomes are acceptable; crashing the app is not.

### Phase 12 — Social exports, packaging, first-run wizard, docs
**Goal:** a shippable installer and complete documentation.
**Depends on:** Phase 11.
**Tasks:**
1. Audiogram MP4 export (§8.5 F), with range selection and aspect presets.
2. electron-builder NSIS config: bundle `uv.exe` (0.13.5), `backend/` and `engines/` sources and lockfiles as `extraResources`; at runtime set `UV_PROJECT_ENVIRONMENT=<data>/envs/<id>` and `UV_CACHE_DIR=<data>/cache/uv`.
3. First-run wizard (§9.2), including FFmpeg check and optional winget install, engine selection with download sizes, install progress, self-tests and optional starter voices.
4. `npm run licenses` third-party report; README (install, first run, troubleshooting: CUDA, FFmpeg DLLs, disk space, Ollama), a user guide (`docs/USER_GUIDE.md`) covering every flow, and a script-format reference.
5. Final full `npm run check`, all GPU tests, the 2-hour stress test, and the final listening pack.

**Acceptance criteria:**
- [ ] `npm run dist` produces `Podsmith-Setup-<version>.exe`. Installing it on this machine and running the first-run wizard to completion, with a data dir on D:, ends with every available engine passing its self-test.
- [ ] Every item in §2 is checked off in `PROGRESS.md` with evidence.

---

## 13. Conventions

- **TypeScript:** strict mode, no `any` (use `unknown` + zod), functional React components, hooks in `use*.ts`, one component per file, PascalCase components, camelCase functions, kebab-case filenames for non-components. Data fetching only through React Query hooks in `api/queries.ts`.
- **Python:** type hints everywhere, pydantic models for every boundary, small pure functions in `audio/`, `script/` and `engines/delivery.py` with no I/O, so they can be tested. Module names in snake_case. No torch imports in `backend/`.
- **Errors:** the backend raises `PodsmithError(code, message, details, http_status)`, mapped to the error envelope. Workers return `{error:{code,…}}` with codes like `OOM`, `MODEL_NOT_LOADED`, `BAD_REFERENCE` and `UNSUPPORTED`. A CUDA OOM triggers one automatic unload-others-and-retry, then fails the job with a readable message.
- **Logging:** structured JSON lines (`ts, level, component, job_id, msg, …`), with no user text or keys at INFO level. Each job logs start, end, duration, engine and RTF.
- **Files:** atomic writes; paths built with `pathlib` from the data dir; never hard-code drive letters.
- **Commits:** imperative subject under 50 characters, with a body explaining why; one per task.
- **Docs:** each module has a docstring stating its responsibility. Each engine folder has a `README.md` with licence, models, VRAM, RTF, quirks and the verified API calls used.

---

## 14. Environment, config and deployment

### 14.1 `.env.example` (dev only; prod gets these from Electron main)
```
PODSMITH_DATA_DIR=        # e.g. D:\Podsmith
PODSMITH_PORT=            # backend port (0 = auto)
PODSMITH_TOKEN=           # per-launch random token (auto in app)
PODSMITH_LOG_LEVEL=INFO
PODSMITH_VRAM_BUDGET_MB=14848
PODSMITH_FFMPEG=          # optional explicit path to ffmpeg.exe
ANTHROPIC_API_KEY=        # optional; dev only. App stores it via safeStorage
OLLAMA_HOST=http://127.0.0.1:11434
HF_HOME=                  # defaults to <data>/models/hf
```

### 14.2 Local setup (dev)
```powershell
cd C:\Users\Chris\TTS
powershell -ExecutionPolicy Bypass -File scripts/setup.ps1
#   - verifies: node 24, uv 0.13.x, nvidia-smi, ffmpeg (shared build) on PATH
#   - FFmpeg: if missing, offers: winget install --id Gyan.FFmpeg.Shared -e   (verify package id; shared DLLs
#     are needed by torchcodec used by VoxCPM2; check torchcodec's supported FFmpeg major versions)
#   - npm ci; uv sync in backend, engines/sdk, engines/mock
npm run dev
# Install real engines from Settings → Engines (or: uv run python scripts/download-models.py --engine qwen3)
```

### 14.3 Disk and model footprint (estimate; show real sizes in the wizard)
Each torch env is ~3–5 GB (the uv cache hard-links shared wheels). Qwen3 models ~4.5 GB each (×2–3), VoxCPM2 ~5 GB, Chatterbox ~2–3 GB, MOSS ~16 GB + 7 GB codec, Whisper turbo ~1.6 GB, separator ~0.3 GB. **Total ≈ 50–65 GB.** The default data dir is on D: (9 TB free).

### 14.4 Build and release
`npm run dist`: electron-vite build → electron-builder NSIS (x64), `appId: au.podsmith.app`, per-user install, desktop shortcut. Versioning is semver in root `package.json`, with a `CHANGELOG.md`. There is no auto-update in v1. Rolling back means reinstalling the previous installer; user data in the data dir is untouched, and DB backups exist from before migrations.

---

## 15. Risks, assumptions and open questions

| Item | Type | Impact | Default if unresolved |
|---|---|---|---|
| Australian accent fidelity of **designed** voices (no published evaluation found, R13) | Risk | Designed Aussie voices may drift American | Generate 3+ candidates and let the user pick. Anchoring locks the chosen accent. Cloned Australian voices inherit the accent from the reference. Put a design tip in the UI ("include 'Australian English accent', a city, age"). |
| Qwen3 **Base** (clone) may ignore `instruct` (sources conflict, R5) | Risk | No emotion control for Qwen-cloned speakers | Capability flag set from a real test; UI steers emotional lines to VoxCPM2/Chatterbox |
| Engine dependency or CUDA conflicts on Windows | Risk | An engine fails to install | Isolated venvs; three documented attempts; mark `unavailable` and continue (§0.5) |
| MOSS-TTSD 8B doesn't fit in 16 GB even quantised (R16) | Risk | No native-dialogue engine | Experimental only; overlaps and backchannels are handled by the mixer anyway |
| Timbre differs between engines for the same voice | Risk | Inconsistent speaker | One engine per speaker by default; override warning |
| faster-whisper cuDNN/cuBLAS DLLs on Windows (R15) | Risk | No transcription or QA | pip NVIDIA DLL packages + `os.add_dll_directory`; fallback `device="cpu", compute_type="int8"` (slower) |
| torchcodec needs FFmpeg shared DLLs of a supported major version | Risk | VoxCPM2 import fails | Install the shared FFmpeg build; if the major version is unsupported, add a second compatible FFmpeg shared build only to the voxcpm2 worker's PATH |
| 2-hour render time on real engines | Assumption | Long waits | Background queue, caching, ETA; measure RTF in Phase 10 and report |
| Chatterbox PerTh watermark is present in Chatterbox lines | Decision (user) | None audible | Keep; show badge |
| User has rights to every cloned voice | Assumption | Legal/ethical | Consent attestation is mandatory |
| Ollama models compete with TTS for VRAM | Risk | OOM | GPU manager unloads TTS before LLM calls; `keep_alive=0` |
| A model repo becomes gated or removed (VibeVoice precedent, R4) | Risk | Can't install | Stop and ask if gated; otherwise mark unavailable; never use unofficial re-uploads of withdrawn weights |
| TypeScript 7 tooling compatibility | Risk | Lint/build friction | Pin the newest compatible TS and record it |

**Open questions for the user (non-blocking; defaults apply):**
1. Default MP3 bitrate: 192 kbps stereo (default) or 128 kbps mono for speech-only shows?
2. Starter voices in the first-run wizard: generate four (default yes) or none?
3. Default project mastering preset: Podcast −16 LUFS (default) or Spotify/YouTube −14 LUFS?

---

## 16. Research appendix (checked 2026-11-21)

| # | Finding | Source |
|---|---|---|
| R1 | npm latest: electron 45.4.1, electron-vite 6.0.0, electron-builder 26.18.0, react 19.3.1, vite 8.3.8, typescript 7.0.2, tailwindcss 4.3.5, zustand 5.1.0, @tanstack/react-query 5.108.2, wavesurfer.js 8.1.0, @dnd-kit/core 6.3.1, vitest 5.1.1, @playwright/test 1.65.1, zod 4.6.7 | `npm view <pkg> version` |
| R2 | PyPI latest: fastapi 0.165.0, uvicorn 0.54.0, pydantic 2.14.4, sqlmodel 0.0.50, qwen-tts 0.1.1 (Apache-2.0), voxcpm 2.0.3, chatterbox-tts 0.1.7 (MIT), faster-whisper 1.2.1, audio-separator 0.48.0, pyloudnorm 0.2.0, anthropic 2.12.0, ollama 0.6.3, trafilatura 2.3.1, pypdf 7.1.1, python-docx 1.2.0, soundfile 0.14.0, httpx 0.28.1, pytest 9.2.0, ruff 0.17.6, deepfilternet-rs 0.1.1 (py <3.13), silero-vad 6.2.3. pedalboard is GPL-3 and PyMuPDF is AGPL (avoided) | https://pypi.org/pypi/{pkg}/json |
| R3 | Qwen3-TTS: released 2026-01-22; Apache-2.0 for models and tokenizers; 1.7B VoiceDesign/CustomVoice/Base and 0.6B variants; `generate_voice_design`, `generate_voice_clone`, `create_voice_clone_prompt`, `generate_custom_voice(instruct=…)`; 10 languages | https://github.com/QwenLM/Qwen3-TTS · https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-Base · https://arxiv.org/html/2601.15621 · https://www.alibabacloud.com/blog/qwen3-tts-family-is-now-open-sourced-voice-design-clone-and-generation_602826 |
| R4 | VibeVoice-TTS code removed and weights disabled by Microsoft (Sept 2025, misuse); only ASR/Realtime remain → excluded | https://github.com/microsoft/VibeVoice · https://raw.githubusercontent.com/microsoft/VibeVoice/HEAD/README.md |
| R5 | Qwen3 VRAM ~6–8 GB for 1.7B; 3–10 s reference; reuse the clone prompt; Base instruct support conflicting between sources | https://www.mintlify.com/QwenLM/Qwen3-TTS/resources/faq · https://docs.clore.ai/guides/audio-and-voice/qwen3-tts · https://dev.to/czmilo/qwen3-tts-the-complete-2026-guide-to-open-source-voice-cloning-and-ai-speech-generation-1in6 |
| R6 | qwen-tts pins `transformers==4.57.3`, `accelerate==1.12.0`; transformers ≥5 breaks it; Python 3.12 recommended | https://pypi.org/project/qwen-tts/ · https://mintlify.com/QwenLM/Qwen3-TTS/installation |
| R7 | chatterbox-tts 0.1.7 pins `torch==2.6.0`, `torchaudio==2.6.0`, `transformers==5.2.0`, `diffusers==0.29.0`, `numpy<2` (py<3.13), depends on `resemble-perth` (watermark); Turbo 350M with paralinguistic tags [laugh] [sigh] [gasp] [cough]; MIT; every output PerTh-watermarked | https://pypi.org/pypi/chatterbox-tts/0.1.7/json · https://huggingface.co/ResembleAI/chatterbox · https://www.resemble.ai/learn/models/chatterbox-turbo |
| R8 | FlashAttention 2 doesn't build on Windows → use SDPA | https://dev.to/genelab_999/run-qwen3-tts-on-windows-with-rtx-5090-voice-cloning-in-3-seconds-elc · https://www.mintlify.com/QwenLM/Qwen3-TTS/resources/faq |
| R9 | VoxCPM2: Apache-2.0, ~2B, voice design + cloning + emotion/pace/style via text tags, 30 languages; depends on torchcodec, transformers ≥4.36.2 | https://huggingface.co/openbmb/VoxCPM2 · https://voxcpm.readthedocs.io/en/latest/models/voxcpm2.html · https://pypi.org/pypi/voxcpm/json |
| R10 | Mel-RoFormer is state of the art for vocal separation; audio-separator wraps Roformer/MDX/Demucs | https://arxiv.org/pdf/2409.04702 · https://docsearch.algolia.com/mcp/docs/repo/nomadkaraoke/python-audio-separator |
| R11 | Launcher processes can orphan the real Python process; kill the process tree | https://timetobuildbob.github.io/blog/the-launcher-is-not-the-process/ · https://v2.tauri.app/develop/sidecar |
| R12 | DeepFilterNet supports Windows inference; `deepfilternet-rs` ships Windows wheels for CPython 3.11/3.12 | https://github.com/rikorose/deepfilternet · https://pypi.org/project/deepfilternet-rs/ |
| R13 | No published Australian-accent evaluation for open TTS; Qwen3 accent controllable via description; Qwen3 needs seed pinning and careful references | https://medium.com/@zh.milo/qwen3-tts-the-complete-2026-guide-to-open-source-voice-cloning-and-ai-speech-generation-1a2efca05cd6 · https://archy.net/from-qwen3-tts-to-chatterbox-finally-getting-voice-cloning-right/ |
| R14 | Claude API: default `claude-opus-5-5` (also `claude-sonnet-5-5`, `claude-haiku-5-5`); structured outputs via `messages.parse(output_format=…)` or `output_config.format`; no prefill; effort in `output_config` (Opus 5.5 default medium); `temperature`/`budget_tokens`/disabled thinking return 400; prompt caching is a prefix match with `cache_control`; handle `refusal`; server-side fallbacks beta `server-side-fallback-2026-07-01` | Claude API skill reference (cached 2026-11-03) · https://platform.claude.com/docs |
| R15 | faster-whisper supports large-v3-turbo on CUDA fp16 and word timestamps; WhisperX adds wav2vec2 alignment; Windows needs cuBLAS/cuDNN for CTranslate2 | https://github.com/SYSTRAN/faster-whisper · https://github.com/m-bain/whisperx · https://modal.com/blog/choosing-whisper-variants |
| R16 | MOSS-TTSD v1.0: 8B, Apache-2.0, long-form multi-speaker dialogue, zero-shot cloning, 20 languages; FP16 ~19 GB, INT8 ~9.3 GB (third-party estimate); codec ~7 GB separate; MOSS-VoiceGenerator 1.7B for design | https://github.com/OpenMOSS/MOSS-TTSD · https://github.com/OpenMOSS/MOSS-TTS · https://recipes.vllm.ai/OpenMOSS-Team/MOSS-TTSD-v1.0 · https://www.spheron.network/tools/gpu-recommender/OpenMOSS-Team/MOSS-TTS/ · https://arxiv.org/pdf/2603.19739 |
| R17 | Licence exclusions: XTTS-v2 (CPML non-commercial), F5-TTS (CC-BY-NC weights), Fish Audio S2 (research), Higgs Audio (custom/non-commercial), IndexTTS2 (custom with limits) | https://www.cekura.ai/blogs/open-source-tts · https://www.promptquorum.com/power-local-llm/local-tts-voice-cloning-piper-coqui-xtts · https://www.bentoml.com/blog/exploring-the-world-of-open-source-text-to-speech-models |
| R18 | Podcast loudness: Apple −16 LUFS integrated (±1), −1 dBTP; Spotify −14 LUFS; mono −19 LUFS | https://podnews.net/article/lufs-lkfs-for-podcasters · https://www.descript.com/blog/article/podcast-loudness-standard-getting-the-right-volume · https://www.forasoft.com/learn/audio-for-video/articles-audio/lufs-targets-per-platform-2026 |
| R19 | Electron vs Tauri: Tauri 2.12 latest; Python sidecar pattern works but needs Rust (not installed) → Electron chosen | https://v2.tauri.app/es/blog/ · https://v2.tauri.app/develop/sidecar |
| R20 | Machine check: RTX 4080 SUPER 16 GB, 63 GB RAM, Node 24.11.1, uv 0.13.5, no Rust, no FFmpeg, system Python 3.10.6; D: has 9 TB free | local `nvidia-smi`, `Get-PSDrive`, `node --version`, `uv --version` (2026-11-21) |
