"""Scene mode (MASTER_PROMPT §8.8): a contiguous block of speech lines rendered by a dialogue-native engine.

A scene replaces its lines' individual takes in the layout only while it is `ready` and its `input_hash` still
matches the lines (text, speaker, voice, engine). Any edit makes it stale and the lines fall back to their own
takes, so a scene can never hide an edit.
"""

from __future__ import annotations

from typing import Any

from . import projects
from .audio import timeline as tl
from .audio.qa import normalize_words, spoken_text
from .db import database
from .db.database import dumps, now_iso, row_to_dict
from .errors import PodsmithError
from .util.hashing import sha256_obj
from .util.ids import new_id
from .voices import service as voices

MAX_SPEAKERS = 5  # MOSS-TTSD supports [S1]..[S5]
MAX_EST_MS = 10 * 60 * 1000
MIN_LINES = 2

# ---- pure helpers ---------------------------------------------------------------------------------


def validate_block(ordered: list[dict[str, Any]], line_ids: list[str], speakers: dict[str, dict[str, Any]]) -> list[str]:
    """Problems that stop `line_ids` being rendered as one scene (empty list = OK).

    `ordered` is every line of the project in script order; `speakers` maps speaker id -> speaker row."""
    if len(line_ids) < MIN_LINES:
        return [f"Select at least {MIN_LINES} lines"]
    pos = {ln["id"]: i for i, ln in enumerate(ordered)}
    missing = [i for i in line_ids if i not in pos]
    if missing:
        return ["Some selected lines no longer exist"]
    idx = sorted(pos[i] for i in line_ids)
    if idx != list(range(idx[0], idx[0] + len(idx))):
        return ["Lines in a scene must be next to each other in the script"]
    block = [ordered[i] for i in idx]
    errors = []
    if any(ln["kind"] != "speech" for ln in block):
        errors.append("A scene can only contain spoken lines (no chapters, cues, pauses or backchannels)")
    spk = {ln["speaker_id"] for ln in block}
    if None in spk:
        errors.append("Every line in a scene needs a speaker")
    if len(spk - {None}) > MAX_SPEAKERS:
        errors.append(f"A scene can have at most {MAX_SPEAKERS} speakers")
    no_voice = sorted({speakers[s]["name"] for s in spk if s and not speakers.get(s, {}).get("voice_id")})
    if no_voice:
        errors.append(f"Assign a voice to: {', '.join(no_voice)}")
    if sum(tl.estimate_ms(ln["text"]) for ln in block) > MAX_EST_MS:
        errors.append("A scene can be at most about 10 minutes long; select fewer lines")
    return errors


def speaker_keys(block: list[dict[str, Any]]) -> dict[str, str]:
    """Speaker id -> S1..S5 in order of first appearance (MOSS-TTSD speaker tags)."""
    keys: dict[str, str] = {}
    for ln in block:
        sid = ln["speaker_id"]
        if sid not in keys:
            keys[sid] = f"S{len(keys) + 1}"
    return keys


def scene_hash(block: list[dict[str, Any]], voice_shas: dict[str, str], engine: str, model: str | None,
               seed: int) -> str:
    return sha256_obj({
        "engine": engine, "model": model, "seed": seed,
        "lines": [[ln["id"], ln["text"], ln["speaker_id"], voice_shas.get(ln["speaker_id"] or "", "")] for ln in block],
    })


def estimate_segments(texts: list[str], duration_ms: int) -> list[tuple[int, int]]:
    """Fallback turn timings: split the scene in proportion to each turn's spoken length."""
    weights = [max(1, len(spoken_text(t).replace(" ", ""))) for t in texts]
    total = sum(weights)
    out, acc = [], 0
    for w in weights:
        start = int(duration_ms * acc / total)
        acc += w
        out.append((start, int(duration_ms * acc / total)))
    return out


