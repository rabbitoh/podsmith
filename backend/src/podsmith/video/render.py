"""Talking-head episode video through ComfyUI (LTX-2.3 image + audio -> video).

Flow: mix the episode -> plan shots (camera on whoever speaks) -> for each chunk, upload a start image and the
matching slice of the mix, run the LTX graph, download the clip and its hand-off frame -> concatenate the clips
(stream copy) and lay the full mix underneath.

Chunks are cached in ``projects/<pid>/video/work/<key>/``; the key covers the mix, the plan, the portraits and the
prompts, so a stopped or crashed render resumes where it left off and any change starts a fresh folder.
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .. import projects
from ..audio import ffmpeg
from ..db import seed as settings
from ..errors import PodsmithError
from . import ltx, planner
from .comfy import ComfyClient, outputs_of

log = logging.getLogger("podsmith.video")

FPS = 24
SIZES: dict[str, tuple[int, int, str]] = {
    "1280x704": (1280, 704, "Landscape HD (1280×704)"),
    "960x512": (960, 512, "Landscape, faster (960×512)"),
    "704x1280": (704, 1280, "Vertical HD (704×1280)"),
    "512x960": (512, 960, "Vertical, faster (512×960)"),
    "768x768": (768, 768, "Square (768×768)"),
}
BG_DEFAULTS: dict[str, Any] = {"prompt": "", "image": None, "loop_s": 20.0, "subtitles": True, "speakers": True,
                               "waveform": True, "title": True}
DEFAULTS: dict[str, Any] = {"mode": "talking", "size": "1280x704", "max_chunk_s": 9.0, "min_shot_s": 2.0,
                            "continuity": "speaker", "scene": "", "speakers": {}, "bg": BG_DEFAULTS}
# Measured on an RTX 4080 SUPER (16 GB), 1280x704, warm models: seconds of compute per second of video.
DEFAULT_SEC_PER_S = 11.0
IMAGE_LONG_SIDE = 1536  # the template resizes the start image so its longer side is 1536 before LTXVPreprocess


def video_settings(p: dict[str, Any]) -> dict[str, Any]:
    vs = {**DEFAULTS, **(p["settings"].get("video") or {})}
    vs["speakers"] = dict(vs.get("speakers") or {})
    vs["bg"] = {**BG_DEFAULTS, **(vs.get("bg") or {})}
    if vs["size"] not in SIZES:
        vs["size"] = DEFAULTS["size"]
    if vs["mode"] not in ("talking", "background"):
        vs["mode"] = "talking"
    return vs


def comfy_url() -> str:
    return str(settings.get_setting("video", {}).get("comfy_url") or "http://127.0.0.1:8188")


def portrait_of(vs: dict[str, Any], sid: str) -> Path | None:
    path = (vs["speakers"].get(sid) or {}).get("portrait")
    return Path(path) if path and Path(path).exists() else None


def speaker_prompt(spk: dict[str, Any], vs: dict[str, Any]) -> str:
    own = ((vs["speakers"].get(spk["id"]) or {}).get("prompt") or "").strip()
    if not own:
        who = "The person in the picture"
        own = (f"{who} talks directly to the camera on a podcast, natural head movement, expressive face and "
               "subtle hand gestures, static camera, medium close-up, photorealistic.")
    scene = (vs.get("scene") or "").strip()
    return f"{own}\n\nscene: {scene}" if scene else own


@dataclass
class Plan:
    shots: list[planner.Shot]
    chunks: list[planner.Chunk]
    duration_ms: int
    missing_portraits: list[str]  # speakers who talk but have no portrait (the camera stays on someone else)

    def summary(self, sec_per_s: float) -> dict[str, Any]:
        video_s = planner.total_frames(self.chunks) / FPS
        gen_s = sum(c.frames - 1 for c in self.chunks) / FPS
        return {"shots": len(self.shots), "chunks": len(self.chunks), "video_s": round(video_s, 2),
                "duration_ms": self.duration_ms, "estimated_s": round(gen_s * sec_per_s),
                "missing_portraits": self.missing_portraits}


def make_plan(pid: str, vs: dict[str, Any], range_ms: tuple[int, int] | None = None,
              duration_ms: int | None = None) -> Plan:
    lay, _ = projects.layout(pid)
    speakers = projects.list_speakers(pid)
    with_portrait = {s["id"] for s in speakers if portrait_of(vs, s["id"])}
    talking = {c.speaker_id for c in lay.clips if c.kind == "speech" and c.speaker_id}
    names = {s["id"]: s["name"] for s in speakers}
    missing = sorted(names[s] for s in talking - with_portrait if s in names)
    total = duration_ms if duration_ms is not None else (range_ms[1] - range_ms[0] if range_ms else lay.duration_ms)
    segs = planner.speech_segments(lay.clips, with_portrait, range_ms)
    fallback = next((s["id"] for s in speakers if s["id"] in with_portrait), None)
    shots = planner.plan_shots(segs, total, int(float(vs["min_shot_s"]) * 1000), fallback)
    chunks = planner.plan_chunks(shots, FPS, float(vs["max_chunk_s"]), vs["continuity"])
    return Plan(shots, chunks, total, missing)


# ---- media helpers ------------------------------------------------------------------------------


def prepare_image(src: Path, dst: Path, width: int, height: int) -> Path:
    """Centre-crop to the video's aspect, then scale so the longer side is 1536 (as the template does)."""
    if width >= height:
        tw, th = IMAGE_LONG_SIDE, round(IMAGE_LONG_SIDE * height / width / 2) * 2
    else:
        tw, th = round(IMAGE_LONG_SIDE * width / height / 2) * 2, IMAGE_LONG_SIDE
    ffmpeg.run(["-i", str(src), "-vf", f"scale={tw}:{th}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={tw}:{th},setsar=1", "-frames:v", "1", str(dst)])
    return dst


