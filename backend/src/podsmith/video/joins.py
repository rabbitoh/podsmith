"""Joining video-sequence clips: the picture (stream-copied, or re-encoded when there are transitions or fades) and
the sound (each clip's own: LTX's generated sound or an uploaded video's; a soundtrack; or both).

Join kinds, for the clip that follows:
* ``continue``: the clip carries on the same shot. Its sound was generated from ``skip`` frames *before* the clip
  (the overlap with the clip before), and those are crossfaded under the end of the clip before, so the sound
  carries across the join without a click or a sudden change;
* ``cut``: a hard cut to a new shot;
* an FFmpeg ``xfade`` transition (``fade``, ``fadeblack``, ...): the two clips overlap by ``overlap`` frames, so
  the video gets shorter by that much; the sound crossfades over the same frames.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..audio import ffmpeg

FPS = 24
TRANSITIONS = ("cut", "fade", "fadeblack", "fadewhite", "wipeleft", "slideleft", "circleopen")
EDGE_S = 0.01  # a hard cut in the sound gets 10 ms fades either side, so it doesn't click
VIDEO_ENCODE = ["-c:v", "libx264", "-preset", "fast", "-crf", "16", "-pix_fmt", "yuv420p"]


@dataclass
class Piece:
    clip: Path
    keep: int  # frames in the clip
    skip: int = 0  # frames generated before the clip (their sound is at the start of ``audio``)
    audio: Path | None = None  # LTX's sound for every generated frame, if any
    join: str = "cut"  # how it joins the piece before: continue | cut | an xfade transition
    overlap: int = 0  # frames a transition overlaps the piece before


def clamp_overlap(frames: int, prev_keep: int, keep: int) -> int:
    """A transition takes at most half of either clip, so transitions on both ends of a clip never overlap."""
    return max(1, min(int(frames), prev_keep // 2, keep // 2))


def total_frames(pieces: list[Piece]) -> int:
    return sum(p.keep for p in pieces) - sum(p.overlap for p in pieces[1:] if p.join not in ("continue", "cut"))


def _s(frames: float) -> str:
    return f"{frames / FPS:.6f}"


def picture(pieces: list[Piece], out: Path, work: Path, fade_in_s: float = 0.0, fade_out_s: float = 0.0,
            reencode: bool = False) -> Path:
    """The joined picture, no sound. Without transitions or fades the clips are stream-copied (no quality loss),
    unless ``reencode`` (clips from different encoders can't be stream-copied into one file)."""
    transitions = any(p.join not in ("continue", "cut") and p.overlap > 0 for p in pieces[1:])
    if not transitions and fade_in_s <= 0 and fade_out_s <= 0 and not reencode:
        lst = work / "concat.txt"
        # absolute forward-slash paths (the concat demuxer treats backslashes as escapes); quotes escaped the shell way
        entries = (str(p.clip.resolve().as_posix()).replace("'", "'\\''") for p in pieces)
        lst.write_text("".join(f"file '{e}'\n" for e in entries), encoding="utf-8")
        ffmpeg.run(["-f", "concat", "-safe", "0", "-i", lst.name, "-map", "0:v:0", "-c:v", "copy", "-an", str(out)],
                   cwd=work)
        lst.unlink(missing_ok=True)
        return out
    args: list[str] = []
    parts: list[str] = []
    for i, p in enumerate(pieces):
        args += ["-i", str(p.clip)]
        parts.append(f"[{i}:v]fps={FPS},setpts=PTS-STARTPTS,settb=AVTB,format=yuv420p[v{i}]")
    cur, length = "v0", pieces[0].keep
    for i, p in enumerate(pieces[1:], start=1):
        nxt = f"x{i}"
        if p.join in ("continue", "cut") or p.overlap <= 0:
            parts.append(f"[{cur}][v{i}]concat=n=2:v=1:a=0,settb=AVTB[{nxt}]")
            length += p.keep
        else:
            parts.append(f"[{cur}][v{i}]xfade=transition={p.join}:duration={_s(p.overlap)}:offset={_s(length - p.overlap)},"
                         f"settb=AVTB[{nxt}]")
            length += p.keep - p.overlap
        cur = nxt
    fades = _fades("fade", length, fade_in_s, fade_out_s)
    parts.append(f"[{cur}]{fades + ',' if fades else ''}format=yuv420p[v]")
    script = work / "picture.filter"
    script.write_text(";\n".join(parts), encoding="utf-8")
    ffmpeg.run([*args, "-/filter_complex", script.name, "-map", "[v]", *VIDEO_ENCODE, "-an", "-frames:v",
                str(length), str(out)], cwd=work)
    script.unlink(missing_ok=True)
    return out


def _fades(kind: str, length: int, fade_in_s: float, fade_out_s: float) -> str:
    """``fade`` / ``afade`` filters for the start and end of the whole video (empty string when there are none)."""
    total = length / FPS
    fi, fo = max(0.0, fade_in_s), max(0.0, fade_out_s)
    if fi + fo > total:  # very short video: share it out
        fi, fo = (fi * total / (fi + fo), fo * total / (fi + fo)) if fi + fo else (0.0, 0.0)
    out = []
    if fi > 0:
        out.append(f"{kind}=t=in:st=0:d={fi:.4f}")
    if fo > 0:
        out.append(f"{kind}=t=out:st={total - fo:.4f}:d={fo:.4f}")
    return ",".join(out)


def generated_sound(pieces: list[Piece], dst: Path, work: Path) -> Path:
    """One WAV of every clip's generated sound, laid against the joined picture (see the module notes)."""
    args: list[str] = []
    parts: list[str] = []
    n_in = 0
    labels = []
    for i, p in enumerate(pieces):
        lead = p.skip if (i > 0 and p.join == "continue" and p.skip > 0 and p.audio is not None) else 0
        start, length = (p.skip - lead) / FPS, (lead + p.keep) / FPS
        if p.audio is not None:
            args += ["-i", str(p.audio)]
            src = f"[{n_in}:a]"
            n_in += 1
            chain = f"{src}aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,atrim=start={start:.6f},"
        else:  # a clip made without sound (e.g. before the sound was switched on): silence
            chain = "anullsrc=r=48000:cl=stereo,aformat=sample_fmts=fltp:channel_layouts=stereo,"
        chain += f"asetpts=PTS-STARTPTS,apad=whole_dur={length:.6f},atrim=0:{length:.6f}"
        nxt = pieces[i + 1] if i + 1 < len(pieces) else None
        if i > 0 and p.join == "cut":
            chain += f",afade=t=in:d={EDGE_S}"
        if nxt is not None and nxt.join == "cut":
            chain += f",afade=t=out:st={length - EDGE_S:.6f}:d={EDGE_S}"
        parts.append(f"{chain}[a{i}]")
        labels.append(lead)
    cur = "a0"
    for i, p in enumerate(pieces[1:], start=1):
        lead = labels[i]
        d = lead if p.join == "continue" else (p.overlap if p.join != "cut" else 0)
        nxt = f"c{i}"
        if d > 0:
            parts.append(f"[{cur}][a{i}]acrossfade=d={_s(d)}:c1=tri:c2=tri[{nxt}]")
        else:
            parts.append(f"[{cur}][a{i}]concat=n=2:v=0:a=1[{nxt}]")
        cur = nxt
    total = _s(total_frames(pieces))
    parts.append(f"[{cur}]apad=whole_dur={total},atrim=0:{total}[out]")
    script = work / "sound.filter"
    script.write_text(";\n".join(parts), encoding="utf-8")
    ffmpeg.run([*args, "-/filter_complex", script.name, "-map", "[out]", "-c:a", "pcm_s16le", str(dst)], cwd=work)
    script.unlink(missing_ok=True)
    return dst


MIX_LEVELS = {"quiet": 0.3, "half": 0.5, "full": 1.0, "replace": 0.0}


def finish(pic: Path, frames: int, out: Path, sound: Path | None, soundtrack: Path | None, mix: str = "half",
           fade_in_s: float = 0.0, fade_out_s: float = 0.0) -> Path:
    """Put the sound under the joined picture (stream copy): the generated sound, the soundtrack, or the soundtrack
    mixed under the generated sound; padded/trimmed to exactly the picture's length, with the video's fades."""
    tmp = out.with_name(f".tmp-{out.name}")
    total = _s(frames)
    if soundtrack is not None and sound is not None and mix == "replace":
        sound = None
    fit = f"apad=whole_dur={total},atrim=0:{total}"
    fades = _fades("afade", frames, fade_in_s, fade_out_s)
    tail = f"{fit}{',' + fades if fades else ''}"
    if sound is None and soundtrack is None:
        ffmpeg.run(["-i", str(pic), "-map", "0:v:0", "-c:v", "copy", "-an", "-movflags", "+faststart", str(tmp)])
    elif sound is not None and soundtrack is not None:
        level = MIX_LEVELS.get(mix, 0.5)
        graph = (f"[1:a]aresample=48000,{fit}[g];[2:a]aresample=48000,volume={level},{fit}[m];"
                 f"[g][m]amix=inputs=2:normalize=0:duration=first,{tail}[a]")
        ffmpeg.run(["-i", str(pic), "-i", str(sound), "-i", str(soundtrack), "-filter_complex", graph, "-map", "0:v:0",
                    "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(tmp)])
    else:
        src = sound if sound is not None else soundtrack
        ffmpeg.run(["-i", str(pic), "-i", str(src), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-af", tail,
                    "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(tmp)])
    tmp.replace(out)
    return out
