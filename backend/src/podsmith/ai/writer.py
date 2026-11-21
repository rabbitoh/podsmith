"""AI script writer orchestration: sources -> outline -> segments -> script lines (MASTER_PROMPT §8.6)."""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from .. import projects
from ..db import database
from ..db import seed as settings
from ..db.database import dumps, now_iso, row_to_dict
from ..errors import PodsmithError, not_found
from ..util.ids import new_id
from ..voices import service as voices
from . import prompts
from .ingest import estimate_tokens
from .presets import WORDS_PER_MINUTE
from .providers.base import Prompt, Usage

log = logging.getLogger("podsmith.ai")
MAX_SOURCE_TOKENS = 400_000


class Summary(BaseModel):
    summary: str


# ---- persistence -------------------------------------------------------------------------------


def list_sources(pid: str) -> list[dict[str, Any]]:
    with database.connect() as conn:
        rows = conn.execute("SELECT * FROM sources WHERE project_id=? ORDER BY created_at", (pid,)).fetchall()
    return [row_to_dict(r) for r in rows]  # type: ignore[misc]


def add_source(pid: str, kind: str, title: str, text: str = "", uri: str | None = None, status: str = "ok",
               error: str | None = None) -> dict[str, Any]:
    sid = new_id()
    with database.transaction() as conn:
        conn.execute("INSERT INTO sources(id, project_id, kind, title, uri, text, token_estimate, status, error, created_at)"
                     " VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (sid, pid, kind, title[:300], uri, text, estimate_tokens(text), status, error, now_iso()))
    return get_source(sid)


def get_source(sid: str) -> dict[str, Any]:
    with database.connect() as conn:
        row = conn.execute("SELECT * FROM sources WHERE id=?", (sid,)).fetchone()
    s = row_to_dict(row)
    if s is None:
        raise not_found("source", sid)
    return s


def update_source(sid: str, **fields: Any) -> dict[str, Any]:
    if "text" in fields:
        fields["token_estimate"] = estimate_tokens(fields["text"])
    sets = ",".join(f"{k}=?" for k in fields)
    with database.transaction() as conn:
        conn.execute(f"UPDATE sources SET {sets} WHERE id=?", (*fields.values(), sid))
    return get_source(sid)


def delete_source(sid: str) -> None:
    with database.transaction() as conn:
        conn.execute("DELETE FROM sources WHERE id=?", (sid,))


def create_run(pid: str, provider: str, model: str, params: dict[str, Any]) -> dict[str, Any]:
    rid = new_id()
    with database.transaction() as conn:
        conn.execute("INSERT INTO ai_runs(id, project_id, provider, model, preset, params_json, status, created_at)"
                     " VALUES (?,?,?,?,?,?,?,?)", (rid, pid, provider, model, params.get("preset", "cohost"), dumps(params),
                                                   "draft", now_iso()))
    return get_run(rid)


def get_run(rid: str) -> dict[str, Any]:
    with database.connect() as conn:
        row = conn.execute("SELECT * FROM ai_runs WHERE id=?", (rid,)).fetchone()
    r = row_to_dict(row)
    if r is None:
        raise not_found("ai_run", rid)
    return r


def latest_run(pid: str) -> dict[str, Any] | None:
    with database.connect() as conn:
        row = conn.execute("SELECT * FROM ai_runs WHERE project_id=? ORDER BY created_at DESC LIMIT 1", (pid,)).fetchone()
    return row_to_dict(row)


def update_run(rid: str, **fields: Any) -> None:
    vals = {}
    for k, v in fields.items():
        vals[f"{k}_json" if k in ("outline", "usage", "params") else k] = dumps(v) if k in ("outline", "usage", "params") else v
    with database.transaction() as conn:
        conn.execute(f"UPDATE ai_runs SET {','.join(f'{k}=?' for k in vals)} WHERE id=?", (*vals.values(), rid))


# ---- context -----------------------------------------------------------------------------------


LOCAL_OPENAI = ("lmstudio", "unsloth")
LOCAL_PROVIDERS = ("ollama", *LOCAL_OPENAI)


def make_provider(provider: str, model: str | None, api_key: str | None) -> Any:
    """``api_key`` is the Anthropic key for ``claude`` and the Studio key for ``unsloth``; others ignore it."""
    llm = settings.get_setting("llm", {})
    if provider == "ollama":
        from .providers.ollama import OllamaProvider

        return OllamaProvider(llm.get("ollama_host", "http://127.0.0.1:11434"), model or llm.get("ollama_model", ""))
    if provider in LOCAL_OPENAI:
        from .providers.openai_compat import OpenAICompatProvider

        return OpenAICompatProvider(provider, llm.get(f"{provider}_url"), model or llm.get(f"{provider}_model", ""), api_key)
    from .providers.claude import ClaudeProvider

    return ClaudeProvider(api_key, model or llm.get("claude_model", "claude-opus-5-5"), llm.get("effort", "medium"))


def cast_for(pid: str) -> list[dict[str, Any]]:
    out = []
    for s in projects.list_speakers(pid):
        accent = None
        if s.get("voice_id"):
            with contextlib.suppress(PodsmithError):
                accent = voices.get_row(s["voice_id"]).get("accent")
        out.append({"key": s["name"], "speaker_id": s["id"], "persona": s.get("persona"), "accent": accent,
                    "voice_id": s.get("voice_id"), "engine": s.get("engine")})
    return out


def allowed_tags(pid: str, registry: Any) -> list[str]:
    tags: set[str] = set()
    p = projects.get_project(pid)
    engines: set[str] = set()
    for c in cast_for(pid):
        eng = c.get("engine")
        if not eng and c.get("voice_id"):
            try:
                eng = voices.get_row(c["voice_id"])["default_engine"]
            except PodsmithError:
                eng = None
        if eng:
            engines.add(eng)
    if p["settings"].get("smart_routing"):
        engines.add("chatterbox")
    for e in engines:
        try:
            if registry.available(e):
                tags |= set(registry.manifest(e).capabilities.nonverbal_tags)
        except Exception:
            continue
    tags.discard("whisper")
    return sorted(tags)


def build_prefix(pid: str, params: dict[str, Any], provider: Any, usage: Usage, registry: Any,
                 progress: Callable[[float, str], None]) -> tuple[str, list[dict[str, Any]]]:
    cast = cast_for(pid)
    if not cast:
        raise PodsmithError("NO_CAST", "Add speakers to the cast before generating a script", 400)
    srcs = [s for s in list_sources(pid) if s["status"] == "ok" and s["text"].strip()]
    total = sum(s["token_estimate"] for s in srcs)
    if total > MAX_SOURCE_TOKENS:
        progress(0.05, "Sources are long — summarising each one first…")
        condensed = []
        for s in srcs:
            if s["token_estimate"] > MAX_SOURCE_TOKENS // max(1, len(srcs)):
                res = provider.generate(Prompt(system="You condense documents faithfully for a podcast writer.",
                                               prefix=f"<source title=\"{s['title']}\">\n{s['text'][:1_500_000]}\n</source>",
                                               task="Summarise the key facts, figures, quotes and arguments in 1500-3000 words."),
                                        Summary, 8000, None, usage)
                condensed.append({**s, "text": res.summary})
            else:
                condensed.append(s)
        srcs = condensed
    if "australian" not in params:
        params["australian"] = any((c.get("accent") or "") == "en-AU" for c in cast)
    prefix = prompts.brief_block(params, cast, allowed_tags(pid, registry)) + "\n\n" + prompts.sources_block(srcs)
    return prefix, cast


def word_count(lines: list[Any]) -> int:
    return sum(len(ln.text.split()) for ln in lines if ln.kind in ("speech", "backchannel"))


# ---- insertion ---------------------------------------------------------------------------------


def lines_to_ops(segment_lines: list[Any], cast: list[dict[str, Any]], after_id: str | None) -> tuple[list[dict[str, Any]], list[str]]:
    by_key = {c["key"].lower(): c["speaker_id"] for c in cast}
    first_speaker = cast[0]["speaker_id"]
    ops: list[dict[str, Any]] = []
    ids: list[str] = []
    prev_speech: str | None = None
    prev_id = after_id
    for ln in segment_lines:
        lid = new_id()
        op: dict[str, Any] = {"op": "insert", "id": lid, "kind": ln.kind, "text": ln.text.strip()}
        if prev_id is not None:
            op["after_id"] = prev_id
        if ln.kind in ("speech", "backchannel"):
            op["speaker_id"] = by_key.get((ln.speaker or "").lower(), first_speaker)
            op["delivery"] = {"emotion": ln.emotion, "intensity": ln.intensity, "direction": ln.direction}
            if ln.overlap_ms is not None and ln.overlap_ms < 0 and ln.kind == "speech":
                op["gap_ms"] = max(-800, int(ln.overlap_ms))
            if ln.kind == "backchannel":
                op["parent_line_id"] = prev_speech
                op["anchor_ratio"] = 0.6
            else:
                prev_speech = lid
        elif ln.kind in ("music_cue", "sfx_cue"):
            op["cue"] = {"asset": ln.text.strip(), "duck": ln.kind == "music_cue"}
            op["text"] = ""
        elif ln.kind == "pause":
            import re

            m = re.search(r"(\d+(?:\.\d+)?)", ln.text)
            op["cue"] = {"ms": int(float(m.group(1)) * 1000) if m else 1000}
            op["text"] = ""
        ops.append(op)
        ids.append(lid)
        prev_id = lid
    return ops, ids


def run_outline(run_id: str, provider: Any, registry: Any, progress: Callable[[float, str], None]) -> dict[str, Any]:
    from .schemas import Outline

    run = get_run(run_id)
    params = run["params"]
    usage = Usage()
    progress(0.1, "Reading sources…")
    prefix, _ = build_prefix(run["project_id"], params, provider, usage, registry, progress)
    progress(0.2, "Drafting outline…")
    outline = provider.generate(Prompt(prompts.SYSTEM, prefix, prompts.outline_task(params)), Outline, 16000,
                                lambda n: progress(min(0.95, 0.2 + n / 6000), "Drafting outline…"), usage)
    data = outline.model_dump()
    update_run(run_id, outline=data, status="outlined", usage=usage.__dict__, params=params)
    return {"outline": data, "usage": usage.__dict__}


def run_script(run_id: str, provider: Any, registry: Any, progress: Callable[[float, str], None],
               check: Callable[[], None], segment_ids: list[str] | None = None, instruction: str | None = None,
               on_segment: Callable[[str, int], None] | None = None) -> dict[str, Any]:
    from .schemas import ScriptSegment

    run = get_run(run_id)
    pid = run["project_id"]
    params = dict(run["params"])
    if instruction:
        params["extra"] = ((params.get("extra") or "") + " " + instruction).strip()
    outline = run.get("outline")
    if not outline:
        raise PodsmithError("NO_OUTLINE", "Generate the outline first", 400)
    usage = Usage()
    prefix, cast = build_prefix(pid, params, provider, usage, registry, progress)
    segs = outline["segments"]
    targets = [s for s in segs if not segment_ids or s["id"] in segment_ids]
    seg_lines: dict[str, list[str]] = dict((run["params"] or {}).get("segment_lines") or {})
    summary = ""
    inserted = 0
    for n, seg in enumerate(targets):
        check()
        idx = segs.index(seg)
        base = 0.05 + 0.9 * n / max(1, len(targets))
        progress(base, f"Writing “{seg['title']}” ({n + 1}/{len(targets)})…")
        task = prompts.segment_task(outline, seg, summary, idx, len(segs))
        step = 0.85 / max(1, len(targets))
        result = provider.generate(Prompt(prompts.SYSTEM, prefix, task), ScriptSegment, 64000,
                                   lambda c, b=base, st=step: progress(min(b + st, b + c / 40000), None), usage)
        target_words = float(seg["target_minutes"]) * WORDS_PER_MINUTE
        wc = word_count(result.lines)
        if target_words > 60 and not (0.8 * target_words <= wc <= 1.2 * target_words):
            progress(base, f"Adjusting length of “{seg['title']}” ({wc} → ~{int(target_words)} words)…")
            retry_task = task + f"\n\nYour previous draft had {wc} spoken words; rewrite it to about {int(target_words)} words."
            result = provider.generate(Prompt(prompts.SYSTEM, prefix, retry_task), ScriptSegment, 64000, None, usage)
        summary = result.summary_for_next
        # replace previously generated lines of this segment, else append after the previous segment's lines
        old = seg_lines.get(seg["id"], [])
        anchor: str | None = None
        existing = {ln["id"] for ln in projects.list_lines(pid, with_takes=False)}
        old_live = [i for i in old if i in existing]
        all_lines = projects.list_lines(pid, with_takes=False)
        if old_live:
            pos = min(i for i, ln in enumerate(all_lines) if ln["id"] in old_live)
            anchor = all_lines[pos - 1]["id"] if pos > 0 else None
        else:
            prev_ids = [i for s2 in segs[:idx] for i in seg_lines.get(s2["id"], []) if i in existing]
            anchor = prev_ids[-1] if prev_ids else (all_lines[-1]["id"] if all_lines else None)
        ops, ids = lines_to_ops(result.lines, cast, anchor)
        if anchor is None and ops:
            ops[0]["sort"] = (min((ln["sort"] for ln in all_lines), default=1024.0) - 1024.0) if all_lines else None
        delete_ops = [{"op": "delete", "id": i} for i in old_live]
        projects.batch(pid, delete_ops + ops)
        seg_lines[seg["id"]] = ids
        inserted += len(ids)
        rp = dict(get_run(run_id)["params"])
        rp["segment_lines"] = seg_lines
        update_run(run_id, params=rp)
        if on_segment:
            on_segment(seg["id"], len(ids))
    update_run(run_id, status="scripted", usage=usage.__dict__)
    return {"inserted": inserted, "usage": usage.__dict__}
