"""The image library behind the Images page: pictures made with Qwen Image 2.1 (or NoctQ V4, a fine-tune of it) in
ComfyUI, and pictures brought in to edit or reuse.

A request is a prompt, a model, a size and a count; optional reference pictures from the library are passed to
Qwen Image as ``<image1>``, ``<image2>``, ... in the order given, and characters named as ``@Name`` that have a
picture follow them (see ``characters.picture_prompt``). ``count`` pictures are made one after another with seeds
``seed``, ``seed + 1``, ... so one of them can be made again exactly; the model stays loaded between them and
ComfyUI is asked to free it at the end, as for video pictures.

Any library picture can then be used elsewhere: as a video's start image, a new shot's picture or a character's
picture (copied, so deleting it from the library changes nothing there). Pictures live in ``<data_dir>/images``.
"""

from __future__ import annotations

import random
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..audio import ffmpeg
from ..db import database
from ..db.database import dumps, now_iso, row_to_dict
from ..errors import PodsmithError, not_found
from ..events import bus
from ..util.ids import new_id
from . import characters, qwen, render
from . import sequence as sq
from .comfy import ComfyClient, outputs_of

MAX_COUNT = 4
MIN_SIDE, MAX_SIDE = 256, 2560
MAX_PIXELS = 2048 * 2048  # Qwen Image is trained up to about 2 MP; 4 MP still works, slowly
MAX_PROMPT = 8000
MAX_STEPS = 100
MAX_CFG = 10.0
SEED_MAX = 2**31 - 1


def folder(data_dir: Path) -> Path:
    p = data_dir / "images"
    p.mkdir(parents=True, exist_ok=True)
    return p


def list_all() -> list[dict[str, Any]]:
    with database.connect() as conn:
        rows = conn.execute("SELECT * FROM images ORDER BY created_at DESC, rowid DESC").fetchall()
    return [row_to_dict(r) for r in rows]  # type: ignore[misc]


def get(iid: str) -> dict[str, Any]:
    with database.connect() as conn:
        d = row_to_dict(conn.execute("SELECT * FROM images WHERE id=?", (iid,)).fetchone())
    if d is None:
        raise not_found("image", iid)
    return d


def file_of(img: dict[str, Any]) -> Path:
    p = Path(img["path"])
    if not p.exists():
        raise PodsmithError("NOT_FOUND", "That picture's file is missing from the images folder", 404)
    return p


