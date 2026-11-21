"""Audiogram MP4 for social clips: waveform + burned-in word-highlight captions (MASTER_PROMPT §8.5 F)."""

from __future__ import annotations

import os
from pathlib import Path

from . import ffmpeg
from .captions import TimedWord, build_cues

SIZES = {"9x16": (1080, 1920), "1x1": (1080, 1080), "16x9": (1920, 1080)}


def _ass_color(hex_color: str) -> str:
    h = hex_color.lstrip("#")
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H00{b}{g}{r}".upper()


def _ts(ms: int) -> str:
    cs = max(0, ms) // 10
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, c = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def _esc(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", "\\N")


def build_ass(words: list[TimedWord], width: int, height: int, title: str, accent: str, duration_ms: int,
              captions: bool = True, speakers: bool = True, show_title: bool = True) -> str:
    """ASS overlay: optional title, word-highlight captions and the speaker's name (each independently)."""
    font_size = int(width * 0.062)
    title_size = int(width * 0.045)
    caption_y = int(height * (0.64 if height > width else 0.72))  # top of the caption block
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {width}", f"PlayResY: {height}", "WrapStyle: 0", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Cap,Arial,{font_size},{_ass_color(accent)},&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,4,0,5,80,80,0,1",
        f"Style: Title,Arial,{title_size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,3,0,8,80,80,{int(height * 0.08)},1",
        f"Style: Speaker,Arial,{int(font_size * 0.7)},{_ass_color(accent)},&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,1,0,1,3,0,5,80,80,0,1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    if show_title and title:
        lines.append(f"Dialogue: 0,{_ts(0)},{_ts(duration_ms)},Title,,0,0,0,,{_esc(title)}")
    for cue in build_cues(words):
        if not captions:
            if speakers and cue.speaker:  # name alone, where the captions would be
                lines.append(f"Dialogue: 1,{_ts(cue.start_ms)},{_ts(cue.end_ms)},Speaker,,0,0,0,,"
                             f"{{\\an8\\pos({width // 2},{caption_y})}}{_esc(cue.speaker.upper())}")
            continue
        cue_words = [w for w in words if cue.start_ms <= w.start_ms < cue.end_ms + 1]
        parts = []
        for w in cue_words:
            k = max(1, (w.end_ms - w.start_ms) // 10)
            parts.append(f"{{\\kf{k}}}{_esc(w.word)} ")
        text = "".join(parts).strip() or _esc(cue.text)
        # captions hang down from caption_y and the name sits just above them, so a 3-line cue can't cover it
        lines.append(f"Dialogue: 1,{_ts(cue.start_ms)},{_ts(cue.end_ms)},Cap,,0,0,0,,"
                     f"{{\\an8\\pos({width // 2},{caption_y})}}{text}")
        if speakers and cue.speaker:
            lines.append(f"Dialogue: 1,{_ts(cue.start_ms)},{_ts(cue.end_ms)},Speaker,,0,0,0,,"
                         f"{{\\an2\\pos({width // 2},{caption_y - int(font_size * 0.3)})}}{_esc(cue.speaker.upper())}")
    return "\n".join(lines) + "\n"


def render_audiogram(audio: Path, out: Path, words: list[TimedWord], title: str, aspect: str = "9x16",
                     background: str = "#0e1014", accent: str = "#f5a524", image: str | None = None, fps: int = 30,
                     background_video: Path | None = None, loop_video: bool = False, captions: bool = True,
                     speakers: bool = True, waveform: bool = True, show_title: bool = True) -> Path:
    width, height = SIZES.get(aspect, SIZES["9x16"])
    duration_ms = int(ffmpeg.duration_s(audio) * 1000)
    work = out.parent
    ass = work / ".audiogram.ass"
    ass.write_text(build_ass(words, width, height, title, accent, duration_ms, captions, speakers, show_title),
                   encoding="utf-8")
    wave_h = int(height * 0.18)
    inputs: list[str] = []
    if background_video is not None:
        inputs += (["-stream_loop", "-1"] if loop_video else []) + ["-i", str(background_video)]
        dim = "eq=brightness=-0.12" if (captions or speakers or waveform or show_title) else "null"
        bg = (f"[0:v]fps={fps},scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
              f"crop={width}:{height},setsar=1,{dim}[bg]")
    elif image and Path(image).exists():
        inputs += ["-loop", "1", "-framerate", str(fps), "-i", str(image)]
        bg = f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1,eq=brightness=-0.25[bg]"
    else:
        inputs += ["-f", "lavfi", "-i", f"color=c={background}:s={width}x{height}:r={fps}"]
        bg = "[0:v]setsar=1[bg]"
    inputs += ["-i", str(audio)]
    if waveform:
        filt = (f"{bg};[1:a]aformat=channel_layouts=mono,showwaves=s={width}x{wave_h}:mode=cline:rate={fps}:"
                f"colors={accent}|{accent},format=rgba,colorchannelmixer=aa=0.85[w];"
                f"[bg][w]overlay=0:(H-h)/2-{int(height * 0.06)}:shortest=1[v1];[v1]subtitles={ass.name}[v]")
    else:
        filt = f"{bg};[bg]subtitles={ass.name}[v]"
    tmp = out.with_name(f".tmp-{os.getpid()}-{out.name}")
    ffmpeg.run([*inputs, "-filter_complex", filt, "-map", "[v]", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast",
                "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-shortest",
                "-t", f"{duration_ms / 1000:.3f}", "-movflags", "+faststart", tmp.name], cwd=work)
    tmp.replace(out)
    ass.unlink(missing_ok=True)
    return out