def slice_audio(master: Path, dst: Path, start_s: float, dur_s: float) -> Path:
    ffmpeg.run(["-ss", f"{start_s:.4f}", "-i", str(master), "-t", f"{dur_s:.4f}",
                "-af", f"apad=whole_dur={dur_s:.4f}", "-ar", "48000", "-ac", "2", str(dst)])
    return dst


def silent_audio(dst: Path, dur_s: float) -> Path:
    """Silence for LTX's audio input: the picture then moves freely instead of lip-syncing to anything."""
    ffmpeg.run(["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", f"{dur_s:.4f}", str(dst)])
    return dst


def file_hash(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def work_key(master_hash: str, plan: Plan, vs: dict[str, Any], prompts: dict[str, str], portraits: dict[str, str]) -> str:
    blob = json.dumps({"v": 1, "graph": [ltx.CHECKPOINT, ltx.DISTILLED_LORA, ltx.STAGE1_SIGMAS, ltx.STAGE2_SIGMAS],
                       "mix": master_hash, "size": vs["size"], "chunks": [c.to_dict() for c in plan.chunks],
                       "prompts": prompts, "portraits": portraits}, sort_keys=True)
    return hashlib.sha1(blob.encode()).hexdigest()[:12]


def concat(clips: list[Path], master: Path | None, out: Path, work: Path, frames: int) -> Path:
    """Join the clips without re-encoding and lay the mix underneath, padded/trimmed to exactly the picture's length
    (``-shortest`` cuts whole frames off the end when the mix is a fraction of a frame shorter)."""
    lst = work / "concat.txt"
    # absolute forward-slash paths (the concat demuxer treats backslashes as escapes); quotes escaped the shell way
    entries = (str(c.resolve().as_posix()).replace("'", "'\\''") for c in clips)
    lst.write_text("".join(f"file '{e}'\n" for e in entries), encoding="utf-8")
    tmp = out.with_name(f".tmp-{out.name}")
    length = f"{frames / FPS:.6f}"
    if master is None:  # picture only
        ffmpeg.run(["-f", "concat", "-safe", "0", "-i", lst.name, "-c:v", "copy", "-an", str(tmp)], cwd=work)
    else:
        ffmpeg.run(["-f", "concat", "-safe", "0", "-i", lst.name, "-i", str(master), "-map", "0:v:0", "-map", "1:a:0",
                    "-c:v", "copy", "-af", f"apad=whole_dur={length},atrim=0:{length}", "-c:a", "aac", "-b:a", "192k",
                    "-movflags", "+faststart", str(tmp)], cwd=work)
    tmp.replace(out)
    return out


# ---- render -------------------------------------------------------------------------------------


@dataclass
class RenderContext:
    data_dir: Path
    progress: Callable[[float, str], None]
    check: Callable[[], None]


@dataclass
class ChunkRun:
    """What a chunk needs: where its start image comes from (None = text only), its prompt, audio and label."""

    source: Callable[[planner.Chunk, dict[str, int]], Path | None]
    prompt: Callable[[planner.Chunk], str]
    audio: Callable[[planner.Chunk, Path], Path]
    label: Callable[[planner.Chunk], str]


def _fresh_work(rc: RenderContext, pid: str, cache: str, key: str) -> Path:
    root = projects.project_dir(rc.data_dir, pid, "video", cache)
    for old in root.iterdir():  # one cache per project and mode: a new plan replaces the old one
        if old.is_dir() and old.name != key:
            shutil.rmtree(old, ignore_errors=True)
    return projects.project_dir(rc.data_dir, pid, "video", cache, key)


def generate_chunks(c: ComfyClient, chunks: list[planner.Chunk], work: Path, key: str, size: tuple[int, int],
                    run: ChunkRun, rc: RenderContext, progress_span: float = 0.98) -> dict[str, Any]:
    """Generate (or reuse from ``work``) every chunk in order; each saves ``chunk_N.mp4`` and its hand-off frame."""
    width, height = size
    (work / "plan.json").write_text(json.dumps([ch.to_dict() for ch in chunks], indent=1), encoding="utf-8")
    last_of: dict[str, int] = {}
    done_before = 0
    samples: list[tuple[float, float]] = []  # (seconds of compute, seconds of video) per generated chunk
    total = len(chunks)
    for ch in chunks:
        rc.check()
        mp4, hand = work / f"chunk_{ch.index:05d}.mp4", work / f"chunk_{ch.index:05d}.png"
        if mp4.exists() and hand.exists():
            done_before += 1
            last_of[ch.speaker_id] = ch.index
            continue
        eta = ""
        if samples:
            rate = eta_rate(samples)
            eta = f" · about {_fmt_eta(rate * sum((x.frames - 1) / FPS for x in chunks[ch.index:]))} left"
        rc.progress(progress_span * ch.index / total, f"Video chunk {ch.index + 1} of {total}{run.label(ch)}{eta}")
        t0 = time.time()
        run_one(c, run.source(ch, last_of), run.audio(ch, work / ".audio.wav"), run.prompt(ch), (width, height),
                ch.frames, ch.keep, int(hashlib.sha1(f"{key}:{ch.index}".encode()).hexdigest()[:8], 16),
                f"podsmith/{key}/c{ch.index:05d}", mp4, hand, work, rc.check, label=f"Chunk {ch.index + 1}")
        last_of[ch.speaker_id] = ch.index
        samples.append((time.time() - t0, (ch.frames - 1) / FPS))
    for tmp in (work / ".start.png", work / ".audio.wav", work / ".blank.png"):
        tmp.unlink(missing_ok=True)
    remember_speed(samples)
    return {"chunks": total, "rendered": len(samples), "reused": done_before}


def job_rate(samples: list[tuple[float, float]]) -> float | None:
    """Seconds of compute per second of video in this job. The first item is left out when there are others: it
    carries ComfyUI's model load (measured: ~9 min right after ComfyUI starts, ~30 s after Podsmith's /free)."""
    use = samples[1:] if len(samples) > 1 else samples
    video_s = sum(v for _, v in use)
    return sum(c for c, _ in use) / video_s if video_s > 0 else None


def eta_rate(samples: list[tuple[float, float]]) -> float:
    """Rate for the time-left estimate during a job: the stored speed until a warm item has been measured."""
    rate = job_rate(samples) if len(samples) > 1 else None
    return rate if rate is not None else sec_per_s()


def remember_speed(samples: list[tuple[float, float]]) -> None:
    """Fold this job's speed into the stored estimate. Averaged with the previous value, and a job more than twice
    as slow counts as twice as slow, so one cold start (a single-segment job right after ComfyUI opened) can't make
    every later estimate several times too long."""
    rate = job_rate(samples)
    if rate is None:
        return
    vset = settings.get_setting("video", {})
    old = float(vset.get("sec_per_s") or 0)
    if old > 0:
        rate = 0.5 * old + 0.5 * min(rate, 2 * old)
    settings.put_settings({"video": {**vset, "sec_per_s": round(rate, 2)}})


def run_one(c: ComfyClient, src: Path | list[Path] | None, audio: Path | None, prompt: str, size: tuple[int, int],
            frames: int, keep: int, seed: int, prefix: str, mp4: Path, hand: Path, work: Path,
            check: Callable[[], None], label: str = "Chunk", skip: int = 0, sound: Path | None = None) -> None:
    """Generate one LTX clip in ComfyUI and save frames ``skip .. skip + keep - 1`` to ``mp4`` and frame
    ``skip + keep`` (the hand-off that seeds whatever comes next) to ``hand``.

    ``src`` is a start image (None = text only), or a list of 1 + 8k consecutive frames at the video size to continue
    from. ``audio`` is what the picture follows; None makes LTX generate the sound, saved to ``sound`` as FLAC (from
    generated frame 0, so it includes the ``skip`` frames)."""
    width, height = size
    text_only = src is None
    if isinstance(src, list):
        names = [c.upload(f, "podsmith_video_start.png" if k == 0 else f"podsmith_video_ctx_{k}.png")
                 for k, f in enumerate(src)]
    else:
        if src is None:  # text-to-video: the graph still loads an image, which the bypass ignores
            src = work / ".blank.png"
            ffmpeg.run(["-f", "lavfi", "-i", f"color=c=black:s={width}x{height}", "-frames:v", "1", str(src)])
        names = [c.upload(prepare_image(src, work / ".start.png", width, height), "podsmith_video_start.png")]
    spec = ltx.ChunkSpec(
        images=names, audio=c.upload(audio, "podsmith_video_audio.wav") if audio is not None else None,
        prompt=prompt, width=width, height=height, frames=frames, keep=keep, fps=FPS, seed=seed, prefix=prefix,
        text_only=text_only, skip=skip)
    hist = c.wait(c.queue(ltx.build(spec)), check=check)
    vids, lasts = outputs_of(hist, "save", "images"), outputs_of(hist, "savelast", "images")
    if not vids or not lasts:
        raise PodsmithError("COMFY_FAILED", f"ComfyUI finished but returned no video for {label.lower()}", 502)
    got = (vids[0].get("metadata") or {}).get("frame_count")
    if got is not None and int(got) != keep:
        raise PodsmithError("COMFY_FAILED", f"{label} has {got} frames, expected {keep}", 502)
    if audio is None and sound is not None:
        sounds = outputs_of(hist, "saveaudio", "audio")
        if not sounds:
            raise PodsmithError("COMFY_FAILED", f"ComfyUI finished but returned no sound for {label.lower()}", 502)
        c.download(sounds[0], sound.with_name(sound.name + ".tmp")).replace(sound)
    c.download(lasts[0], hand.with_name(hand.name + ".tmp")).replace(hand)
    c.download(vids[0], mp4.with_name(mp4.name + ".tmp")).replace(mp4)
    c.remove_output(vids[0])  # SaveVideo can only write to ComfyUI's output folder; don't leave every chunk there


def add_sound(mp4: Path, sound: Path, start_s: float, dur_s: float) -> None:
    """Put the part of ``sound`` that matches the clip (from ``start_s``) into the clip, so its player has sound."""
    tmp = mp4.with_name(f".snd-{mp4.name}")
    ffmpeg.run(["-i", str(mp4), "-i", str(sound), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
                "-af", f"atrim=start={start_s:.6f},asetpts=PTS-STARTPTS,apad=whole_dur={dur_s:.6f},atrim=0:{dur_s:.6f}",
                "-c:a", "aac", "-b:a", "192k", str(tmp)])
    tmp.replace(mp4)


def render(pid: str, master: Path, out: Path, vs: dict[str, Any], rc: RenderContext,
           range_ms: tuple[int, int] | None = None, client: ComfyClient | None = None) -> dict[str, Any]:
    """Talking heads: a lip-synced shot of whoever is speaking, over the episode mix."""
    width, height, _ = SIZES[vs["size"]]
    duration_ms = int(round(ffmpeg.duration_s(master) * 1000))
    plan = make_plan(pid, vs, range_ms, duration_ms)
    if not plan.chunks:
        raise PodsmithError("NO_PORTRAITS", "Add a portrait for at least one speaker in the Video tab", 400)
    speakers = {s["id"]: s for s in projects.list_speakers(pid)}
    prompts = {sid: speaker_prompt(speakers[sid], vs) for sid in {c.speaker_id for c in plan.chunks}}
    portraits = {sid: file_hash(p) for sid in prompts if (p := portrait_of(vs, sid))}
    key = work_key(file_hash(master), plan, vs, prompts, portraits)
    work = _fresh_work(rc, pid, "work", key)

    def source(ch: planner.Chunk, last_of: dict[str, int]) -> Path | None:
        if ch.start_from == "previous":
            return work / f"chunk_{ch.index - 1:05d}.png"
        if ch.start_from == "speaker" and ch.speaker_id in last_of:
            return work / f"chunk_{last_of[ch.speaker_id]:05d}.png"
        return portrait_of(vs, ch.speaker_id)

    run = ChunkRun(source=source, prompt=lambda ch: prompts[ch.speaker_id],
                   audio=lambda ch, dst: slice_audio(master, dst, ch.start_frame / FPS, (ch.frames - 1) / FPS),
                   label=lambda ch: f" ({speakers[ch.speaker_id]['name']})")
    c = client or ComfyClient(comfy_url())
    c.system_stats()  # fail fast with a clear message if ComfyUI isn't running
    try:
        res = generate_chunks(c, plan.chunks, work, key, (width, height), run, rc)
        rc.progress(0.98, "Joining the clips and adding the episode audio…")
        concat([work / f"chunk_{ch.index:05d}.mp4" for ch in plan.chunks], master, out, work,
               planner.total_frames(plan.chunks))
    finally:
        c.free()
        if client is None:
            c.close()
    return {**res, **plan.summary(sec_per_s())}


# ---- background video (advanced audiogram) ------------------------------------------------------

LOOP_XFADE_S = 1.0
DEFAULT_BG_PROMPT = ("Slow, calm cinematic footage of a cosy podcast studio at night: warm lamps, bookshelves, a studio "
                     "microphone on a desk, soft bokeh lights, gentle camera drift, no people, no text.")


def background_plan(vs: dict[str, Any], duration_ms: int) -> list[planner.Chunk]:
    """One continuous text-to-video shot: the whole episode, or a clip (plus the crossfade) that loops."""
    loop_s = float(vs["bg"]["loop_s"])
    length = duration_ms if loop_s <= 0 else min(duration_ms, int((loop_s + LOOP_XFADE_S) * 1000))
    return planner.plan_chunks([planner.Shot("bg", 0, length)], FPS, float(vs["max_chunk_s"]), "portrait")


def background_image(vs: dict[str, Any]) -> Path | None:
    path = vs["bg"].get("image")
    return Path(path) if path and Path(path).exists() else None


def background_prompt(vs: dict[str, Any]) -> str:
    return (vs["bg"].get("prompt") or "").strip() or DEFAULT_BG_PROMPT


def background_summary(vs: dict[str, Any], duration_ms: int) -> dict[str, Any]:
    chunks = background_plan(vs, duration_ms)
    gen_s = sum(ch.frames - 1 for ch in chunks) / FPS
    return {"shots": 1, "chunks": len(chunks), "video_s": round(duration_ms / 1000, 2), "duration_ms": duration_ms,
            "footage_s": round(planner.total_frames(chunks) / FPS, 2), "estimated_s": round(gen_s * sec_per_s()),
            "missing_portraits": []}


def make_loop(src: Path, dst: Path, work: Path) -> Path:
    """Blend the clip's tail into its head so it loops without a jump (the result is ``LOOP_XFADE_S`` shorter)."""
    dur = ffmpeg.duration_s(src)
    if dur < 3 * LOOP_XFADE_S:
        shutil.copy2(src, dst)
        return dst
    x = LOOP_XFADE_S
    ffmpeg.run(["-i", str(src), "-filter_complex",
                f"[0:v]split[a][b];[a]trim=start={x},setpts=PTS-STARTPTS[main];[b]trim=0:{x},setpts=PTS-STARTPTS[head];"
                f"[main][head]xfade=transition=fade:duration={x}:offset={dur - 2 * x:.4f},format=yuv420p[v]",
                "-map", "[v]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-an", str(dst)], cwd=work)
    return dst


def render_background(pid: str, master: Path, out: Path, vs: dict[str, Any], rc: RenderContext, words: list[Any],
                      title: str, client: ComfyClient | None = None) -> dict[str, Any]:
    """Advanced audiogram: LTX text-to-video footage behind optional captions, speaker names, waveform and title."""
    from ..audio.audiogram import render_audiogram

    width, height, _ = SIZES[vs["size"]]
    bg = vs["bg"]
    duration_ms = int(round(ffmpeg.duration_s(master) * 1000))
    chunks = background_plan(vs, duration_ms)
    prompt = background_prompt(vs)
    image = background_image(vs)
    blob = json.dumps({"v": 1, "mode": "bg", "graph": [ltx.CHECKPOINT, ltx.STAGE1_SIGMAS, ltx.STAGE2_SIGMAS],
                       "size": vs["size"], "chunks": [c.to_dict() for c in chunks], "prompt": prompt,
                       "image": file_hash(image) if image else None}, sort_keys=True)
    key = hashlib.sha1(blob.encode()).hexdigest()[:12]
    work = _fresh_work(rc, pid, "work-bg", key)

    def silence(ch: planner.Chunk, dst: Path) -> Path:
        return silent_audio(dst, (ch.frames - 1) / FPS)

    def source(ch: planner.Chunk, _last: dict[str, int]) -> Path | None:
        return work / f"chunk_{ch.index - 1:05d}.png" if ch.index else image

    run = ChunkRun(source=source, prompt=lambda ch: prompt, audio=silence, label=lambda ch: " (background)")
    c = client or ComfyClient(comfy_url())
    c.system_stats()
    try:
        res = generate_chunks(c, chunks, work, key, (width, height), run, rc, progress_span=0.9)
    finally:
        c.free()
        if client is None:
            c.close()
    rc.progress(0.9, "Joining the background clips…")
    footage = work / "footage.mp4"
    concat([work / f"chunk_{ch.index:05d}.mp4" for ch in chunks], None, footage, work, planner.total_frames(chunks))
    # loop only a deliberately short clip; whole-episode footage can be up to half a frame short from rounding
    looping = float(bg["loop_s"]) > 0 and planner.total_frames(chunks) < round(duration_ms * FPS / 1000)
    if looping:
        footage = make_loop(footage, work / "footage-loop.mp4", work)
    rc.progress(0.93, "Adding captions and the episode audio…")
    aspect = "16x9" if width > height else "9x16" if height > width else "1x1"
    render_audiogram(master, out, words, title=title, aspect=aspect, accent=bg.get("accent") or "#f5a524",
                     background_video=footage, loop_video=looping, captions=bool(bg["subtitles"]),
                     speakers=bool(bg["speakers"]), waveform=bool(bg["waveform"]), show_title=bool(bg["title"]))
    return {**res, **background_summary(vs, duration_ms), "looping": looping}


def sec_per_s() -> float:
    return float(settings.get_setting("video", {}).get("sec_per_s") or DEFAULT_SEC_PER_S)


def _fmt_eta(seconds: float) -> str:
    m = int(seconds // 60)
    return f"{m // 60} h {m % 60} min" if m >= 60 else f"{max(1, m)} min"