def align_turns(texts: list[str], words: list[dict[str, Any]], duration_ms: int) -> list[tuple[int, int]] | None:
    """Turn timings from a word-timestamped transcript of the whole scene.

    Transcribed words are assigned to turns in proportion to each turn's script word count, which tolerates
    small recognition errors (a missed or extra word shifts a boundary by about one word). Returns None when
    the transcript is unusable (no words)."""
    counts = [len(normalize_words(t)) for t in texts]
    total_script = sum(counts)
    if not words or total_script == 0:
        return None
    bounds, acc = [], 0
    for c in counts:
        acc += c
        bounds.append(acc / total_script)  # cumulative fraction where each turn ends
    n = len(words)
    turn_words: list[list[dict[str, Any]]] = [[] for _ in texts]
    t = 0
    for j, w in enumerate(words):
        frac = (j + 0.5) / n
        while t < len(texts) - 1 and frac > bounds[t]:
            t += 1
        turn_words[t].append(w)
    out: list[tuple[int, int]] = []
    for tw in turn_words:
        if tw:
            start, end = int(tw[0]["start"] * 1000), int(tw[-1]["end"] * 1000)
        else:  # no words landed here: a zero-length marker at the previous turn's end
            start = end = out[-1][1] if out else 0
        out.append((start, max(start, end)))
    # first turn starts at 0, last runs to the end, so the scene's audio is fully covered
    out[0] = (0, out[0][1])
    out[-1] = (out[-1][0], max(out[-1][1], duration_ms))
    return out


def words_by_turn(words: list[dict[str, Any]], spans: list[tuple[int, int]]) -> list[list[dict[str, Any]]]:
    """Transcript words grouped per turn, re-timed relative to the turn start (for captions)."""
    out: list[list[dict[str, Any]]] = [[] for _ in spans]
    for w in words:
        mid = (w["start"] + w["end"]) * 500
        for i, (s, e) in enumerate(spans):
            if s <= mid <= e or (i == len(spans) - 1 and mid > e):
                out[i].append({"word": w["word"], "start": w["start"] - s / 1000, "end": w["end"] - s / 1000})
                break
    return out


def collapse(lines_in: list[tl.LineIn], ready: list[dict[str, Any]]) -> list[tl.LineIn]:
    """Replace each ready scene's block of LineIns with one `kind="scene"` LineIn (layout input)."""
    starts = {sc["line_ids"][0]: sc for sc in ready}
    covered = {lid for sc in ready for lid in sc["line_ids"]}
    out: list[tl.LineIn] = []
    by_id = {ln.id: ln for ln in lines_in}
    for ln in lines_in:
        sc = starts.get(ln.id)
        if sc is not None:
            segs = [tl.SceneSeg(line_id=s["line_id"], kind="speech", speaker_id=by_id[s["line_id"]].speaker_id,
                                text=by_id[s["line_id"]].text, start_ms=int(s["start_ms"]), end_ms=int(s["end_ms"]))
                    for s in sc["segments"]]
            out.append(tl.LineIn(id=sc["id"], kind="scene", gap_ms=ln.gap_ms, pinned_start_ms=ln.pinned_start_ms,
                                 scene=tl.SceneIn(scene_id=sc["id"], duration_ms=int(sc["duration_ms"]), segments=segs)))
        elif ln.id not in covered:
            out.append(ln)
    return out


# ---- data access ----------------------------------------------------------------------------------


def _row(row: Any) -> dict[str, Any] | None:
    return row_to_dict(row)  # line_ids_json / segments_json / qa_json -> parsed fields


def get(scene_id: str) -> dict[str, Any]:
    with database.connect() as conn:
        d = _row(conn.execute("SELECT * FROM scenes WHERE id=?", (scene_id,)).fetchone())
    if d is None:
        raise PodsmithError("NOT_FOUND", "Scene not found", 404)
    return d


def list_for(pid: str) -> list[dict[str, Any]]:
    with database.connect() as conn:
        rows = conn.execute("SELECT * FROM scenes WHERE project_id=? ORDER BY created_at", (pid,)).fetchall()
    return [d for d in (_row(r) for r in rows) if d is not None]


