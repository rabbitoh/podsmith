# Podsmith progress

## Current phase: release 1 complete (all 12 phases), plus user-requested additions: prompt-first voice design, Maya1 character design engine, per-voice character effects, LM Studio and Unsloth Studio AI writers, ComfyUI talking-head video, GPU eject, videos from an image (segment chains, new shots with transitions, LTX sound)

## Completed phases
- Phase 0 — Scaffold, toolchain, app shell (2026-11-21)
- Phases 1–9 — implemented 2026-11-21 (`159812e`, `3f23a5e`). Per-phase evidence wasn't recorded at the time; the release checklist below re-verifies what they deliver.
- Phase 10 — Long-form hardening (2026-11-21)
- Phase 11 — MOSS-TTSD experimental scene mode (2026-11-21; engine **available**)
- Phase 12 — Social exports, packaging, first-run wizard, docs (2026-11-21)

## Release checklist (MASTER_PROMPT §2) with evidence
Legend: ✔ verified (automated test or measured run) · ◐ implemented, partly verified (what's missing is stated) · tests named are in `backend/tests/`, `apps/desktop/e2e/` or `engines/*/tests/`.

**Voices**
- ◐ Clone from WAV/MP3/M4A/FLAC (3 s – 10 min) or the mic, with auto-clean, A/B preview and an editable transcript — ✔ flow, consent and length limits (`test_clone_flow_requires_consent_and_saves`, `test_clone_rejects_short_audio`); ✔ cleanup engines on real models (tools GPU tests: Whisper word timings, RoFormer vocal isolation, VAD). Not automated: mic recording and the A/B preview UI (needs a manual check).
- ✔ Describe a voice → 3 candidates → audition, regenerate, save (`test_design_voice_anchor_is_candidate`, `test_design_uses_sample_line_and_variation`, e2e `mvp.spec`); real engines: example prompts on Qwen3 and VoxCPM2 give voices 100+ Hz apart (see Verification log).
- ✔ Voice records (type, source, consent, engine, tags, preview), rename/edit/duplicate/delete, `.podsmith-voice` export/import (`test_voice_export_import_roundtrip`).
- ✔ Each voice works on every clone engine: the fixture voice renders on Qwen3, VoxCPM2 and Chatterbox with WER 0.0 (`scripts/engine-gpu-check.py`, [qa/engine-gpu.json](qa/engine-gpu.json)).

**Scripts and rendering**
- ✔ Line editor: speaker, text, emotion, intensity, speed, direction, gap/overlap, tags, undo/redo, autosave, shortcuts (all §9.3 shortcuts present; Ctrl+E added this phase) — e2e `mvp.spec`, vitest `bulk.test`.
- ✔ Import `NAME: text`, `.md`, `.txt`, `.docx` with speaker detection and the cast-mapping dialog; lossless round-trip (`test_roundtrip` property test, `test_script_export_roundtrip`, e2e `import.spec`).
- ◐ AI script generation (topic, URLs, files, presets, 30 s – 120 min; Claude or Ollama; outline → edit → segments) — ✔ against recorded fixtures (`test_outline_and_script_insertion`, `test_ingest_text_and_docx`). Not run against a live provider: no Anthropic key in this environment (`test_claude_live_outline` skipped), Ollama not installed.
- ✔ Persistent queue, per-line cache, changed-lines-only re-render, survives restart, progress/ETA, auto-QA, auto-retry (`test_mvp_flow_import_render_export`, `test_qa_retry_selects_passing_take`, `test_force_kill_mid_render_and_mid_export_resumes`).
- ✔ Up to 8 speakers with gaps, overlaps, interjections, backchannels (`test_eight_speakers_render_and_export_flac_m4a`, timeline gap-model tests).

**Production**
- ◐ Timeline with waveforms, scrub, playback, drag, trim, nudge, regenerate, take picker — ✔ layout and playback data (`test_timeline.py`, scene tests); drag/trim interaction is not e2e-tested.
- ✔ Music/SFX, intro/outro, ducking, fades (`test_music_bed_ducks_under_speech`: ≥10 dB duck).
- ✔ Mastering presets Podcast −16/−19 mono, Spotify −14, Broadcast −23, custom (`test_master_hits_target_and_ceiling`, `test_master_mono_downmix_still_on_target`).
- ✔ Exports MP3, WAV 24-bit, FLAC, M4A, stems, chapters (embedded + JSON), SRT/VTT, transcript TXT/MD/DOCX, 9:16/1:1/16:9 audiogram with burned-in captions (`test_mvp_flow_import_render_export`, `test_eight_speakers…` for FLAC/AAC, `test_social_clip_preset_exports_a_ranged_vertical_audiogram`, `test_audiogram_renders`).

**Performance and robustness**
- ✔ 2-hour, 4-speaker, ~1,800-line project renders end to end, resumes after a force-kill, final mix within ±1 LU (stress test below; `test_force_kill…`).
- ✔ UI responsive while rendering (e2e `perf.spec`: keystroke→paint p95 33 ms, < 100 ms target) and a smooth virtualised 1,800-line script (scroll p95 frame 19.8 ms, ~30 rows in the DOM).
- ✔ All automated tests pass: `npm test`, `npm run e2e`, backend `pytest`, each engine's tests; GPU tests pass for every available engine (Qwen3, VoxCPM2, Chatterbox, Tools, MOSS-TTSD).
- ✔ `npm run dist` builds `Podsmith-Setup-0.1.0.exe`; installed on this machine, the first-run wizard (data dir `D:\Podsmith`) creates the environments, downloads models and ends with every engine passing its self-test (`apps/desktop/scripts/qa-installed-wizard.mjs`, two runs below).

## Task log (post-release additions, 2026-11-22, user requests)
- [x] Voice design prompt-first: free-text description, quick-add phrases, sample line, Variation; name hint (see Decisions)
- [x] Maya1 design engine (`engines/maya1`, Apache-2.0, rev `b1b9b38c`; SNAC codec MIT): unit tests 6/6, GPU test 1/1; installed in the user's app (self-test: 7.1 s design in 25 s, 6,380 MB, load 6.4 s)
- [x] Maya1 comparison ([qa/maya1-compare.json](qa/maya1-compare.json), listening files in `qa/listening/maya1/`)
- [x] Per-voice character effects (presets, pitch, body size, reverb) on derived takes; preview in the voice drawer; kept through voice export/import and project restore (`test_effects.py` 4/4, e2e `effects.spec`)
- [x] Self-test fix: design-only engines pass by designing a usable voice
- [x] AI writer: LM Studio and Unsloth Studio via one OpenAI-compatible provider (`ai/providers/openai_compat.py`); Unsloth key stored with DPAPI like the Anthropic key; GPU guard covers all local writers (`test_ai_openai_compat.py` 10/10, fake server). Not yet tried against a live server.
- [x] AI writer cast is editable in place (add, rename, voice, persona, remove) instead of a read-only list that pointed to the Script tab; warns when the format wants more speakers (e2e `ai-cast.spec`)
- [x] Video tab: talking-head episode video through the user's ComfyUI (LTX-2.3 image+audio→video, graph rebuilt from the official `video_ltx2_3_ia2v` template in `video/ltx.py`); shots cut to the active speaker, 8k+1-frame chunks hand off their next frame, resumable chunk cache, stream-copy concat with the mix (`test_video.py` 8/8 with a fake ComfyUI; e2e `video.spec`). Real GPU runs on ComfyUI 0.44.1 / RTX 4080 SUPER: 1280×704 at ~11 s compute per video second warm; a 2-chunk chained 12 s render joined seamlessly (frames 142–145 continuous, 288 frames, A/V both 12.000 s)
- [x] Video tab, Background video mode: LTX text-to-video (first chunk; later chunks continue from the hand-off frame; optional start image) with silent audio conditioning, looped with a 1 s tail-to-head crossfade or generated for the whole episode; audiogram over it with independent subtitle / speaker-name / waveform / title toggles; the episode mix is the soundtrack (`test_video.py` 10/10; e2e `video.spec`). Real runs: silent conditioning still gives camera motion (forest drone shot, 5 s); vertical 1080×1920 with a 5 s looped café clip under 12 s of audio, captions + names + waveform + title, A/V both 12.000 s. Also fixed: speaker name overlapped multi-line captions (now top-anchored captions with the name above), and whole-episode footage half a frame short was treated as a loop
- [x] Delivery cues: any bracket that isn't a non-verbal tag (`[slower, deliberate]`, `[very excited]`, `[pause]`) sets pace / emotion+intensity / free-text direction / silence for the rest of the line (`script/cues.py`); lines render per segment with silence for pauses; cues are stripped from engine text, QA, captions and estimates; cue lines skip batching; editor `[` menu offers cues (`test_cues.py` 7/7)
- [x] Render menu: project setting `render_engine` (line override > project engine > speaker > voice default; beats smart routing); choosing one marks lines whose take came from another engine stale and renders them. Qwen3's duplicate "rendered neutral" warnings (Podsmith + worker) merged into one that points at the menu (`test_render_engine.py` 3/3, e2e `render-engine.spec`). Found in the user's data: 7 of 22 Qwen3 lines had emotions set
- [x] GPU eject: `GpuManager.eject()` stops all engine workers (models and CUDA contexts), refuses while a job holds the GPU; status-bar Eject, Settings → Engines → GPU memory, auto-eject after N idle minutes (default 10); video renders and local AI writers eject first
- [x] Videos from an image (new **Videos** page, `video/sequence.py`, `api/sequences.py`, migration `004_sequences`): a start image (optional) and a chain of prompted segments; each generates keep+1 frames (8k+1) and hands its last frame to the next, so joins neither repeat nor skip a frame; per-segment input hash (prompt + style, length, seed, size, start-frame hash) marks later segments out of date when an earlier one changes; every take kept and selectable, a matching take is reused instead of regenerated; requesting segment N also generates earlier segments without a clip; stream-copy stitch with an optional soundtrack padded/trimmed to the picture; `sequence_render` job (io lane, holds the GPU, ejects speech engines). Refactor: `render.run_one` is now the single ComfyUI chunk runner for talking heads, background and sequences; `concat` takes clips from any folder. ComfyUI panel shared with the Video tab (`ComfyPanel.tsx`, new `PUT /video/comfy-url`). `test_sequences.py` 5/5 with the fake ComfyUI; e2e `sequence.spec`. Real-GPU run 2026-11-22 (see Verification log): joins seamless, take/out-of-date flow works on real output. Speed estimates now leave out ComfyUI's model load (first item of a job dropped when there are others; stored value averaged and a job counts as at most 2× slower), for the Video tab too
- [x] Videos from an image, round 2 (2026-11-23, user request; migration `005_sequence_shots`, new `video/joins.py`):
  - **Join pause fixed (verified on real LTX-2.3, see Verification log):** a continuing segment starts from the previous take's last 8 clip frames + its hand-off frame (9 = 1 + 8, one LTX latent frame) batched into `LTXVImgToVideoInplace` (`ImageBatch` chain; the VAE reads a batch as frames), generates 8 + keep + 1 frames and drops the first 8, so the clip still starts on the hand-off frame. Input hash gains `context: 9` only for continuing segments, so their old one-frame takes show **Out of date**; first segments and new shots keep their hash
  - **LTX sound:** sequence setting `sound` = silent | generate. Generate uses `LTXVEmptyLatentAudio` (as the official `video_ltx2_3_i2v` template; both stages sample it), `LTXVAudioVAEDecode` → `PreviewAudio` FLAC for every generated frame; the take keeps the FLAC and its clip gets the kept window muxed in (AAC) for the card player. At stitch, a continuing segment's 8 lead-in frames of sound are crossfaded (`acrossfade`, tri) under the end of the one before; cuts get 10 ms edge fades. A soundtrack mixes under it at 30/50/100 % or replaces it
  - **Seed lock:** `seed_lock` + `seed` on the sequence; every segment generates with it (locking starts from segment 1's seed so its take stays current; selecting a take writes its seed into the segment, so unlocking doesn't invalidate anything); New take refused while locked (`SEED_LOCKED`)
  - **New shots + transitions:** segment `start_mode` continue | new, own `image_path`/`image_hash` (upload route `POST/DELETE /sequences/{sid}/segments/{seg}/image`), `transition` (cut, fade, fadeblack, fadewhite, wipeleft, slideleft, circleopen) and `transition_s` (0.25–3 s). A new shot never waits for the segment before; requesting a segment only pulls in earlier clip-less segments of its own shot. Transitions overlap the clips (`xfade`, clamped to half of either clip) and shorten the video; **fade in / fade out** for the whole video (picture and sound)
  - Stitch: picture stream-copied when there are only continues/cuts and no fades, else one libx264 crf 16 encode (filter graph from a file via `-/filter_complex`: FFmpeg 9.1 removed `-filter_complex_script`); sound built as one WAV, then muxed with the soundtrack, padded/trimmed to the picture
  - UI: **Look & sound** panel (style, sound, seed lock), per-card start/transition menus and image drop zone, **Continue the shot** / **Add a new shot**, fades under Stitch, mix menu under Soundtrack
  - Tests: `test_sequences.py` 7/7 (9-frame context graph and uploads; generated sound per clip and crossfaded at the join, by tone; seed lock; mix/replace; new shot independence, fade-through-black and fades by pixel; text-only new shot; validation), `test_video.py` 11/11 (new graph test); backend 135 passed; e2e `sequence.spec` (new shot, transition, sound, seed lock, fade); full e2e 10/11 (perf fails while ComfyUI holds ~14 GB, as before)
- [x] e2e windows open off-screen, unfocused and off the taskbar (`PODSMITH_E2E_BACKGROUND`, set by `e2e/helpers.ts` unless `PODSMITH_E2E_SHOW=1`), so runs don't take over the desktop. The window stays shown (not minimized) so rendering and Playwright's actionability checks are unchanged. A full run with the user working at the PC and focus-stealing windows failed 6/11; off-screen it passed 10/11

## Task log (Phase 12, complete)
- [x] Audiogram MP4 export with aspect presets and a time range; Social clip preset
- [x] electron-builder NSIS installer (per-user, bundles uv 0.13.5, backend and engine sources and lockfiles); first launch builds the backend env asynchronously
- [x] First-run wizard: data dir, GPU/FFmpeg check with winget install, engine selection with sizes, install progress, self-test of every engine, starter voices
- [x] `npm run licenses`, README (install, first run, troubleshooting), `docs/USER_GUIDE.md`, `docs/SCRIPT_FORMAT.md`, `CHANGELOG.md`, CI workflow
- [x] Final checks: lint, unit, backend, e2e, engine and GPU tests, 2-hour stress test, listening pack, installed-app wizard
- [x] Also fixed this phase: licence violations in two engine envs, fake-passing self-tests, Chatterbox Turbo short references, MOSS GPU accounting, voice design steering, missing debug bundle / backup UI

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
- 2026-11-21 — **Non-commercial packages removed from engine envs** (found by `npm run licenses`): `diffq-fixed` (CC BY-NC 4.0, via audio-separator, imported only by its lazily-loaded Demucs architecture) and `kaldiio` 2.18.1 (wheel ships an NTT evaluation-only licence, via funasr, which voxcpm declares but never imports). Removed with uv `override-dependencies` using a never-true marker; separation and VoxCPM2 synthesis re-verified on the GPU. Noted, allowed: `pykakasi` (GPL-3.0, Chatterbox dependency; fetched from PyPI at first run, not redistributed by the installer), `soxr` (LGPL). Rejected: dropping audio-separator or VoxCPM2 (both required by §5).
- 2026-11-21 — **Self-test fixture ships in the backend package** (`backend/src/podsmith/fixtures/anchor_en_au.*`, Qwen3 VoiceDesign, seed 1234, prompt in the JSON) instead of `backend/tests/fixtures` (§11.2), because packaged builds exclude `tests/` and self-tests then fell back to a sine tone.
- 2026-11-21 — **Self-tests must exercise the engine:** dialogue-only engines render a two-turn scene; the tools engine transcribes the fixture (WER ≤ 0.3); the wizard self-tests every engine, not only TTS ones. Previously MOSS and Tools "passed" without testing anything.
- 2026-11-21 — **Voice design is prompt-first** (user report: designed voices "all sound the same"). Causes found in the user's own design jobs: chips defaulted to an Australian accent and wrapped free text in a realistic template, chip clicks discarded hand edits, every candidate spoke the same audition line, and prompts named people/characters (models don't know names; Podsmith won't imitate real people). Now: free-text prompt with optional quick-add phrases, sample line, Variation (Qwen3 temperature 0.75/0.9/1.1; VoxCPM2 guidance 3.0/2.0/1.6; balanced = previous behaviour), name hint. Engines remain human-range; the user chose to add Maya1 and voice effects next.
- 2026-11-21 — **No engine removal in the UI** (not in the spec): README documents deleting `envs\<engine>` and its model folders while the app is closed. Rejected for now: a destructive in-app delete late in the release.
- 2026-11-21 — **CI workflow written, not run** (no remote). It installs FFmpeg with Chocolatey's `ffmpeg-shared` package, which is unverified.
- 2026-11-22 — **Maya1 added as a design engine, not a renderer.** It designs from a description but can't clone, so a saved candidate becomes the voice's reference and lines are rendered by a cloning engine. Measured: Maya1 voices survive cloning (pitch within ~5–10 % on Qwen3/VoxCPM2/Chatterbox, WER 0.0–0.06). Maya1 is not more extreme in pitch than Qwen3 (Qwen3 went lower for giant/villain) but gives the darkest, softest timbres and performs inline tags in character. Rejected: MOSS-VoiceGenerator (no character examples, only an unlabelled internal win-rate chart); Pocket TTS (requires accepting terms); Breeze TTS 2 (non-commercial).
- 2026-11-22 — **Character effects are applied to derived take copies, not baked in or mix-only.** Baking would re-render every line on each change; mix-only would leave script playback dry. Effected copies (keyed by settings hash, length-preserving) serve playback, mixdown and exports; changing effects only re-runs FFmpeg. Only presets contribute raw filter strings; user values are clamped numbers. Scenes (MOSS) hold several voices in one clip, so voice effects don't apply inside scenes.
- 2026-11-21 — **Out-of-order work:** parts of Phase 12 (audiogram export, electron-builder config, first-run wizard FFmpeg install and starter voices) were drafted before Phases 10–11 were complete. They are committed but unverified against Phase 12 acceptance.

- 2026-11-22 — **LM Studio / Unsloth Studio writer: httpx, not the openai SDK.** We use httpx against `/v1/chat/completions` instead of adding the `openai` SDK. Unsloth Studio doesn't document `response_format`, so the provider tries `json_schema`, then `json_object`, then plain prompting (with the schema in the prompt) when the server answers 400/422; output is always pydantic-validated with one retry. Neither app unloads its model after a call (unlike Ollama `keep_alive=0`), so the UI tells the user to eject it before rendering.

- 2026-11-22 — **Video renders drive ComfyUI over its HTTP API instead of a looping ComfyUI workflow.** Chunking, shot cuts, last-frame hand-off, resume and the final mux need state across hundreds of runs, which a single graph can't hold; Podsmith already knows who speaks when. The graph uses VHS Video Combine (not SaveVideo, whose dynamic-combo inputs are awkward in API format) and temp outputs. No Gemma prompt enhancer (it would rewrite the prompt per chunk).
- 2026-11-22 — **Final video audio is padded/trimmed to the picture length instead of `-shortest`.** `-shortest` cut whole frames when the mix was a fraction of a frame shorter (caught by `test_video`).
- 2026-11-23 — **Sequence joins: 9 context frames, dropped again, rather than LTXVAddGuide keyframes.** `LTXVImgToVideoInplace` already takes a batch (replacing the first latent frames), matches the template's start-image path, and keeps the output's frame indexing simple (`skip` = 8). 9 frames = one image latent + one 8-frame latent: the smallest context that carries motion; costs 8 extra frames per segment (~7 % at 5 s). Context frames come from the previous take's MP4 (crf 16; LTXVPreprocess compresses them anyway) plus its lossless hand-off PNG, so takes made before this work as context too. Stage-1 strength stays 0.7 as in the template (stage 2 pins them at 1.0). Generated sound crossfades over the same 8 frames instead of conditioning the next segment's audio latent on the previous sound (would need a time-varying audio noise mask, untested).
- 2026-11-22 — **Video sequences are separate from podcast projects** (own tables, `<data>/sequences/<id>/`, top-level **Videos** page) because the user wants image-led videos with no episode. Segments are rows (not one JSON blob) so a running render updating a take can't overwrite prompt edits made meanwhile. Takes stay on disk until their segment or sequence is deleted; deleting a sequence is a hard delete (confirm dialog), unlike projects' soft delete. The picture is generated with silent audio conditioning (as Background video); a soundtrack is laid on at stitch time instead of per segment, so changing it never regenerates anything.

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
| moss_ttsd (experimental) | yes (D:/Podsmith/models: 16 GB HF + 6.7 GB codec + 9.2 GB int8) | model 9,320 MiB (+3.6 GB codec while encoding/decoding, now reported); whole-card peak 13,872 MiB during a scene | 2.3–2.7 (17 s scene); short self-test scene 7.7 | dialogue only; Apache-2.0; [engines/moss_ttsd/README.md](engines/moss_ttsd/README.md) |
| voxcpm2 | yes | weights 5,124 MB | 1.62 (3 sentences, backend); self-test 2.08–2.24 | load 16–71 s; design guidance by Variation; funasr/kaldiio removed (licence) |
| chatterbox | yes | weights 3,088 MB | 2.57 (3 sentences); self-test 2.30–2.73 | load 12–82 s; PerTh watermark kept; Turbo now accepts < 5 s references |
| tools | yes | Whisper 2,500 MB | – | self-test transcribes the fixture: WER 0.0, 17 words, 2.8 s; diffq removed (licence) |

GPU test suites (`pytest -m gpu`): Qwen3 1/1, VoxCPM2 1/1, Chatterbox 1/1 (after fixing the Turbo reference length), Tools 3/3, MOSS-TTSD 1/1. Backend-level check of three sentences per clone engine ([qa/engine-gpu.json](qa/engine-gpu.json)): every line WER 0.0. Peak card VRAM in that run (12.7 / 15.2 / 15.9 GB) is inflated: earlier engines' worker processes stay alive after unloading and keep their CUDA contexts.

## Listening checklist for the user
- [qa/listening/phase-04/README.md](qa/listening/phase-04/README.md) — MVP render/mix/export pack.
- [qa/listening/phase-11/README.md](qa/listening/phase-11/README.md) — MOSS-TTSD scene (speaker identity, turn-taking, int8 artefacts).
- [qa/listening/phase-12/README.md](qa/listening/phase-12/README.md) — final pack on the release build: designed voices and a 20-line dialogue (Australian accents, consistency, turn-taking, artefacts).
- Voice design: open **Voices → Design a voice** in the reinstalled app and try the three example prompts on both engines and at each Variation. Do the candidates now differ the way you'd expect?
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

- Videos from an image (2026-11-22): backend pytest 131 passed, 1 deselected (live) incl. `test_sequences.py` 4/4 and `test_video.py` 10/10 after the `run_one` refactor · `npm run lint` clean · vitest 15/15 · e2e `sequence.spec` + `video.spec` pass; full e2e run twice: 10/11 and 9/11, a different unrelated spec failing each time (ai-cast, then import + mvp), each passing alone (ai-cast 2/2 with `--repeat-each=2`) — flaky under full-suite load, not caused by this change. No real-GPU run yet.
- Videos from an image, real GPU (2026-11-22, ComfyUI 0.44.1, RTX 4080 SUPER, 1280×704, scratch data dir, prompt-made sailboat scene; `scratchpad/seq_real.py`):
  - **Chain of 3 × 5 s from text:** 360/360 frames stitched. Frame-to-frame change (mean abs luma, 160×88) across the joins 4.59 and 3.27 vs 3.82 median / 6.79 p95 within segments (1.2× and 0.86× median): no jump; contact sheets show one continuous shot. Seen at 3 of 4 joins measured: the first two frames of the new segment are nearly identical (change ~0.3), a one-frame hold (42 ms) as motion restarts from a still image. Not visible at normal speed in the sheets; a multi-frame-conditioned extension would remove it (built and verified 2026-11-23, below).
  - **Round 2, 2026-11-23** (ComfyUI 0.44.1, RTX 4080 SUPER, 1280×704, LTX sound on; scratch data dir; ComfyUI closed gracefully afterwards and the run's 15 input/temp files removed): 5 s from text → 5 s continuing (9 context frames, skip 8) → 5 s new text-only shot with a 1 s fade through black; fade in 0.5 s / out 1 s. Generated in 351 s (2:13, 1:54, 1:42; ComfyUI's files were cached, so no cold load). **Hold gone:** at the continuing join, the change from the new segment's first to second frame is 1.71 against 1.58–1.77 for the frames either side (round 1: ~0.3 against 3.8); the join frame itself 2.86 (0.72× the 3.97 median); contact sheet shows the boat moving straight through. Stitched 336/336 frames (360 − 24 overlap), video and audio both 14.000 s; first frame luma 0, middle of the fade 3.0, last 0.3. **Sound:** every take has a 5.000 s track (segments −15.0 / −20.6 / −21.8 dB RMS); the continuing join crossfades from −15.8 to −20.8 dB over 1/3 s: no click, but a level step because segment 2's generated sound is quieter. ComfyUI writes the PreviewImage/PreviewAudio files to its temp root (not `temp/podsmith`); it clears them on restart.
  - **New take of segment 2:** states became ready/ready/stale; "generate the rest" updated only segment 3 (rendered 1); joins 1.23× and 2.03× median (the second inside fast motion: neighbours 6.3/6.6, join 7.6). Takes 1/2/2.
  - **From a start image** (a generated frame): first frame vs image 4.5 vs 3.9 typical frame change: it starts on the picture.
  - **Timing:** first segment after ComfyUI opened 641 s (≈9 min model load from disk), then 111 s and 80 s per 5 s segment warm; one-segment jobs after Podsmith's `/free` 107–122 s (reload ~30–40 s from the file cache), so generating one at a time costs ~2 min per 5 s segment and keeping `/free` after each job is fine. The old estimate averaged in the cold load (would have stored ~55 s/s; in-job ETA said "about 10 min" for a 2-min segment) — fixed.
  - ComfyUI's models freed after each job; ComfyUI closed afterwards (graceful, all processes exited, VRAM 274 MiB); `podsmith_video_*` uploads and `temp/podsmith` removed.
- Phase 12 (2026-11-21), release build:
  - **Installer:** `npm run dist` → `Podsmith-Setup-0.1.0.exe` (138 MB: sources, lockfiles, uv.exe, licence report; no environments or weights). Installed per-user with `/S`.
  - **First-run wizard, run 1** (old draft build; `D:\Podsmith`, models already present): backend env in 37 s, all 5 engines installed and Ready, 4 starter voices, 19.5 min. Found: the wizard skipped the Tools self-test, and MOSS "passed" without testing.
  - **First-run wizard, run 2** (final build installed over run 1; first-run reset; Tools and VoxCPM2 envs deleted so they rebuild from the licence-clean lockfiles): all 5 Ready in 9.2 min, every engine self-tested (Tools transcribed the fixture with WER 0.0; MOSS rendered a dialogue scene), `firstRunDone` true; the rebuilt envs contain no `diffq`, `kaldiio` or `funasr`.
  - **GPU tests:** every engine passes `pytest -m gpu`; `engine-gpu-check.py` three sentences × Qwen3/VoxCPM2/Chatterbox, all WER 0.0.
  - **Listening pack** ([qa/listening/phase-12/README.md](qa/listening/phase-12/README.md)): 20 lines on Qwen3, QA pass rate 100 %, master −16.0 LUFS, peak −1.3 dBFS, render RTF 2.65.
  - **Stress test** ([qa/stress-mock-1800.json](qa/stress-mock-1800.json)): 1,800/1,800 lines, 2 h 49 min episode, render 203 s, export 247 s, **total 452 s** (< 600 s), **peak RSS 675 MB** (< 6 GB), **−16.0 LUFS**, −1.81 dBTP.
  - **Responsiveness** (e2e `perf.spec`, 1,800 lines while 200 renders were pending): input p95 33 ms, scroll p95 frame 19.8 ms.
  - **Voice design** (real engines): the Ancient giant and Fae trickster example prompts give 77–161 Hz vs 236–300 Hz median pitch on both engines; Wild widens the spread (VoxCPM2 giant 77–149 Hz vs 134–141 Hz on Similar).
  - `npm run lint` clean · vitest 15/15 · backend pytest 93 passed, 1 deselected (live Claude, no key) · engine unit tests: mock 4, qwen3 2, voxcpm2 3, chatterbox 4, tools 1, moss_ttsd 7 · Playwright e2e 5/5 (app, import mapping, MVP, wizard, perf).

## Known issues / follow-ups
- Voice effects don't apply inside MOSS scenes (one clip holds several voices).
- Effected copies are built for each line's selected take; switching to an older take plays it dry until the next export or effect change (exports always render the copy).
- Maya1 examples and data are English and "India-first"; other accents are untested.
- Scenes are not included in `.podsmith` project backups; restored projects use per-line takes.
- MOSS has no tag vocabulary: non-verbal tags (`[laugh]`) are dropped and delivery/emotion settings are ignored inside a scene.
- Scene length is capped at ~10 minutes. Only a 17–18 s scene has been measured; KV-cache growth for long scenes is estimated (~1.1 GB at 10 min), not measured.
- Scene mode needs ~24 GB of downloads plus a one-time ~15 GB GPU load to quantize (~75 s).
- npm skipped Electron's postinstall on first install; `scripts/setup.ps1` runs `node node_modules/electron/install.js` if the binary is missing.
- When launched from VS Code's extension host, `ELECTRON_RUN_AS_NODE` may be set; e2e helpers and `scripts/dev.ps1` strip it.
- VRAM can still exceed the 14.5 GB budget for up to ~60 s after voice design finishes (design model resident while cloning batches run), until the idle guard lets it be evicted. Measured once at 15.6 GB of 16 GB. Possible follow-up: unload the design model when a design job completes.
- Real-engine renders run at ~1.2–1.3× real time, so a 2-hour episode takes ~2.3–2.6 h to render on Qwen3. That is acceptable for v1, but the per-line QA transcription and retries are the next target (wall-clock RTF 1.17–1.29 vs per-take generation RTF 0.70–0.76, so render takes ~1.4–1.7× the generation time alone).
- Before running GPU work, check `nvidia-smi`: other apps (ComfyUI) can hold most of the card.
- Per-phase listening packs for phases 5–9 were never made; the Phase 12 pack and the GPU checks cover the same engines on the release build. VRAM/RTF per engine are now in the Engine status table.
- Needs a manual check (not automated): microphone recording and the A/B cleanup preview in the clone wizard; timeline drag/trim by mouse; the AI writer against a live provider (no Anthropic key here; Ollama not installed; LM Studio and Unsloth Studio not running during the 2026-11-22 session).
- Idle engine workers keep their CUDA contexts (~0.5–1 GB each) after their models unload. Mitigated 2026-11-22: Eject and the idle auto-eject stop the workers; LRU eviction during a render still only unloads models.
- Video: long-episode drift from chaining last frames is untested beyond 2 chunks (the "Restart from the portrait" option exists for it); lip-sync quality with illustrated or non-frontal portraits is untested; ComfyUI's temp folder holds the chunk files until ComfyUI restarts; the start-image and audio uploads overwrite `podsmith_video_*.{png,wav}` in ComfyUI's input folder.
- The e2e perf test fails (scroll p95 ~84 ms) when ComfyUI is holding ~13 GB of VRAM; it passes (18.7 ms) once ComfyUI frees it. Run e2e with the GPU free.
- MOSS self-test on a 5.4 s scene ran at RTF 7.7 in the installed app: fixed overhead dominates short scenes, and the codec's GPU visit wasn't counted (fixed in `e9729bb`, not yet re-measured in an installed build).
- The installer isn't code-signed (SmartScreen warns); Windows 10 is untested; the CI workflow has never run.
- The user's installed copy (Podsmith 0.1.0, `D:\Podsmith`) has the release build except `e9729bb` (MOSS footprint), which ships in the next build.
- The stress script's cue asset `theme` is not in the asset library, so the music-cue path is exercised only up to the warning; the music bed path is covered by `tests/test_mix.py`.
- `qa/stress-mock-300.json` is from before the mixer rewrite (peak RSS reads 0 because of an older measuring bug); left untracked.
- Videos from an image: verified on real LTX-2.3 for a 3-segment chain only; drift over long chains (10+ segments) untested. The 9-frame context and LTX sound are verified on one real 3-segment run (2026-11-23); the graph uses `ImageBatch`, deprecated in ComfyUI 0.44.1 but working. Generated sound level can step at a continuing join (−5 dB seen), since each segment's sound is generated on its own. Continuing segments made before 2026-11-23 show Out of date. Generated sound is not conditioned across joins (each segment's sound is new, crossfaded over 8 frames); a sound that should carry on exactly (music, a voice mid-sentence) may change at a join. No per-step progress inside a segment (ComfyUI is polled for completion only); the first segment's estimate uses the stored `sec_per_s`. Ideas not built: continue from a frame other than the last, reordering segments, AI-written segment prompts, the 9-frame context for the Video tab's chained chunks.
- Full e2e runs are flaky under load (2026-11-22: ai-cast, import, mvp each failed once and passed alone).
