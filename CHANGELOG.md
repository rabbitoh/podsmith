# Changelog

All notable changes to Podsmith. Versions follow [semantic versioning](https://semver.org); the version lives in the
root `package.json`.

## [0.1.0] — unreleased

First release.

### Voices
- Clone a voice from a WAV, MP3, M4A or FLAC file (3 s – 10 min) or an in-app recording, with automatic cleanup
  (denoise, optional vocal isolation, trim, loudness), an A/B preview, an editable automatic transcript and a consent
  record.
- Design a voice from a text description: three candidates to audition, regenerate and save.
- Voice library with rename, edit, duplicate, delete, and `.podsmith-voice` export/import.

### Scripts and rendering
- Line-based script editor: speaker, emotion, intensity, speed, direction, gaps, overlaps, backchannels and
  non-verbal tags, with undo/redo, autosave, search, filters, bulk edits and a chapter menu.
- Import and export of the Podsmith script format (`.txt`, `.md`, `.docx`) with a cast-mapping dialog.
- AI script writer (Claude, or local LM Studio, Unsloth Studio or Ollama) from topics, URLs and documents, via an
  editable outline.
- Background render queue that survives restarts, re-renders only changed lines, checks every take (transcription,
  pacing, silences, clipping) and retries bad ones. Lines render in batches on engines that support it.
- Up to 8 speakers per project with natural turn-taking gaps, overlaps and backchannels.

### Engines
- Qwen3-TTS (design and cloning), VoxCPM2 (expressive cloning), Chatterbox / Chatterbox Turbo (non-verbal tags,
  PerTh watermark kept), Tools (faster-whisper, vocal isolation, denoise, VAD).
- MOSS-TTSD (experimental): renders a block of lines as one multi-speaker scene. Runs 8-bit to fit 16 GB cards.
- GPU memory budgeting that checks the card's real usage and unloads idle models.

### Production
- Multi-track timeline with waveforms, playback, drag, trim, regenerate, a take picker and a scene track.
- Music and SFX with automatic ducking under speech, fades and loops.
- Mastering presets: Podcast (−16 LUFS stereo / −19 mono), Spotify/YouTube (−14), Broadcast (−23), custom.
- Exports: MP3, WAV (24-bit), FLAC, M4A, stems, chapters, SRT/VTT, transcripts (TXT/MD/DOCX) and 9:16 / 1:1 / 16:9
  audiogram videos with word-by-word captions, for the whole episode or a chosen range (Social clip preset).
- Project backup and restore (`.podsmith`); deleted items purged after 30 days.
- Talking-head episode video through ComfyUI and LTX-2.3: a portrait per speaker, cuts to whoever is talking,
  lip-synced chunks that continue from the previous chunk's last frame, resumable, with the episode mix underneath.
- Render menu: render every line with one engine (or each voice's own); lines from a different engine re-render.
  Emotion warnings on engines without emotion control are now a single message that points there.
- Delivery cues in square brackets (`[slower, deliberate]`, `[very excited]`, `[pause]`) that change pace, emotion and
  direction from that point in the line, offered in the editor's `[` menu.
- Background video: an audiogram over LTX-2.3 footage made from a prompt (optionally from a start image), looped with
  a crossfade or generated for the whole episode, with subtitles, speaker names, waveform and title each toggleable.
- Videos from an image (new **Videos** page): a start image and a chain of prompted LTX-2.3 segments, each
  starting from the previous segment's hand-off frame; generate one at a time or all at once, keep every take,
  out-of-date tracking when an earlier segment changes, and a stream-copy stitch with an optional soundtrack.
  Continuing segments start from the last 9 frames of the one before, so motion carries across the join without a
  pause. New shots start from their own image (or prompt alone) with a cut, crossfade, fade through black/white,
  wipe, slide or circle transition; fade in/out for the whole video. Optional LTX-generated sound (crossfaded across
  continuing joins, mixable with a soundtrack) and a seed locked for every segment. Segments up to 60 s: longer
  than the longest single generation (5–30 s, default 10 s) they're made in parts that carry on from each other and
  joined into one clip.
- Characters for videos, shared by every video: a name, a look description and a reference picture. `@Name` in a
  segment's prompt adds the description; a shot's starting picture can be made with Qwen Image 2.1 in ComfyUI from a
  description, with the named characters drawn from their pictures.
- Open a project's or a video's folder on disk, or the folder holding all of them, from their pages.
- Eject speech models from the status bar or Settings to free GPU memory, and automatically after an idle timeout.

### Performance and robustness
- Mixing streams in fixed windows: a 2 h 49 min, 1,800-line episode renders, mixes and exports in under 8 minutes on
  the mock engine with under 1 GB of RAM.
- Renders and exports resume after a crash with no duplicate takes.

### Installer
- Windows installer (per-user, NSIS) with a first-run wizard: data folder, GPU and FFmpeg checks (one-click FFmpeg
  install), engine selection with download sizes, install with progress, self-tests and optional starter voices.
- Settings → Diagnostics exports a debug bundle (logs and system info, no audio or keys).
