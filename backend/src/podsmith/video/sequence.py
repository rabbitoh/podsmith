"""Video sequences: build a video from a start image, one prompted segment at a time, then stitch them together.

Segment 1 starts from the sequence's image (or from its prompt alone when there is no image); every later segment
starts from the previous segment's hand-off frame. Each segment generates ``keep + 1`` frames (8k + 1, as LTX needs)
and keeps the first ``keep``; the extra last frame is not in the clip but becomes the next segment's first frame,
so the joins neither repeat nor skip a frame and the clips are stream-copied together without re-encoding.

A segment's *input hash* covers its prompt (with the sequence style), length, seed, the video size and the hash of
its start frame. The selected take records the hash it was made from, so regenerating segment N (which changes its
last frame) shows N+1 onward as out of date instead of silently leaving a jump at the join. Every take is kept, so
an earlier one can be picked again; a render whose input matches an existing take reuses it.

Data lives in ``<data_dir>/sequences/<id>/``: ``image.png``, ``soundtrack.*``, ``segments/<seg>/take-<id>.{mp4,png}``
and ``exports/``.
"""

from __future__ import annotations

import hashlib
import json
import random
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .. import files
from ..audio import ffmpeg
from ..db import database
from ..db.database import dumps, now_iso, row_to_dict
from ..errors import PodsmithError, not_found
from ..util.ids import new_id
from ..util.paths import safe_filename
from . import ltx, render
from .comfy import ComfyClient

FPS = render.FPS
DEFAULTS: dict[str, Any] = {"size": "1280x704", "style": ""}
DEFAULT_DURATION_S = 5.0
MIN_S, MAX_S = 1.0, 20.0
SEED_MAX = 2**31 - 1

_rendering: dict[str, str] = {}  # sequence id -> segment being generated right now (one backend process)
_rendering_lock = threading.Lock()


def keep_frames(duration_s: float) -> int:
    """Frames a segment contributes: a multiple of 8 (so it generates 8k + 1) close to the requested length."""
    d = min(MAX_S, max(MIN_S, float(duration_s)))
    return max(8, round(d * FPS / 8) * 8)


def root(data_dir: Path, sid: str, *parts: str) -> Path:
    p = data_dir / "sequences" / sid
    for part in parts:
        p = p / part
    p.mkdir(parents=True, exist_ok=True)
    return p


# ---- data access ------------------------------------------------------------------------------------------------


def _seq(row: Any) -> dict[str, Any]:
    d = row_to_dict(row)
    assert d is not None
    d["settings"] = {**DEFAULTS, **(d.get("settings") or {})}
    if d["settings"]["size"] not in render.SIZES:
        d["settings"]["size"] = DEFAULTS["size"]
    return d


def get(sid: str) -> dict[str, Any]:
    with database.connect() as conn:
        row = conn.execute("SELECT * FROM sequences WHERE id=?", (sid,)).fetchone()
    if row is None:
        raise not_found("sequence", sid)
    return _seq(row)


def list_all() -> list[dict[str, Any]]:
    with database.connect() as conn:
        rows = conn.execute("SELECT * FROM sequences ORDER BY updated_at DESC").fetchall()
        counts = {r["sequence_id"]: (r["n"], r["made"]) for r in conn.execute(
            "SELECT sequence_id, COUNT(*) AS n, SUM(CASE WHEN clip_path IS NOT NULL THEN 1 ELSE 0 END) AS made "
            "FROM sequence_segments GROUP BY sequence_id").fetchall()}
    out = []
    for r in rows:
        s = _seq(r)
        n, made = counts.get(s["id"], (0, 0))
        out.append({"id": s["id"], "name": s["name"], "updated_at": s["updated_at"], "created_at": s["created_at"],
                    "segments": n, "generated": made or 0, "size": s["settings"]["size"],
                    "image_url": _url(s.get("image_path"))})
    return out


def create(name: str) -> dict[str, Any]:
    sid, now = new_id(), now_iso()
    with database.transaction() as conn:
        conn.execute("INSERT INTO sequences(id, name, settings_json, created_at, updated_at) VALUES (?,?,?,?,?)",
                     (sid, name.strip() or "Untitled video", dumps(DEFAULTS), now, now))
    add_segment(sid)
    return get(sid)