def update(scene_id: str, **fields: Any) -> None:
    sets, args = [], []
    for k, v in fields.items():
        if k in ("segments", "qa"):
            sets.append(f"{k}_json=?")
            args.append(dumps(v))
        else:
            sets.append(f"{k}=?")
            args.append(v)
    sets.append("updated_at=?")
    args += [now_iso(), scene_id]
    with database.transaction() as conn:
        conn.execute(f"UPDATE scenes SET {', '.join(sets)} WHERE id=?", args)


def delete(scene_id: str) -> None:
    with database.transaction() as conn:
        conn.execute("DELETE FROM scenes WHERE id=?", (scene_id,))


def block_context(pid: str, line_ids: list[str]) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], dict[str, str]]:
    """(block lines in script order, speakers by id, voice anchor sha by speaker id)."""
    ordered = projects.list_lines(pid, with_takes=False)
    wanted = set(line_ids)
    block = [ln for ln in ordered if ln["id"] in wanted]
    speakers = {s["id"]: s for s in projects.list_speakers(pid)}
    shas: dict[str, str] = {}
    for sid in {ln["speaker_id"] for ln in block if ln["speaker_id"]}:
        vid = speakers.get(sid, {}).get("voice_id")
        if vid:
            shas[sid] = voices.get_row(vid)["anchor_sha"]
    return block, speakers, shas


def create(pid: str, line_ids: list[str], engine: str, model: str | None, seed: int = 0) -> dict[str, Any]:
    ordered = projects.list_lines(pid, with_takes=False)
    speakers = {s["id"]: s for s in projects.list_speakers(pid)}
    errors = validate_block(ordered, line_ids, speakers)
    if errors:
        raise PodsmithError("BAD_SCENE", errors[0], 400, {"errors": errors})
    block, _, shas = block_context(pid, line_ids)
    now = now_iso()
    scene = {"id": new_id(), "project_id": pid, "line_ids": [ln["id"] for ln in block], "engine": engine,
             "model_id": model, "input_hash": scene_hash(block, shas, engine, model, seed), "seed": seed}
    with database.transaction() as conn:
        # a block can only have one scene: replace any scene that overlaps these lines
        for old in list_for(pid):
            if set(old["line_ids"]) & set(scene["line_ids"]):
                conn.execute("DELETE FROM scenes WHERE id=?", (old["id"],))
        conn.execute("INSERT INTO scenes(id, project_id, line_ids_json, engine, model_id, input_hash, seed, status,"
                     " created_at, updated_at) VALUES (?,?,?,?,?,?,?,'queued',?,?)",
                     (scene["id"], pid, dumps(scene["line_ids"]), engine, model, scene["input_hash"], seed, now, now))
    return get(scene["id"])


def with_validity(pid: str, scene_list: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Scenes annotated with `valid` (ready and still matching the script) — the API and layout view."""
    scene_list = scene_list if scene_list is not None else list_for(pid)
    if not scene_list:
        return []  # the common case: no extra queries on every layout
    ordered = projects.list_lines(pid, with_takes=False)
    pos = {ln["id"]: i for i, ln in enumerate(ordered)}
    out = []
    for sc in scene_list:
        valid = False
        ids = sc["line_ids"]
        if sc["status"] == "ready" and all(i in pos for i in ids):
            idx = [pos[i] for i in ids]
            contiguous = idx == list(range(idx[0], idx[0] + len(idx)))
            if contiguous:
                block, _, shas = block_context(pid, ids)
                valid = scene_hash(block, shas, sc["engine"], sc["model_id"], sc["seed"]) == sc["input_hash"]
        out.append({**sc, "valid": valid, "stale": sc["status"] == "ready" and not valid})
    return out


def ready_for_layout(pid: str) -> list[dict[str, Any]]:
    return [sc for sc in with_validity(pid) if sc["valid"] and sc.get("segments") and sc.get("duration_ms")]
