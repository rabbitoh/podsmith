# Podsmith user guide

Podsmith clones and designs voices and turns scripts into finished podcasts, dialogues and social clips. Everything
runs on your own computer and GPU: nothing you record or write is uploaded, except text you choose to send to the
Claude API when you use the AI writer with Claude.

- [First run](#first-run)
- [Voices](#voices): [clone from audio](#clone-a-voice-from-audio) · [design from a description](#design-a-voice-from-a-description) · [manage](#manage-voices)
- [Projects and scripts](#projects-and-scripts): [write](#write-a-script) · [import](#import-a-script) · [AI writer](#ai-script-writer)
- [Rendering](#rendering) · [Scenes (MOSS-TTSD)](#scenes-render-a-block-of-lines-at-once)
- [Timeline](#timeline) · [Mix](#mix-music-sfx-and-mastering) · [Export](#export)
- [Settings](#settings) · [Keyboard shortcuts](#keyboard-shortcuts) · [Responsible use](#responsible-use)

---

## First run

The setup wizard opens the first time you start Podsmith.

1. **Data folder:** where voices, projects, Python environments and AI models live. Models need 15–60 GB depending on
   the engines you choose, so pick a drive with space (the default is `D:\Podsmith` when you have a D: drive).
2. **System check:** confirms your NVIDIA GPU and FFmpeg. If FFmpeg is missing, **Install FFmpeg** runs
   `winget install Gyan.FFmpeg.Shared` for you.
3. **Choose speech engines:** each shows its download size and licence. All are licensed for commercial use.
   - **Qwen3-TTS** (recommended): voice design and cloning.
   - **Tools** (recommended): transcription, cleanup and quality checks. Most features need it.
   - **VoxCPM2:** expressive cloning with emotion control.
   - **Chatterbox:** cloning with laughs, sighs and other non-verbal sounds. Its audio carries Resemble AI's inaudible
     PerTh watermark.
   - **MOSS-TTSD (experimental):** renders whole multi-speaker scenes at once (~24 GB).
4. **Installing:** each engine gets its own Python environment, downloads its models and runs a self-test. Press
   **Hear self-test** to listen. This can take a while the first time; you can add or remove engines later in
   **Settings → Engines**.
5. **Starter voices (optional):** Podsmith designs four voices to get you going.

## Voices

Open **Voices** in the sidebar. Each voice card shows whether it was cloned or designed, its consent record, default
engine and tags, with a preview to play.

### Clone a voice from audio

**Voices → Clone a voice**

1. **Voice source:** drop a WAV, MP3, M4A or FLAC file (3 seconds to 10 minutes), or record from your microphone. The
   recorder shows prompts to read and a level meter. 10–30 seconds of clean, natural speech works best.
2. **Consent:** say whose voice it is (yours, someone who gave permission, or a licensed recording) and add an optional
   note. Podsmith records this with the voice.
3. **Clean up:** Podsmith denoises, can isolate the voice from music, trims silence and evens out the level. Compare
   **Before / after**, switch steps on or off, and drag on the waveform to choose the best stretch as the reference
   clip.
4. **Transcript:** filled in automatically. Correct any mistakes; an accurate transcript improves the clone.
5. **Save:** name the voice and set its accent, default engine and tags.

### Design a voice from a description

**Voices → Design a voice**

1. Describe the voice, for example *"relaxed Australian man in his 40s, warm gravelly voice, laid-back pace"*. Chips
   for age, gender, accent and style help; **Extra details** adds anything else.
2. Choose the engine and press **Generate**. You get three candidates.
3. Play them, regenerate if none fit, and **Save this voice** on the one you like.

### Manage voices

Click a voice to open its details. You can rename it, edit its transcript, accent, tags and default engine, duplicate
it, delete it (after a confirmation that names the voice), and export it as a `.podsmith-voice` file to use on
another machine (**Voices → Import** brings it back). Any voice works with every installed engine that can clone.

## Projects and scripts

**Projects → New project:** name it, choose a type (podcast, dialogue, narration…) and add up to 8 speakers, each with
a voice. You can change the cast any time in the **Cast** panel on the left of the Script tab.

**Where projects are on disk:** each project is a folder in `<data folder>/projects`, named by its ID (the data folder
is chosen in Settings → General). **Open projects folder** on the Projects page opens that folder, and the folder
button at the top right of a project opens its own folder.

### Write a script

The **Script** tab is a list of lines. Each line has a speaker, text and a status dot (draft, queued, ready, failed).

- **Enter** adds a line, **Tab** / **Shift+Tab** switches the speaker, **Alt+↑/↓** moves a line.
- Type **[** to insert a non-verbal sound such as `[laugh]`, `[sigh]` or `[gasp]`. Engines that can't voice a tag
  drop it and tell you.
- Write **delivery cues** in square brackets right in the text: `[slower, deliberate] Take your time. [pause]
  [very excited] Then go for it!` Pace and pauses work with every engine; emotions with VoxCPM2 and Chatterbox; any
  other words become a direction for VoxCPM2. A cue lasts until the next cue or the end of the line and is never
  spoken. See [the script format](SCRIPT_FORMAT.md#delivery-cues) for the full list.
- The **Inspector** on the right sets the selected line's emotion, intensity, speed, a free-text direction ("leaning
  in, conspiratorial"), the gap before it or an overlap with the previous line, the engine and the seed, and shows its
  takes and quality report.
- **Search** (Ctrl+F), filter by status or speaker, and jump to a chapter with the **Chapters** menu.
- Select several lines (Ctrl+click or Shift+click) to set their speaker, emotion or engine in one go, render them,
  delete them, or render them as a scene.
- Undo/redo (Ctrl+Z / Ctrl+Y) covers every edit, and the script saves automatically.

### Import a script

**Import** accepts plain text, Markdown and Word (`.docx`) files in the [Podsmith script format](SCRIPT_FORMAT.md),
including plain `NAME: text` scripts from anywhere. If the script names speakers who aren't in your cast, a mapping
dialog lets you match each one to a cast member or add a new speaker with a voice. Lines Podsmith can't parse are
still imported, as plain text, with a warning. **Export** (.txt / .docx) writes the same format back out.

### AI script writer

The **AI writer** tab drafts a script from your sources.

1. **Sources:** a topic or brief, article URLs, and PDF, Word, text or Markdown files.
2. **Brief:** a format preset, a length from 30 seconds to 2 hours, tone, audience and extra instructions. The cast
   comes from the project.
3. **Writer:** Claude (needs an API key in **Settings → AI script writer**), or a local model in LM Studio, Unsloth
   Studio or Ollama.
4. **Outline:** Podsmith proposes an episode title, summary and segments. Edit titles, minutes, goals and key points;
   reorder or delete segments.
5. **Generate:** each segment is written into the Script tab with progress shown per segment.

## Rendering

**Render** (top bar) queues every line that is new or changed. Lines render in the background with progress and an
estimated finish time in the **Jobs** drawer, and the queue carries on after you close and reopen Podsmith. Only
changed lines re-render.

The arrow next to **Render** chooses the engine for every line: **Each voice's own engine** (as set in the cast), or
one engine for the whole project — for example VoxCPM2 when lines have emotions or `[cue]` directions, which Qwen3
reads neutrally. Each engine is listed with what it can do. The button then shows your choice (**Render (7) ·
VoxCPM2**), and lines made with a different engine render again. An engine set on a single line in the Inspector
still takes priority.

Every take is checked automatically: Podsmith transcribes it and compares it with your script, and checks speed,
silences and clipping. Bad takes are retried with a new seed; lines that still fail are marked **Failed** with the
reason. **Re-render failed** retries them all. **Ctrl+R** renders a line again with a new seed; earlier takes stay in
the Inspector so you can switch back.

### Scenes: render a block of lines at once

With MOSS-TTSD installed, you can render a run of spoken lines (up to 5 speakers, about 10 minutes) in a single pass
for more natural turn-taking. Select the lines and press **Render as scene**; if the button is greyed out, hover over
it to see why (the lines must be next to each other and every speaker needs a voice).

The **Scenes** strip above the script shows each scene's status and quality score. A finished scene replaces its
lines on the timeline. If you later edit any of those lines, the scene is marked **Out of date** and the lines go back
to their own takes until you render it again. Remove a scene to return to per-line takes. MOSS ignores non-verbal tags
and emotion settings.

## Timeline

The **Timeline** tab shows one track per speaker, plus Scenes, Music and SFX.

- **Play** from the start or double-click a clip to play from there. **J / K / L** shuttle; zoom with the slider.
- Drag a clip to move it, drag its edges to trim, and right-click for regenerate, takes and pin/unpin.
- Backchannels ("mm-hm", "yeah") sit over the line they react to. Overlaps are marked with ⤺.
- Lines inside a scene show dotted and can't be dragged: the scene's audio sets their timing.

## Mix: music, SFX and mastering

The **Mix** tab adds music and sound effects and sets the final sound.

- Import music and SFX into the asset browser, then place them on the timeline. Each item has gain, fade in/out,
  loop, and **duck** (lower the music automatically under speech).
- Script cues such as `{music: theme fade=2s}` place assets by name.
- **Mix settings** set the pace, room tone and speaker processing. **Mixdown preview** renders the full mix so you can
  listen before exporting.

## Export

The **Export** tab writes the finished episode.

- **Presets:** Podcast MP3, Master WAV (24-bit), Full package, Stems only, Subtitles & transcript, Social clip.
- **Audio:** MP3, WAV, FLAC and M4A; loudness target (Podcast −16 LUFS stereo / −19 LUFS mono, Spotify/YouTube −14,
  Broadcast −23, or custom); MP3 bitrate; stereo or mono; embedded chapters; stems per speaker.
- **Text & video:** SRT/VTT subtitles (optionally with speaker labels), a transcript (TXT, Markdown or Word, with
  optional timestamps), and an **audiogram** MP4 for social media in 9:16, 1:1 or 16:9 with a waveform and
  word-by-word captions. Choose a time range for short clips.
- **Episode details:** show name, author, episode number and comment are written into the file's tags, with the cover
  image if the project has one.

Exports go to the project's `exports` folder; **Open folder** shows them and **Also copy to folder…** copies them
somewhere else. The result shows the measured loudness and peak.

## Video (ComfyUI)

The **Video** tab turns an episode into a talking-head video with
[ComfyUI](https://www.comfy.org) and the LTX-2.3 model. Each speaker gets a portrait; the camera cuts to whoever is
talking and LTX-2.3 animates that portrait to lip-sync their lines. Long shots are made in chunks of up to ~9 s, and
each chunk starts from the last frame of the one before, so motion carries on across the joins.

1. **ComfyUI:** start ComfyUI (Comfy Desktop listens on port 8000 or 8188) and enter its address. **Check** confirms
   it has the LTX-2.3 models and nodes. If anything is missing, open the **LTX-2.3: Image Audio to Video** template in
   ComfyUI once; it offers to download the models (~43 GB).
2. **Cast:** add a clear, front-facing portrait for each speaker (photo or illustration, face and shoulders in frame).
   Optionally describe how each person should look and act; otherwise a podcast-host prompt is used.
3. **Look:** a scene description shared by everyone, the video size (landscape, vertical or square), the chunk length,
   the shortest shot (quick interjections stay on the current speaker), and whether a new shot of someone continues
   from their last frame or restarts from their portrait (less drift on long episodes).
4. **Render:** try **Only part** (the first 30 s by default) to check the look, then render the whole episode. The
   estimate improves after the first render, because Podsmith measures your GPU's speed.

On an RTX 4080 SUPER, 1280×704 takes about 11 seconds per second of video, so a 30-minute episode takes ~5½ hours.
Podsmith's speech models are ejected while the video renders, and ComfyUI is asked to unload LTX-2.3 when it
finishes. Finished chunks are kept: **Stop** and render again later, or restart Podsmith mid-render, and it picks up
where it left off. Changing the mix, portraits, prompts or settings starts the chunks again. Videos are saved in the
project's `exports` folder and listed under **Previous videos**.

### Background video

Choose **Background video** under **Style** for an audiogram with moving pictures: LTX-2.3 makes footage from your
prompt (no portraits, no lip-sync) and Podsmith lays the episode audio and overlays on top.

- **What should the footage show?** Describe the scene and camera movement. Add an optional **start image** to begin
  the footage from your own picture.
- **Footage:** loop a 10–60 s clip (quick to make; the end crossfades into the start so the loop doesn't jump), or
  generate footage for the whole episode (never repeats, takes as long as talking heads).
- **Overlays**, each on or off: **Subtitles** (word-by-word highlight), **Speaker names**, **Waveform** and
  **Episode title**. Changing overlays re-uses the footage already made.

The video size sets the shape: landscape gives a 1920×1080 video, vertical 1080×1920 and square 1080×1080.

## Videos from an image

The **Videos** page (left bar) builds a video from a picture, a few seconds at a time, without a podcast. You give
the first frame and describe what happens; when that segment looks right, you describe what happens next, and the
next segment carries on from where the last one ended. You can also cut or fade to a new shot from another picture.
Podsmith then stitches the segments into one video. It uses the same ComfyUI and LTX-2.3 setup as the Video tab (see
above).

1. **New video:** name it and pick a size (landscape, vertical or square). Pictures are cropped to that shape.
2. **Start image:** drop or choose a picture. Without one, segment 1 is made from its prompt alone.
3. **Look & sound:**
   - **Style** (optional): words added to every prompt, such as a film look or lighting, to keep segments consistent.
   - **Sound:** **Silent** (the picture moves freely; add a soundtrack if you like) or **LTX makes the sound**, where
     LTX-2.3 generates sound to match each segment: ambience, effects, voices. Describe the sound in the prompt too,
     e.g. "waves crash, gulls cry".
   - **Seed:** tick **Same for every segment** to generate every segment with one seed instead of a random one each.
     That can help the sound and look stay alike from segment to segment. **New take** is off while it's locked; the
     refresh button next to the seed picks a new one for the whole video.
   - **Longest single generation** (default 10 s): a segment longer than this is made in parts, each carrying on from
     the end of the one before like a continuing segment, and joined into one clip. Its card shows how many parts.
     Lower it if long segments fail or ComfyUI runs out of graphics memory; raise it (up to 30 s) for fewer joins.
4. **Segment 1:** describe what happens: the motion and the camera, not just the scene, since the picture already
   sets the scene. Pick a length (2–60 s) and click **Generate**. The clip appears in the card when it's done. Every
   part of a long segment follows the same prompt, so for action that changes along the way, use several segments.
5. **Continue the shot** adds a segment that carries on from the end of the one before; describe what happens next.
   Or **Add a new shot**: drop a new picture into its card (or leave it empty to make the shot from its prompt alone)
   and choose how it's joined to the segment before: **Cut**, **Crossfade**, **Fade through black / white**,
   **Wipe**, **Slide** or **Circle open**, lasting 0.25–3 s. Any segment can be switched between the two with the
   menu at the top of its card. Generate each one, and repeat until the story is told. **Generate the rest** runs
   every segment that isn't done yet, in order.
6. **Stitch into one video** joins them all. Optional extras first:
   - **Soundtrack:** any audio file (a Podsmith episode export, for example), trimmed or padded with silence to the
     video's length. With LTX sound on, choose whether it plays quietly under that sound, at half or full volume with
     it, or instead of it.
   - **Fade in from black / Fade out to black** for the start and end of the whole video (the sound fades too).

**Characters.** Under **Characters**, add the people (or animals, robots, ...) that appear in your videos: a name,
a short description of how they look (e.g. "woman in her 30s, short red hair, green raincoat") and a clear picture
of them, ideally showing the face and clothes. Characters are shared by all your videos. Name one in a prompt with
`@`, e.g. `@Mara walks to the door`:

- In a **segment's prompt**, the first `@Mara` becomes "Mara (woman in her 30s, ...)" when it's sent to LTX, so the
  look is described the same way every time. Changing a character's description puts the segments that name them
  out of date; renaming one updates every prompt that names them.
- A **shot's picture** (segment 1's start image, or a new shot's image) can be made for you: describe the first
  frame in the **Make the start image / shot's picture with Qwen Image** box under the card, e.g. `@Mara and @Joe sit
  at a café table by the window at dusk, medium shot`, and click **Make the picture**. Qwen Image 2.1 in your
  ComfyUI draws the scene with the named characters taken from their pictures (up to 10), at the video's shape. It
  takes about 30 s. Characters without a picture are described in words instead. **Make a new picture** tries again;
  the new picture replaces the old one, so that shot's segments need generating again. The picture uses the video's
  **Style** too. Needs the Qwen Image 2.1 models in ComfyUI (the "Image Edit (Qwen Image 2.1)" template's set).

LTX only sees a shot's first picture and the prompt, so characters stay closest to their picture at the start of a
shot; faces can drift a little in long shots or wide, small framings. A new shot from a fresh picture brings them
back.

**Takes.** Not happy with a segment? **New take** generates it again with a new random seed. Every take is kept, so
use the arrows (**Take 2 of 3**) to go back to one you liked better.

**Out of date.** A continuing segment starts from the one before, so changing a segment changes the ones that carry
on from it. If you regenerate segment 2, pick another of its takes, or edit its prompt or length, a continuing
segment 3 is marked **Out of date**: its start no longer matches the new end of segment 2. Click **Update** on it, or
**Generate the rest**. A new shot doesn't depend on the segment before, so it stays up to date. You can still stitch
with out-of-date segments, but a continuing shot will jump where each one starts. Changing the start image, the
style, the sound, the seed or the video size puts segments out of date. If you switch back, the matching takes are
reused rather than generated again.

**Seamless joins.** A continuing segment starts from the last 9 frames of the segment before: the last 8 of its clip
plus one extra frame generated just past its end. LTX sees the motion it has to carry on, re-creates those frames and
Podsmith drops the 8 already shown, so the clip starts on the extra frame. Joins neither repeat nor skip a frame, and
motion doesn't pause at the join. With LTX sound, the sound for those overlapping frames is crossfaded under the end
of the segment before, so it carries across the join. Clips that only continue or cut are copied together without
re-encoding; transitions and fades re-encode the video once (high quality).

Generating runs in the background (watch it in **Jobs**). Podsmith's speech models are ejected first so ComfyUI gets
the GPU. **Stop** keeps the segments already finished. Stitched videos are listed under **Stitch** and saved in
`<data folder>/sequences/<id>/exports`; the folder button next to the video's name opens its folder, and **Open videos
folder** on the Videos page opens the folder that holds them all. Long continuous shots can slowly drift in colour or detail, because each
segment inherits the one before. A strong **Style** line helps, and so does keeping segments to 5–10 s; a new shot
from a fresh picture resets the drift.

## Settings

- **Engines:** install, remove and self-test engines; see each one's status, measured speed and GPU memory, licence
  and watermark.
  - **GPU memory:** speech models stay loaded between renders so the next line starts quickly. **Eject now** (or
    **Eject** in the status bar) stops the speech engines and frees all of their GPU memory for ComfyUI or a local AI
    writer; they load again (10–30 s) on the next render. **Eject when idle for** does this automatically after 5–60
    minutes without GPU work (default 10 minutes; **Never** keeps them loaded).
- **General & audio:** data folder, input device and defaults.
- **AI script writer:** Claude API key and model; LM Studio address and model; Unsloth Studio address, API key and
  model; or Ollama host and model.
  - **LM Studio:** in LM Studio's Developer tab, start the server (default `http://127.0.0.1:1234/v1`). Podsmith lists
    your downloaded models and LM Studio loads the one you pick. Use a context length of 32k or more for long episodes.
  - **Unsloth Studio:** load a model in Studio, then create an API key in **Settings → API** (`sk-unsloth-…`) and paste
    it into Podsmith. The address is printed when Studio starts (usually `http://127.0.0.1:8888/v1`).
  - Podsmith ejects its speech models while a local writer runs. LM Studio and Unsloth Studio keep their model in
    GPU memory afterwards, so eject it there before rendering audio.
- **Diagnostics:** logs, GPU information and a debug bundle to attach to bug reports.

**Backups:** a project's menu can save it as a `.podsmith` file (script, takes, assets and the voices it uses) and
restore it later, on this or another computer. Deleted voices and projects are kept for 30 days before being purged.

## Keyboard shortcuts

| Keys | Action |
|---|---|
| Space | Play / pause |
| Ctrl+Enter | Render and play the current line |
| Ctrl+Shift+Enter | Render all changed lines |
| Enter | New line |
| Tab / Shift+Tab | Next / previous speaker |
| Alt+↑ / Alt+↓ | Move line |
| Ctrl+D | Duplicate line |
| Ctrl+R | Regenerate with a new seed |
| Ctrl+Z / Ctrl+Y | Undo / redo |
| Ctrl+F | Search the script |
| [ | Insert a non-verbal tag |
| J / K / L | Timeline shuttle |
| Ctrl+E | Export |

## Responsible use

Only clone voices you have the right to use: your own, someone who has given you permission, or a recording licensed
for it. Podsmith records the consent you give with every cloned voice. Don't use cloned voices to deceive or
impersonate people. Chatterbox audio carries an inaudible watermark identifying it as synthetic; Podsmith never removes
it.