def update(sid: str, patch: dict[str, Any]) -> dict[str, Any]:
    s = get(sid)
    settings = dict(s["settings"])
    if "size" in patch:
        if patch["size"] not in render.SIZES:
            raise PodsmithError("VALIDATION_ERROR", "Unknown video size", 422)
        settings["size"] = patch["size"]
    if "style" in patch:
        settings["style"] = str(patch["style"] or "")
    name = str(patch["name"]).strip() or s["name"] if "name" in patch else s["name"]
    with database.transaction() as conn:
        conn.execute("UPDATE sequences SET name=?, settings_json=?, updated_at=? WHERE id=?",
                     (name, dumps(settings), now_iso(), sid))
    return get(sid)


def touch(sid: str) -> None:
    with database.transaction() as conn:
        conn.execute("UPDATE sequences SET updated_at=? WHERE id=?", (now_iso(), sid))


def set_file(sid: str, kind: str, path: Path | None) -> None:
    """Set or clear the start image (``image``) or the soundtrack."""
    s = get(sid)
    old = s.get(f"{kind}_path")
    if old and (path is None or Path(old) != path):
        Path(old).unlink(missing_ok=True)
    with database.transaction() as conn:
        if kind == "image":
            conn.execute("UPDATE sequences SET image_path=?, image_hash=?, updated_at=? WHERE id=?",
                         (str(path) if path else None, render.file_hash(path) if path else None, now_iso(), sid))
        else:
            conn.execute("UPDATE sequences SET soundtrack_path=?, updated_at=? WHERE id=?",
                         (str(path) if path else None, now_iso(), sid))


def delete(sid: str, data_dir: Path) -> None:
    get(sid)
    with database.transaction() as conn:
        conn.execute("DELETE FROM sequence_segments WHERE sequence_id=?", (sid,))
        conn.execute("DELETE FROM sequences WHERE id=?", (sid,))
    shutil.rmtree(data_dir / "sequences" / sid, ignore_errors=True)


def segments(sid: str) -> list[dict[str, Any]]:
    with database.connect() as conn:
        rows = conn.execute("SELECT * FROM sequence_segments WHERE sequence_id=? ORDER BY sort", (sid,)).fetchall()
    return [row_to_dict(r) for r in rows]  # type: ignore[misc]


def get_segment(seg_id: str) -> dict[str, Any]:
    with database.connect() as conn:
        row = conn.execute("SELECT * FROM sequence_segments WHERE id=?", (seg_id,)).fetchone()
    d = row_to_dict(row)
    if d is None:
        raise not_found("segment", seg_id)
    return d


def add_segment(sid: str, after_id: str | None = None, prompt: str = "", duration_s: float | None = None) -> str:
    segs = segments(sid)
    if after_id and not any(s["id"] == after_id for s in segs):
        raise not_found("segment", after_id)
    idx = next((i for i, s in enumerate(segs) if s["id"] == after_id), len(segs) - 1)  # default: append
    prev = segs[idx] if segs else None
    nxt = segs[idx + 1] if idx + 1 < len(segs) else None
    sort = ((prev["sort"] + nxt["sort"]) / 2 if nxt else prev["sort"] + 1024.0) if prev else 1024.0
    dur = duration_s if duration_s is not None else (prev["duration_s"] if prev else DEFAULT_DURATION_S)
    seg_id, now = new_id(), now_iso()
    with database.transaction() as conn:
        conn.execute("INSERT INTO sequence_segments(id, sequence_id, sort, prompt, duration_s, seed, created_at, "
                     "updated_at) VALUES (?,?,?,?,?,?,?,?)",
                     (seg_id, sid, sort, prompt, min(MAX_S, max(MIN_S, float(dur))), random.randint(1, SEED_MAX), now,
                      now))
    touch(sid)
    return seg_id


