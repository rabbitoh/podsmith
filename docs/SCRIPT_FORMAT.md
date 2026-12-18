# Podsmith script format

The format Podsmith imports and exports (`.txt`, `.md`, `.docx`) and the AI writer produces. It is plain UTF-8 text
with one element per line; blank lines are ignored. Exporting a script and importing it again gives back exactly the
same script.

```text
# Chapter: Cold open
{music: intro-theme fade=2s duck=off}
MIA: G'day and welcome back to the show.
JACK (excited, 0.8): No way, you actually did it? [laugh]
MIA (bc): yeah
JACK (over -300ms): Hang on—
MIA (gap 800ms): So… where do we start?
JACK: [slower, deliberate] At the beginning. [pause] [excited] And then we go big!
{sfx: door-creak}
{pause: 1.5s}
```

## Speech lines

```text
NAME: text
NAME (modifiers): text
```

- **Speaker:** everything before the first `:` (letters, digits, spaces, `.`, `'`, `-`; up to 40 characters). Names
  are matched to the cast ignoring case. Unknown names open a mapping dialog on import, where you can pick an existing
  speaker or add a new one.
- **Lines without `NAME:`** continue with the previous speaker. If the very first line has no speaker, it goes to
  `Narrator`.
- **Non-verbal tags** go inline in square brackets: `[laugh]`, `[chuckle]`, `[sigh]`, `[gasp]`, `[cough]`,
  `[clears throat]`, `[groan]`, `[sniff]`, `[crying]`, `[shush]`, `[breath]`, `[hmm]`, `[whisper]`. Engines that
  can't voice a tag drop it and warn you. Any other bracket is a delivery cue (below).

### Delivery cues

Anything else in square brackets is a **delivery cue**: a quick way to say how the next words should sound. Cues are
never spoken, and they don't appear in captions or transcripts.

```text
MIA: [slower, deliberate] Take your time. [pause] Think it over. [very excited] Then go for it!
```

A cue applies to the text after it, until the next cue or the end of the line, so one line can change delivery
partway through. It sits on top of the line's modifiers: `MIA (calm): [faster] …` is calm *and* faster. A `[pause]`
keeps the current delivery. Several cues can share a bracket, separated by commas or "and".

| Cue | Effect | Engines |
|---|---|---|
| Pace: `slower`, `slow`, `very slow`, `faster`, `quickly`, `rushed`, `a bit slower`, `speed 1.2` | Speaking rate | All |
| Emotion: `happy`, `excited`, `sad`, `angry`, `nervous`, `surprised`, `calm`, `serious`, `sarcastic`, `whispering`, `warm`, `playful` (and forms like `sadly`, `furious`, `teasing`) | Emotion; `very`, `really`, `slightly`, `a bit`, `somewhat` set the strength | VoxCPM2, Chatterbox |
| Pause: `pause` (0.5 s), `beat` (0.4 s), `short pause`, `long pause` (1.2 s), `dramatic pause`, `pause 1.5s` | Silence at that point | All |
| Anything else: `deliberate`, `leaning in`, `conspiratorial`, `like telling a secret` | Free-text direction | VoxCPM2 |

`deliberate`, `measured` and `thoughtful` also slow the pace slightly, and `urgent` and `breathless` speed it up, so
they have an effect on every engine. Where an engine can't follow an emotion or direction, the line still renders and
shows a warning — choose VoxCPM2 from the arrow next to **Render** to render every line with an engine that follows
them. In the editor, typing `[` offers common cues next to the non-verbal tags.

### Modifiers

Comma-separated, in brackets after the name, in any order:

| Modifier | Meaning | Example |
|---|---|---|
| emotion | `neutral`, `happy`, `excited`, `sad`, `angry`, `fearful`, `surprised`, `calm`, `serious`, `sarcastic`, `whisper`, `warm`, `playful` | `JACK (calm): …` |
| intensity | a number from `0` to `1` (default 0.5) | `JACK (excited, 0.8): …` |
| `speed=` | speaking rate, 1.0 is normal | `MIA (speed=1.1): …` |
| `"direction"` | free-text acting note, in double quotes | `MIA ("leaning in, conspiratorial"): …` |
| `over -300ms` | start 300 ms before the previous line ends (overlap) | `JACK (over -300ms): Hang on—` |
| `gap 800ms` | an explicit gap before this line | `MIA (gap 800ms): So…` |
| `bc` | a backchannel ("mm-hm", "yeah") over the previous line, starting 60% of the way through | `MIA (bc): yeah` |
| `bc @0.3` | a backchannel starting 30% of the way through the previous line | `MIA (bc @0.3): mm-hm` |

Durations accept `ms` or `s` (`800ms`, `0.8s`, or a bare number of milliseconds).

## Other elements

| Line | Meaning |
|---|---|
| `# Chapter: Title` (also `## Title`, `### Title`) | A chapter marker: a chapter in exported MP3/M4A files and `chapters.json` |
| `{music: name}` | Start a music asset from the project's library, matched by name |
| `{sfx: name}` | Play a sound effect asset |
| `{pause: 1.5s}` | Silence before the next line |

Music and SFX cues take options after the asset name:

| Option | Meaning |
|---|---|
| `fade=2s` | fade in and out |
| `duck=off` | don't lower the music under speech (music ducks by default) |
| `gain=-6dB` | volume change |
| `loop=on` | loop until the next music cue (or the end) |

`{music: stop}` ends the current music.

A whole line in square brackets is a stage direction, never speech, so scripts written elsewhere import cleanly:
`[CUE: PAUSE – 3 seconds]`, `[pause]` or `[long pause]` become pauses; `[MUSIC: warm bed]`, `[CUE: SFX – door
slams]` become music and sound cues named after their description (rename them to an asset in your library to hear
them); anything else, like `[Host leans in]`, is skipped with a warning. `[laugh]` alone on a line stays a sound the
current speaker makes.

## Errors

Import never fails because of one bad line. A malformed modifier (for example `speed=fast`) or cue becomes a warning
with its line number, and the line is still imported. A line that doesn't look like `NAME: text` is imported as
speech for the current speaker.

## Word and Markdown files

- **DOCX:** each paragraph is read as one line, with the same rules.
- **Markdown:** emphasis (`*`, `_`) is stripped; `#` headings become chapters.
- **Plain scripts** from anywhere (`NAME: text` on each line) import with no extra markup.
