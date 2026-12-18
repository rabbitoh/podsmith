# Podsmith

A local voice studio for Windows. Clone voices from audio, design voices from a description, and produce
multi-speaker podcasts, dialogues, narration and social clips, all on your own NVIDIA GPU. Your voices, scripts and
recordings stay on your computer.

- **Voices:** clone from a 3 s – 10 min recording (with automatic cleanup and transcription), or design one from a
  description and pick from three candidates.
- **Scripts:** a line-by-line editor with emotion, pacing, overlaps, backchannels and non-verbal sounds; import from
  text, Markdown or Word; or let the AI writer draft one from your sources (Claude, or local LM Studio, Unsloth Studio
  or Ollama).
- **Production:** background rendering with automatic quality checks, a multi-track timeline, music and SFX with
  ducking, mastering to podcast loudness standards, and exports to MP3/WAV/FLAC/M4A, stems, chapters, subtitles,
  transcripts and social-media audiograms.
- **Video:** a talking-head video of the episode through your own ComfyUI and LTX-2.3: a portrait per speaker, the
  camera on whoever is talking, lip-synced in seamless chunks; or an audiogram over footage made from a prompt.
- **Videos from an image:** start from a picture, prompt the video a few seconds at a time (each segment continues
  from where the one before ended, or cuts or fades to a new shot from another picture), with LTX-generated sound if
  you like; keep the takes you like and stitch them into one video.
- **Characters:** one shared cast for videos and pictures: name them as `@Name` in any prompt; their description
  goes into video prompts and their picture keeps them looking the same.
- **Images:** make pictures with Qwen Image 2.1 or NoctQ V4 (a fine-tune of it) through your own ComfyUI, from a
  prompt and optional reference pictures; keep them in a library, save or copy them, or use one as a video's start
  image, a shot's picture or a character's picture.

**Guides:** [User guide](docs/USER_GUIDE.md) · [Script format](docs/SCRIPT_FORMAT.md) · [Changelog](CHANGELOG.md)

## Requirements

- Windows 11 (64-bit; Windows 10 is untested)
- An NVIDIA GPU with 12 GB or more of VRAM and a recent driver (developed on an RTX 4080 SUPER, 16 GB)
- 15–60 GB free disk space for AI models, depending on the engines you install (MOSS-TTSD alone is ~33 GB)
- FFmpeg (the setup wizard can install it for you)
- An internet connection during setup, to download Python packages and models

## Install

1. Run `Podsmith-Setup-<version>.exe`. It installs for your Windows user only and adds Start menu and desktop
   shortcuts. The installer isn't code-signed yet, so Windows SmartScreen may warn you: choose **More info → Run
   anyway**.
2. Start Podsmith. The first launch prepares its Python environment, which takes a minute or two.
3. The **setup wizard** then walks you through:
   - choosing a data folder (voices, projects, Python environments and models live here; pick a drive with space),
   - a GPU and FFmpeg check (with a one-click FFmpeg install via winget),
   - choosing speech engines, with their download sizes and licences,
   - installing them (each gets its own Python environment and runs a self-test you can listen to),
   - optionally creating four starter voices.

Uninstall from **Windows Settings → Apps**. Your data folder is left untouched, so reinstalling picks up where you
left off. To roll back to an earlier version, install its setup file over the current one.

## Engines

| Engine | Good for | Licence | Download |
|---|---|---|---|
| Qwen3-TTS (recommended) | voice design and cloning | Apache-2.0 | ~9 GB |
| Tools (recommended) | transcription, cleanup, vocal isolation, quality checks | MIT | ~3 GB |
| VoxCPM2 | expressive cloning with emotion control | Apache-2.0 | ~5 GB |
| Chatterbox / Turbo | cloning with laughs, sighs and other sounds; outputs carry Resemble AI's PerTh watermark | MIT | ~5 GB |
| MOSS-TTSD (experimental) | rendering whole multi-speaker scenes in one pass | Apache-2.0 | ~24 GB (+9 GB 8-bit copy) |

All engines and models are licensed for commercial use. Install more engines any time in **Settings → Engines**.
`npm run licenses` (or `resources/licenses/THIRD_PARTY.txt` in an install) lists every third-party package.

## Troubleshooting

**"No NVIDIA GPU detected" or an engine fails its self-test with a CUDA error**
- Update your NVIDIA driver (Studio or Game Ready, any recent version supporting CUDA 12.8).
- Check `nvidia-smi` in a terminal lists your GPU.
- Close other GPU-heavy apps (games, ComfyUI, other AI tools) before rendering. They can hold most of the GPU's
  memory, and Podsmith then has to swap models in and out or fails to load them.