def update_segment(seg_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    seg = get_segment(seg_id)
    vals: dict[str, Any] = {}
    if "prompt" in patch:
        vals["prompt"] = str(patch["prompt"] or "")
    if "duration_s" in patch:
        vals["duration_s"] = min(MAX_S, max(MIN_S, float(patch["duration_s"])))
    if "seed" in patch:
        vals["seed"] = int(patch["seed"]) % (SEED_MAX + 1)
    if patch.get("new_seed"):
        vals["seed"] = random.randint(1, SEED_MAX)
    if vals:
        sets = ", ".join(f"{k}=?" for k in vals)
        with database.transaction() as conn:
            conn.execute(f"UPDATE sequence_segments SET {sets}, updated_at=? WHERE id=?",
                         (*vals.values(), now_iso(), seg_id))
        touch(seg["sequence_id"])
    return get_segment(seg_id)


def delete_segment(seg_id: str) -> None:
    seg = get_segment(seg_id)
    with database.transaction() as conn:
        conn.execute("DELETE FROM sequence_segments WHERE id=?", (seg_id,))
    for t in seg.get("takes") or []:
        for k in ("clip", "last"):
            Path(t[k]).unlink(missing_ok=True)
    touch(seg["sequence_id"])


def select_take(seg_id: str, take_id: str) -> None:
    seg = get_segment(seg_id)
    take = next((t for t in seg.get("takes") or [] if t["id"] == take_id), None)
    if take is None:
        raise not_found("take", take_id)
    with database.transaction() as conn:
        conn.execute("UPDATE sequence_segments SET take_id=?, clip_path=?, last_path=?, last_hash=?, made_hash=?, "
                     "seed=?, error=NULL, updated_at=? WHERE id=?",
                     (take["id"], take["clip"], take["last"], take["last_hash"], take["made_hash"], take["seed"],
                      now_iso(), seg_id))
    touch(seg["sequence_id"])


def _add_take(seg_id: str, take: dict[str, Any]) -> bool:
    """Append a take and select it; False (and the files removed) if the segment was deleted meanwhile."""
    with database.transaction() as conn:
        row = conn.execute("SELECT takes_json FROM sequence_segments WHERE id=?", (seg_id,)).fetchone()
        if row is None:
            Path(take["clip"]).unlink(missing_ok=True)
            Path(take["last"]).unlink(missing_ok=True)
            return False
        takes = [*json.loads(row["takes_json"] or "[]"), take]
        conn.execute("UPDATE sequence_segments SET takes_json=? WHERE id=?", (dumps(takes), seg_id))
    select_take(seg_id, take["id"])
    return True


def set_error(seg_id: str, message: str | None) -> None:
    with database.transaction() as conn:
        conn.execute("UPDATE sequence_segments SET error=? WHERE id=?", (message, seg_id))


# ---- the chain --------------------------------------------------------------------------------------------------


def full_prompt(seq: dict[str, Any], seg: dict[str, Any]) -> str:
    style = (seq["settings"].get("style") or "").strip()
    own = (seg.get("prompt") or "").strip()
    return f"{own}\n\n{style}" if style and own else own or style


def input_hash(seq: dict[str, Any], seg: dict[str, Any], start_hash: str | None) -> str:
    blob = json.dumps({"v": 1, "graph": [ltx.CHECKPOINT, ltx.DISTILLED_LORA, ltx.STAGE1_SIGMAS, ltx.STAGE2_SIGMAS],
                       "size": seq["settings"]["size"], "prompt": full_prompt(seq, seg),
                       "keep": keep_frames(seg["duration_s"]), "seed": int(seg["seed"]), "start": start_hash or "text"},
                      sort_keys=True)
    return hashlib.sha1(blob.encode()).hexdigest()[:16]


@dataclass
class Link:
    seg: dict[str, Any]
    index: int
    start: Path | None  # start image (None = text-to-video, only possible for the first segment)
    hash: str | None  # current input hash; None while the previous segment has no frame yet
    status: str  # ready | stale | empty | waiting (for the previous segment)


def chain(seq: dict[str, Any], segs: list[dict[str, Any]] | None = None) -> list[Link]:
    segs = segments(seq["id"]) if segs is None else segs
    image = Path(seq["image_path"]) if seq.get("image_path") and Path(seq["image_path"]).exists() else None
    start: Path | None = image
    start_hash: str | None = seq.get("image_hash") if image else None
    available = True  # the first segment can always start (from the image or text alone)
    out: list[Link] = []
    for i, seg in enumerate(segs):
        has_clip = bool(seg.get("clip_path")) and Path(seg["clip_path"]).exists()
        h = input_hash(seq, seg, start_hash) if available else None
        status = ("ready" if h and seg.get("made_hash") == h else "stale") if has_clip else "empty" if available else "waiting"
        out.append(Link(seg, i, start, h, status))
        last = Path(seg["last_path"]) if seg.get("last_path") and Path(seg["last_path"]).exists() else None
        available, start, start_hash = (last is not None and has_clip), last, seg.get("last_hash")
    return out


def needed_for(seq: dict[str, Any], seg_ids: list[str]) -> list[str]:
    """The requested segments in order, plus any earlier ones without a clip that they would start from."""
    links = chain(seq)
    wanted = {s for s in seg_ids}
    last = max((ln.index for ln in links if ln.seg["id"] in wanted), default=-1)
    out = []
    for ln in links[: last + 1]:
        if ln.seg["id"] in wanted or not ln.seg.get("clip_path"):
            out.append(ln.seg["id"])
    return out


def rendering_now(sid: str) -> str | None:
    with _rendering_lock:
        return _rendering.get(sid)


# ---- render -----------------------------------------------------------------------------------------------------


def generate(sid: str, seg_ids: list[str], data_dir: Path, rc: render.RenderContext,
             client: ComfyClient | None = None) -> dict[str, Any]:
    """Generate the listed segments in chain order. Each one is re-planned just before it runs, so a segment that an
    earlier one in this job changed starts from the new frame; segments already up to date are skipped."""
    seq = get(sid)
    order = [ln.seg["id"] for ln in chain(seq) if ln.seg["id"] in set(seg_ids)]
    if not order:
        return {"rendered": 0, "reused": 0, "segments": 0}
    width, height, _ = render.SIZES[seq["settings"]["size"]]
    work = root(data_dir, sid, "work")
    c = client or ComfyClient(render.comfy_url())
    rendered = reused = 0
    timings: list[float] = []
    rendered_s = 0.0
    try:
        c.system_stats()  # fail fast with a clear message if ComfyUI isn't running
        for n, seg_id in enumerate(order):
            rc.check()
            seq = get(sid)  # the style or size may have been edited while earlier segments ran
            link = next((ln for ln in chain(seq) if ln.seg["id"] == seg_id), None)
            if link is None:  # deleted while queued
                continue
            label = f"Segment {link.index + 1}"
            if link.status == "ready":
                reused += 1
                continue
            if link.hash is None:
                raise PodsmithError("SEQUENCE_GAP", f"{label} starts from segment {link.index}, which has no video yet",
                                    400)
            if not full_prompt(seq, link.seg):
                set_error(seg_id, "Write a prompt first")
                raise PodsmithError("VALIDATION_ERROR", f"{label} has no prompt", 400)
            match = next((t for t in reversed(link.seg.get("takes") or []) if t["made_hash"] == link.hash
                          and Path(t["clip"]).exists() and Path(t["last"]).exists()), None)
            if match:  # e.g. a prompt edited and then changed back: the earlier take is exactly this input
                select_take(seg_id, match["id"])
                reused += 1
                continue
            keep = keep_frames(link.seg["duration_s"])
            rate = sum(timings) / rendered_s if timings else render.sec_per_s()
            rc.progress(n / len(order), f"{label} of {len(chain(seq))} · about {render._fmt_eta(rate * keep / FPS)}")
            with _rendering_lock:
                _rendering[sid] = seg_id
            t0 = time.time()
            take_id = new_id()
            folder = root(data_dir, sid, "segments", seg_id)
            mp4, png = folder / f"take-{take_id}.mp4", folder / f"take-{take_id}.png"
            try:
                render.run_one(c, link.start, render.silent_audio(work / ".audio.wav", keep / FPS),
                               full_prompt(seq, link.seg), (width, height), keep + 1, keep, int(link.seg["seed"]),
                               f"podsmith/seq-{sid[-8:]}/{seg_id[-8:]}-{take_id[-6:]}", mp4, png, work, rc.check, label)
            except PodsmithError as e:
                set_error(seg_id, e.message)
                raise
            finally:
                with _rendering_lock:
                    _rendering.pop(sid, None)
            timings.append(time.time() - t0)
            rendered_s += keep / FPS
            _add_take(seg_id, {"id": take_id, "made_hash": link.hash, "clip": str(mp4), "last": str(png),
                               "last_hash": render.file_hash(png), "seed": int(link.seg["seed"]),
                               "prompt": link.seg.get("prompt") or "", "duration_s": link.seg["duration_s"],
                               "keep": keep, "size": seq["settings"]["size"], "created_at": now_iso()})
            rendered += 1
    finally:
        for tmp in (".start.png", ".audio.wav", ".blank.png"):
            (work / tmp).unlink(missing_ok=True)
        c.free()
        if client is None:
            c.close()
    render.remember_speed(timings, rendered_s)
    return {"rendered": rendered, "reused": reused, "segments": len(order)}


# ---- stitch -----------------------------------------------------------------------------------------------------


def stitch(sid: str, data_dir: Path) -> dict[str, Any]:
    """Join every segment's selected take into one MP4 (stream copy), with the soundtrack if there is one."""
    seq = get(sid)
    links = chain(seq)
    if not links:
        raise PodsmithError("VALIDATION_ERROR", "Add a segment first", 400)
    missing = [str(ln.index + 1) for ln in links if ln.status in ("empty", "waiting")]
    if missing:
        raise PodsmithError("SEQUENCE_INCOMPLETE", f"Generate segment {', '.join(missing)} first", 400)
    takes = [next(t for t in ln.seg["takes"] if t["id"] == ln.seg["take_id"]) for ln in links]
    size = seq["settings"]["size"]
    wrong = [str(ln.index + 1) for ln, t in zip(links, takes, strict=True) if t.get("size") != size]
    if wrong:
        raise PodsmithError("SEQUENCE_SIZE", f"Segment {', '.join(wrong)} was made at a different size; regenerate "
                            "it or switch the size back", 400)
    out_dir = root(data_dir, sid, "exports")
    out = out_dir / f"{safe_filename(seq['name'], 'video')}-{time.strftime('%Y%m%d-%H%M%S')}.mp4"
    soundtrack = Path(seq["soundtrack_path"]) if seq.get("soundtrack_path") else None
    if soundtrack and not soundtrack.exists():
        soundtrack = None
    frames = sum(int(t["keep"]) for t in takes)
    render.concat([Path(t["clip"]) for t in takes], soundtrack, out, root(data_dir, sid, "work"), frames)
    (root(data_dir, sid, "work") / "concat.txt").unlink(missing_ok=True)
    stale = [ln.index + 1 for ln in links if ln.status == "stale"]
    return {"path": str(out), "url": files.url_for(out), "filename": out.name, "frames": frames,
            "duration_s": round(frames / FPS, 3), "stale": stale}


def exports(sid: str, data_dir: Path) -> list[dict[str, Any]]:
    folder = data_dir / "sequences" / sid / "exports"
    if not folder.exists():
        return []
    vids = sorted((p for p in folder.glob("*.mp4") if not p.name.startswith(".tmp-")), key=lambda p: p.stat().st_mtime,
                  reverse=True)
    return [{"filename": p.name, "path": str(p), "url": files.url_for(p), "size_mb": round(p.stat().st_size / 2**20, 1),
             "created_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(p.stat().st_mtime))} for p in vids]


def _url(path: str | None) -> str | None:
    if not path or not Path(path).exists():
        return None
    return f"{files.url_for(path)}?v={int(Path(path).stat().st_mtime)}"


def stamped_url(path: str | Path | None) -> str | None:
    return _url(str(path) if path else None)


def probe_ok(path: Path) -> None:
    """Raise UNSUPPORTED_FILE unless FFmpeg can read an audio stream from ``path``."""
    try:
        info = ffmpeg.probe(path)
    except PodsmithError as e:
        raise PodsmithError("UNSUPPORTED_FILE", "That audio file could not be read", 400) from e
    if not any(s.get("codec_type") == "audio" for s in info.get("streams", [])):
        raise PodsmithError("UNSUPPORTED_FILE", "That file has no audio", 400)
