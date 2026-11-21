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
DEFAULTS: dict[str, Any] = {"size": "1280x704", "max_chunk_s": 9.0, "min_shot_s": 2.0, "continuity": "speaker",
                            "scene": "", "speakers": {}}
# Measured on an RTX 4080 SUPER (16 GB), 1280x704, warm models: seconds of compute per second of video.
DEFAULT_SEC_PER_S = 11.0
IMAGE_LONG_SIDE = 1536  # the template resizes the start image so its longer side is 1536 before LTXVPreprocess


def video_settings(p: dict[str, Any]) -> dict[str, Any]:
    vs = {**DEFAULTS, **(p["settings"].get("video") or {})}
    vs["speakers"] = dict(vs.get("speakers") or {})
    if vs["size"] not in SIZES:
        vs["size"] = DEFAULTS["size"]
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


def concat(clips: list[Path], master: Path, out: Path, work: Path, frames: int) -> Path:
    """Join the clips without re-encoding and lay the mix underneath, padded/trimmed to exactly the picture's length
    (``-shortest`` cuts whole frames off the end when the mix is a fraction of a frame shorter)."""
    lst = work / "concat.txt"
    lst.write_text("".join(f"file '{c.name}'\n" for c in clips), encoding="utf-8")
    tmp = out.with_name(f".tmp-{out.name}")
    length = f"{frames / FPS:.6f}"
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


def render(pid: str, master: Path, out: Path, vs: dict[str, Any], rc: RenderContext,
           range_ms: tuple[int, int] | None = None, client: ComfyClient | None = None) -> dict[str, Any]:
    width, height, _ = SIZES[vs["size"]]
    duration_ms = int(round(ffmpeg.duration_s(master) * 1000))
    plan = make_plan(pid, vs, range_ms, duration_ms)
    if not plan.chunks:
        raise PodsmithError("NO_PORTRAITS", "Add a portrait for at least one speaker in the Video tab", 400)
    speakers = {s["id"]: s for s in projects.list_speakers(pid)}
    prompts = {sid: speaker_prompt(speakers[sid], vs) for sid in {c.speaker_id for c in plan.chunks}}
    portraits = {sid: file_hash(p) for sid in prompts if (p := portrait_of(vs, sid))}
    key = work_key(file_hash(master), plan, vs, prompts, portraits)
    root = projects.project_dir(rc.data_dir, pid, "video", "work")
    for old in root.iterdir():  # one cache per project: a new plan replaces the old one
        if old.is_dir() and old.name != key:
            shutil.rmtree(old, ignore_errors=True)
    work = projects.project_dir(rc.data_dir, pid, "video", "work", key)
    (work / "plan.json").write_text(json.dumps([c.to_dict() for c in plan.chunks], indent=1), encoding="utf-8")

    c = client or ComfyClient(comfy_url())
    c.system_stats()  # fail fast with a clear message if ComfyUI isn't running
    last_of_speaker: dict[str, int] = {}
    done_before = 0
    timings: list[float] = []
    rendered_s = 0.0  # seconds of video generated in this run (for the time-left estimate)
    total = len(plan.chunks)
    try:
        for ch in plan.chunks:
            rc.check()
            mp4, hand = work / f"chunk_{ch.index:05d}.mp4", work / f"chunk_{ch.index:05d}.png"
            if mp4.exists() and hand.exists():
                done_before += 1
                last_of_speaker[ch.speaker_id] = ch.index
                continue
            if ch.start_from == "previous":
                src = work / f"chunk_{ch.index - 1:05d}.png"
            elif ch.start_from == "speaker" and ch.speaker_id in last_of_speaker:
                src = work / f"chunk_{last_of_speaker[ch.speaker_id]:05d}.png"
            else:
                src = portrait_of(vs, ch.speaker_id)  # type: ignore[assignment]
            eta = ""
            if timings:
                rate = sum(timings) / max(1e-6, rendered_s)
                left = rate * sum((x.frames - 1) / FPS for x in plan.chunks[ch.index:])
                eta = f" · about {_fmt_eta(left)} left"
            rc.progress(ch.index / total, f"Video chunk {ch.index + 1} of {total} ({speakers[ch.speaker_id]['name']}){eta}")
            t0 = time.time()
            start_png = prepare_image(src, work / ".start.png", width, height)
            audio = slice_audio(master, work / ".audio.wav", ch.start_frame / FPS, (ch.frames - 1) / FPS)
            spec = ltx.ChunkSpec(
                image=c.upload(start_png, "podsmith_video_start.png"),
                audio=c.upload(audio, "podsmith_video_audio.wav"),
                prompt=prompts[ch.speaker_id], width=width, height=height, frames=ch.frames, keep=ch.keep, fps=FPS,
                seed=int(hashlib.sha1(f"{key}:{ch.index}".encode()).hexdigest()[:8], 16),
                prefix=f"podsmith/{key}/c{ch.index:05d}")
            hist = c.wait(c.queue(ltx.build(spec)), check=rc.check)
            vids, lasts = outputs_of(hist, "save", "gifs"), outputs_of(hist, "savelast", "images")
            if not vids or not lasts:
                raise PodsmithError("COMFY_FAILED", "ComfyUI finished but returned no video for this chunk", 502)
            got = (vids[0].get("metadata") or {}).get("frame_count")
            if got is not None and int(got) != ch.keep:
                raise PodsmithError("COMFY_FAILED", f"Chunk {ch.index + 1} has {got} frames, expected {ch.keep}", 502)
            c.download(lasts[0], hand.with_name(hand.name + ".tmp")).replace(hand)
            c.download(vids[0], mp4.with_name(mp4.name + ".tmp")).replace(mp4)
            last_of_speaker[ch.speaker_id] = ch.index
            timings.append(time.time() - t0)
            rendered_s += (ch.frames - 1) / FPS
        rc.progress(0.98, "Joining the clips and adding the episode audio…")
        concat([work / f"chunk_{ch.index:05d}.mp4" for ch in plan.chunks], master, out, work,
               planner.total_frames(plan.chunks))
    finally:
        c.free()
        for tmp in (work / ".start.png", work / ".audio.wav"):
            tmp.unlink(missing_ok=True)
        if client is None:
            c.close()
    if timings and rendered_s > 0:  # remember the measured speed for the next estimate
        vset = settings.get_setting("video", {})
        settings.put_settings({"video": {**vset, "sec_per_s": round(sum(timings) / rendered_s, 2)}})
    return {"chunks": total, "rendered": len(timings), "reused": done_before, **plan.summary(sec_per_s())}


def sec_per_s() -> float:
    return float(settings.get_setting("video", {}).get("sec_per_s") or DEFAULT_SEC_PER_S)


def _fmt_eta(seconds: float) -> str:
    m = int(seconds // 60)
    return f"{m // 60} h {m % 60} min" if m >= 60 else f"{max(1, m)} min"
