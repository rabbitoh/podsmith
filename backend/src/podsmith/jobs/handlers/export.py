"""export job: mixdown + encode + chapters + stems + subtitles + transcript (+ audiogram)."""

from __future__ import annotations

import shutil
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ... import files, projects
from ...audio import captions as cap
from ...audio import export as enc
from ...audio.mixer import mix_project
from ...db import database
from ...db import seed as settings
from ...db.database import dumps, now_iso
from ...errors import PodsmithError
from ...script import importers
from ...util.ids import new_id
from ...util.paths import safe_filename
from ..scheduler import JobContext, handler


def caption_words(pid: str, range_ms: tuple[int, int] | None = None, include_backchannels: bool = False) -> list[cap.TimedWord]:
    lay, lines = projects.layout(pid)
    by_id = {ln["id"]: ln for ln in lines}
    speakers = {s["id"]: s["name"] for s in projects.list_speakers(pid)}
    words: list[cap.TimedWord] = []
    scene_words = _scene_word_timings(lay)
    for c in lay.clips:
        if c.kind == "backchannel" and not include_backchannels:
            continue
        ln = by_id[c.line_id]
        wt = None
        trim = 0
        if c.scene_id:
            wt = scene_words.get(c.line_id)  # relative to the line's start inside the scene
        elif ln.get("take"):
            raw = projects.get_take(ln["take"]["id"]) or {}
            wt = raw.get("word_timings")
            trim = int(raw.get("trim_start_ms") or 0)
        words += cap.words_for_clip(ln["text"], c.start_ms, c.end_ms, wt, trim, speakers.get(c.speaker_id or ""))
    words.sort(key=lambda w: w.start_ms)
    if range_ms:
        a, b = range_ms
        words = [cap.TimedWord(w.word, w.start_ms - a, w.end_ms - a, w.speaker) for w in words if a <= w.start_ms < b]
    return words


def _scene_word_timings(lay: Any) -> dict[str, list[dict[str, Any]]]:
    from ... import scenes

    out: dict[str, list[dict[str, Any]]] = {}
    for sc in getattr(lay, "scenes", []):
        for seg in scenes.get(sc.scene_id).get("segments") or []:
            if seg.get("words"):
                out[seg["line_id"]] = seg["words"]
    return out


def transcript_entries(pid: str) -> list[dict[str, Any]]:
    lay, lines = projects.layout(pid)
    starts = {c.line_id: c.start_ms for c in lay.clips}
    chap_starts = {c.line_id: c.start_ms for c in lay.chapters}
    speakers = {s["id"]: s["name"] for s in projects.list_speakers(pid)}
    out = []
    for ln in lines:
        if ln["kind"] == "chapter":
            out.append({"kind": "chapter", "text": ln["text"], "start_ms": chap_starts.get(ln["id"], 0)})
        elif ln["kind"] == "speech":
            out.append({"kind": "speech", "speaker": speakers.get(ln["speaker_id"] or "", "Narrator"),
                        "text": cap_text(ln["text"]), "start_ms": starts.get(ln["id"], 0)})
    return out


MIN_RANGE_MS = 1000


def clip_range(raw: Any, duration_ms: int) -> tuple[int, int]:
    """Validate an export range [start, end] in ms against the episode length (clamping the end)."""
    try:
        start, end = (int(raw[0]), int(raw[1]))
    except (TypeError, ValueError, IndexError) as e:
        raise PodsmithError("BAD_RANGE", "The export range must be a start and an end time", 400) from e
    start, end = max(0, start), min(end, duration_ms)
    if end - start < MIN_RANGE_MS:
        raise PodsmithError("BAD_RANGE", "The export range must be at least 1 second and inside the episode", 400)
    return start, end