- **Settings → Diagnostics** shows what Podsmith sees and the engine logs.

**FFmpeg not found, or errors mentioning missing DLLs (`avcodec`, `torchcodec`)**
- Podsmith needs the **shared** FFmpeg build (with DLLs), not the single-file "essentials" build. In the setup wizard
  press **Install FFmpeg (winget)**, or run `winget install --id Gyan.FFmpeg.Shared -e` and restart Podsmith.
- If you installed FFmpeg yourself, make sure its `bin` folder is on your `PATH`, or set `PODSMITH_FFMPEG` to the full
  path of `ffmpeg.exe`.

**Running out of disk space**
- Models and Python environments live in your data folder (`models`, `envs`, `cache`). To remove an engine you
  don't use, close Podsmith and delete its folder under `envs\` (3–5 GB each) and its model folders under
  `models\hf\hub\` (named after the model, e.g. `models--openbmb--VoxCPM2`); MOSS-TTSD also keeps an 8-bit copy in
  `models\moss_ttsd\`. The engine then shows as not installed and can be reinstalled later.
- The shared download cache (`cache\uv`) can be deleted safely while Podsmith is closed.
- Exports and rendered takes are kept per project under `projects/`.

**AI writer: local writer can't be reached**
- **LM Studio:** open the Developer tab and start the server; check the address in **Settings → AI script writer**
  (default `http://127.0.0.1:1234/v1`).
- **Unsloth Studio:** start Studio and load a model, then check the address it prints (usually port 8888). A 401 error
  means the API key is missing or wrong: create one in Studio's **Settings → API**.
- **Ollama:** install [Ollama](https://ollama.com), start it, and pull a model (for example `ollama pull qwen3:14b`);
  default host `http://127.0.0.1:11434`.
- Large local models compete with the speech engines for GPU memory; render audio and write scripts at different
  times, or use Claude.

**Video: ComfyUI not reachable, or models missing**
- Start ComfyUI and check the address in the **Video** tab (Comfy Desktop uses port 8000 or 8188).
- Missing models: open the **LTX-2.3: Image Audio to Video** template in ComfyUI once and let it download them.
- Out-of-memory errors: close other GPU apps, pick a smaller video size or a shorter chunk length.
- No custom nodes are needed: Podsmith uses only ComfyUI's built-in nodes. Each generated clip is briefly saved in
  ComfyUI's `output\podsmith` folder and deleted once Podsmith has it (when ComfyUI runs on the same PC).

**Freeing GPU memory for other apps**
- **Eject** in the status bar (or **Settings → Engines → GPU memory**) stops Podsmith's speech engines; they reload on
  the next render. Podsmith also ejects them by itself after 10 idle minutes (adjustable).

**AI writer: Claude errors**
- Add your Anthropic API key in **Settings → AI script writer**. It's stored encrypted with Windows' own data
  protection and only sent to the Claude API.

**A render or export was interrupted**
- Just reopen Podsmith: unfinished jobs resume automatically without duplicating finished lines.

**Reporting a problem**
- **Settings → Diagnostics → Export debug bundle** saves logs and system information (no audio, no API keys) to attach
  to a bug report.

## Development

```powershell
powershell -ExecutionPolicy Bypass -File scripts/setup.ps1   # checks Node 24, uv, nvidia-smi, FFmpeg; installs deps
npm run dev                                                  # run the app from source
npm run dist                                                 # build release/Podsmith-Setup-<version>.exe
```

Engines install from **Settings → Engines** in the dev app too. Checks:

```powershell
npm run check       # lint + unit + backend integration + e2e (mock engine, no GPU)
npm run lint        # eslint + tsc + ruff
npm test            # renderer unit tests (vitest)
npm run test:py     # backend tests (mock engine)
npm run e2e         # Electron end-to-end tests
cd engines/<name>; uv run pytest -q -m "not gpu"   # adapter tests;  -m gpu for real-model tests
uv run --project backend python scripts/stress-2h.py --engine mock   # 2-hour long-form test
```

Layout: `apps/desktop` (Electron + React UI) · `backend` (Python orchestrator: FastAPI, SQLite, job queue, audio
pipeline) · `engines/*` (one isolated uv project per speech engine, plus `sdk` and `mock`) · `MASTER_PROMPT.md` (build
specification) · `PROGRESS.md` (build log and measurements).