def _insert(row: dict[str, Any]) -> dict[str, Any]:
    cols = ["id", "path", "source", "name", "prompt", "negative", "model", "width", "height", "seed", "steps", "cfg",
            "refs_json", "created_at"]
    vals = {**row, "refs_json": dumps(row.get("refs") or []), "created_at": now_iso()}
    with database.transaction() as conn:
        conn.execute(f"INSERT INTO images({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                     [vals.get(c, "" if c in ("name", "prompt", "negative", "model") else None) for c in cols])
    bus.publish("images.changed")
    return get(row["id"])


def delete(iid: str) -> None:
    img = get(iid)
    with database.transaction() as conn:
        conn.execute("DELETE FROM images WHERE id=?", (iid,))
    Path(img["path"]).unlink(missing_ok=True)
    bus.publish("images.changed")


def size_of(path: Path) -> tuple[int, int]:
    v = next(s for s in ffmpeg.probe(path)["streams"] if s["codec_type"] == "video")
    return int(v["width"]), int(v["height"])


def import_file(upload: Path, data_dir: Path, name: str) -> dict[str, Any]:
    """Add a picture the user brings in (any format FFmpeg reads), stored as PNG."""
    iid = new_id()
    dst = folder(data_dir) / f"{iid}.png"
    try:
        ffmpeg.run(["-i", str(upload), "-frames:v", "1", str(dst)])
        w, h = size_of(dst)
    except PodsmithError as e:
        dst.unlink(missing_ok=True)
        raise PodsmithError("UNSUPPORTED_FILE", "That image could not be read", 400) from e
    stem = Path(name).stem[:80] or "Imported picture"
    return _insert({"id": iid, "path": str(dst), "source": "imported", "name": stem, "width": w, "height": h})


# ---- making pictures ----------------------------------------------------------------------------------------------


def _int(v: Any, what: str, lo: int, hi: int) -> int:
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise PodsmithError("VALIDATION_ERROR", f"{what} must be a whole number", 422) from None
    if not lo <= n <= hi:
        raise PodsmithError("VALIDATION_ERROR", f"{what} must be from {lo} to {hi}", 422)
    return n


def request(body: dict[str, Any]) -> dict[str, Any]:
    """Check and normalise a request to make pictures (the job's payload)."""
    prompt = str(body.get("prompt") or "").strip()
    if not prompt:
        raise PodsmithError("VALIDATION_ERROR", "Describe the picture first", 400)
    if len(prompt) > MAX_PROMPT:
        raise PodsmithError("VALIDATION_ERROR", f"The prompt is too long (at most {MAX_PROMPT} characters)", 422)
    model = str(body.get("model") or qwen.DEFAULT_MODEL)
    if model not in qwen.IMAGE_MODELS:
        raise PodsmithError("VALIDATION_ERROR", f"Unknown model {model!r}", 422)
    w = _int(body.get("width", 1024), "Width", MIN_SIDE, MAX_SIDE)
    h = _int(body.get("height", 1024), "Height", MIN_SIDE, MAX_SIDE)
    if w % 32 or h % 32:
        raise PodsmithError("VALIDATION_ERROR", "Width and height must be multiples of 32", 422)
    if w * h > MAX_PIXELS:
        raise PodsmithError("VALIDATION_ERROR", f"That size is too big (at most {MAX_PIXELS // 1_000_000} million "
                            "pixels, e.g. 2048 × 2048)", 422)
    seed = body.get("seed")
    refs = [str(r) for r in body.get("refs") or []]
    if len(set(refs)) != len(refs):
        raise PodsmithError("VALIDATION_ERROR", "A reference picture is listed twice", 422)
    if len(refs) > qwen.MAX_REFS:
        raise PodsmithError("VALIDATION_ERROR", f"At most {qwen.MAX_REFS} reference pictures", 422)
    for r in refs:
        file_of(get(r))
    try:
        cfg = round(float(body.get("cfg", 1.0)), 2)
    except (TypeError, ValueError):
        raise PodsmithError("VALIDATION_ERROR", "Guidance must be a number", 422) from None
    if not 1.0 <= cfg <= MAX_CFG:
        raise PodsmithError("VALIDATION_ERROR", f"Guidance must be from 1 to {MAX_CFG:g}", 422)
    out = {
        "prompt": prompt, "negative": str(body.get("negative") or "").strip()[:MAX_PROMPT], "model": model,
        "width": w, "height": h, "count": _int(body.get("count", 1), "Count", 1, MAX_COUNT),
        "seed": None if seed in (None, "") else _int(seed, "Seed", 0, SEED_MAX),
        "steps": _int(body.get("steps", qwen.STEPS), "Steps", 1, MAX_STEPS), "cfg": cfg, "refs": refs,
    }
    # the characters it names count towards the reference limit; fail now rather than in the job
    characters.picture_prompt(prompt, characters.list_all(), first=len(refs) + 1)
    return out


def generate(params: dict[str, Any], data_dir: Path, check: Callable[[], None],
             progress: Callable[[float, str], None], client: ComfyClient | None = None) -> dict[str, Any]:
    """Make ``params['count']`` pictures (see ``request``) and add each to the library as it's done."""
    lib = [get(r) for r in params["refs"]]
    prompt, char_refs = characters.picture_prompt(params["prompt"], characters.list_all(), first=len(lib) + 1)
    label, unet = qwen.IMAGE_MODELS[params["model"]]
    seed0 = params["seed"] if params["seed"] is not None else random.randint(1, SEED_MAX - MAX_COUNT)
    n = params["count"]
    # a reference's own seed starts from the noise that made it, and Qwen Image then redraws the reference, overcooked
    # and ignoring the prompt (seen on real Qwen Image 2.1 and NoctQ V4 edits, 2026-11-27); those seeds are skipped,
    # and each picture stores the seed it was really made with
    avoid = {int(r["seed"]) for r in lib if r.get("seed") is not None}
    out = folder(data_dir)
    made: list[str] = []
    c = client or ComfyClient(render.comfy_url())
    try:
        c.system_stats()
        offered = c.options("UNETLoader", "unet_name")
        if offered and unet not in offered:
            raise PodsmithError("COMFY_MODEL_MISSING", f"ComfyUI doesn't have {label} ({unet}). Put it in ComfyUI's "
                                "models/diffusion_models folder and restart ComfyUI.", 400)
        names = [c.upload(file_of(r), f"podsmith_image_ref_{k}.png") for k, r in enumerate(lib, start=1)]
        names += [c.upload(p, f"podsmith_character_{k}.png") for k, p in enumerate(char_refs, start=1)]
        for k in range(n):
            check()
            progress(k / n, f"{label}: picture {k + 1} of {n}…" if n > 1 else f"{label}: making the picture…")
            seed = (seed0 + k) % (SEED_MAX + 1)
            while seed in avoid:
                seed = (seed + 7919) % (SEED_MAX + 1)
            spec =qwen.PictureSpec(prompt, params["width"], params["height"], seed, names, params["steps"], unet,
                                    params["cfg"], params["negative"])
            hist = c.wait(c.queue(qwen.build(spec)), check=check)
            imgs = outputs_of(hist, "qsave", "images")
            if not imgs:
                raise PodsmithError("COMFY_FAILED", "ComfyUI finished but returned no picture", 502)
            iid = new_id()
            dst = c.download(imgs[0], out / f"{iid}.png")
            _insert({"id": iid, "path": str(dst), "source": "generated", "prompt": params["prompt"],
                     "negative": params["negative"], "model": params["model"], "width": params["width"],
                     "height": params["height"], "seed": seed, "steps": params["steps"], "cfg": params["cfg"],
                     "refs": params["refs"]})
            made.append(iid)
    finally:
        c.free()
        if client is None:
            c.close()
    return {"images": made, "model": label, "seed": seed0, "references": len(lib) + len(char_refs)}


# ---- using a picture elsewhere --------------------------------------------------------------------------------------


def _copy(src: Path, dst: Path) -> Path:
    tmp = dst.with_name("." + dst.name)
    shutil.copyfile(src, tmp)
    tmp.replace(dst)
    return dst


def use(iid: str, body: dict[str, Any], data_dir: Path) -> str:
    """Copy a library picture into a video (start image or a new shot's picture) or onto a character (an existing
    one, or a new one by ``name``). Returns what changed, for the user."""
    src = file_of(get(iid))
    target = body.get("target")
    if target == "video":
        sid = str(body.get("sequence_id") or "")
        seq = sq.get(sid)
        seg_id = body.get("segment_id")
        link = sq.shot_start(seq, str(seg_id)) if seg_id else None
        if link is None or link.index == 0:
            sq.set_file(sid, "image", _copy(src, sq.root(data_dir, sid) / "image.png"))
            return f"Now the start image of “{seq['name']}”"
        sq.set_segment_image(link.seg["id"], _copy(src, sq.root(data_dir, sid, "segments", link.seg["id"]) / "image.png"))
        return f"Now the starting picture of segment {link.index + 1} in “{seq['name']}”"
    if target == "character":
        cid = body.get("character_id")
        if cid:
            ch = characters.get(str(cid))
        else:
            ch = characters.create(body.get("name"), str(body.get("description") or ""))
        characters.set_image(ch["id"], _copy(src, characters.folder(data_dir, ch["id"]) / "image.png"))
        return f"Now the picture of @{ch['name']}" if cid else f"Added @{ch['name']} with this picture"
    raise PodsmithError("VALIDATION_ERROR", "Use it for a video or a character", 422)