def job_stamp(job: dict[str, Any]) -> str:
    """Local-time folder stamp from the job's creation time, so a resumed job reuses the same folder."""
    try:
        created = datetime.strptime(str(job["created_at"]), "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)
    except (KeyError, ValueError):
        return time.strftime("%Y%m%d-%H%M%S")
    return created.astimezone().strftime("%Y%m%d-%H%M%S")


def clear_dir(path: Path) -> None:
    for child in path.iterdir():
        if child.is_dir():
            shutil.rmtree(child, ignore_errors=True)
        else:
            child.unlink(missing_ok=True)


def cap_text(text: str) -> str:
    from ...audio.qa import spoken_text

    return spoken_text(text)


@handler("export")
def export(ctx: JobContext) -> dict[str, Any]:
    s = ctx.services
    pid = ctx.payload["project_id"]
    p = projects.get_project(pid)
    presets = settings.get_setting("export_presets", {})
    opts: dict[str, Any] = {**(presets.get(ctx.payload.get("preset") or "", {})), **(ctx.payload.get("options") or {})}
    base = safe_filename(opts.get("filename") or p["name"], "episode")
    out_dir = projects.project_dir(s.cfg.data_dir, pid, "exports", f"{job_stamp(ctx.job)}-{base}-{ctx.id[-6:]}")
    clear_dir(out_dir)  # a job resumed after a crash starts its own folder over instead of leaving a partial one
    range_ms = clip_range(opts.get("range_ms"), projects.layout(pid)[0].duration_ms) if opts.get("range_ms") else None
    meta = {"title": p["name"], "show": p["settings"].get("show_name"), "artist": p["settings"].get("author"),
            "episode": p["settings"].get("episode_number"), "year": time.strftime("%Y"),
            **(opts.get("metadata") or {})}
    outputs: list[dict[str, Any]] = []

    need_audio = bool(opts.get("formats")) or opts.get("stems") or opts.get("audiogram")
    master = out_dir / ".master.wav"
    report: dict[str, Any] = {}
    if need_audio:
        res = mix_project(pid, s.cfg.data_dir, master, opts.get("mastering"),
                          progress=lambda f, m: ctx.progress(f * 0.7, m), want_stems=bool(opts.get("stems")),
                          mono=opts.get("mono"), range_ms=range_ms, check=ctx.check_cancelled)  # type: ignore[arg-type]
        report = res.report()
        for name, path in res.stems.items():
            outputs.append({"kind": "stem", "label": f"Stem — {name}", "path": str(path)})

    lay, _ = projects.layout(pid)
    chapters = [{"title": c.title, "start_ms": c.start_ms} for c in lay.chapters]
    if range_ms:
        chapters = [{"title": c["title"], "start_ms": c["start_ms"] - range_ms[0]} for c in chapters
                    if range_ms[0] <= c["start_ms"] < range_ms[1]]
    chap_file = None
    total_ms = report.get("duration_ms") or lay.duration_ms
    if opts.get("chapters") and chapters:
        chap_file = out_dir / ".chapters.txt"
        chap_file.write_text(cap.chapters_ffmetadata(chapters, total_ms, meta.get("title")), encoding="utf-8")
        cj = out_dir / f"{base}.chapters.json"
        cj.write_text(cap.chapters_json(chapters), encoding="utf-8")
        outputs.append({"kind": "chapters", "label": "Chapters (JSON)", "path": str(cj)})
    cover: Path | None = None
    with database.connect() as conn:
        raw_project = conn.execute("SELECT cover_path FROM projects WHERE id=?", (pid,)).fetchone()
    if raw_project and raw_project["cover_path"]:
        cover = Path(raw_project["cover_path"])

    fmts = opts.get("formats") or []
    for i, fmt in enumerate(fmts):
        ctx.check_cancelled()
        ctx.progress(0.7 + 0.15 * i / max(1, len(fmts)), f"Encoding {fmt.upper()}…")
        out = out_dir / f"{base}.{fmt}"
        enc.encode(master, out, fmt, mp3_kbps=int(opts.get("mp3_kbps", 192)), mono=bool(opts.get("mono")),
                   meta=meta, chapters_file=chap_file, cover=cover)
        outputs.append({"kind": "audio", "label": fmt.upper(), "path": str(out)})

    if opts.get("subtitles"):
        ctx.progress(0.88, "Subtitles…")
        words = caption_words(pid, range_ms)  # type: ignore[arg-type]
        cues = cap.build_cues(words, bool(opts.get("speaker_labels")))
        for fmt in opts["subtitles"]:
            path = out_dir / f"{base}.{fmt}"
            path.write_text(cap.to_srt(cues) if fmt == "srt" else cap.to_vtt(cues), encoding="utf-8")
            outputs.append({"kind": "subtitles", "label": fmt.upper(), "path": str(path)})
    if opts.get("transcript"):
        entries = transcript_entries(pid)
        for fmt in opts["transcript"]:
            path = out_dir / f"{base}.transcript.{fmt}"
            if fmt == "docx":
                text = cap.transcript_text(entries, timestamps=bool(opts.get("timestamps")))
                path.write_bytes(importers.to_docx(text, p["name"]))
            else:
                path.write_text(cap.transcript_text(entries, bool(opts.get("timestamps")), markdown=fmt == "md"),
                                encoding="utf-8")
            outputs.append({"kind": "transcript", "label": f"Transcript ({fmt.upper()})", "path": str(path)})
    if opts.get("audiogram"):
        ctx.progress(0.92, "Rendering audiogram video…")
        from ...audio.audiogram import render_audiogram

        ag = opts["audiogram"] if isinstance(opts["audiogram"], dict) else {}
        words = caption_words(pid, range_ms)  # type: ignore[arg-type]
        video = out_dir / f"{base}.{ag.get('aspect', '9x16')}.mp4"
        render_audiogram(master, video, words, title=meta.get("title") or p["name"], aspect=ag.get("aspect", "9x16"),
                         background=ag.get("background", "#0e1014"), accent=ag.get("accent", "#f5a524"),
                         image=ag.get("image"))
        outputs.append({"kind": "video", "label": f"Audiogram ({ag.get('aspect', '9x16')})", "path": str(video)})

    for tmp in (master, chap_file):
        if tmp is not None:
            Path(tmp).unlink(missing_ok=True)
    if opts.get("dest_dir"):
        dest = Path(opts["dest_dir"])
        dest.mkdir(parents=True, exist_ok=True)
        for o in outputs:
            shutil.copy2(o["path"], dest / Path(o["path"]).name)
    for o in outputs:
        o["url"] = files.url_for(o["path"])
        o["filename"] = Path(o["path"]).name
    with database.transaction() as conn:
        conn.execute("INSERT INTO exports(id, project_id, preset_json, outputs_json, created_at) VALUES (?,?,?,?,?)",
                     (new_id(), pid, dumps(opts), dumps(outputs), now_iso()))
    ctx.progress(1.0, "Export complete")
    return {"outputs": outputs, "folder": str(out_dir), "report": report}
