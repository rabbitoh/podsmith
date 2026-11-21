"""AI script writer routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, File, Form, UploadFile

from .. import projects
from ..ai import ingest, writer
from ..ai.presets import PRESETS
from ..ai.providers import openai_compat
from ..ai.providers.claude import MODELS as CLAUDE_MODELS
from ..ai.providers.ollama import list_models
from ..db import seed
from ..errors import PodsmithError
from ..jobs import queue
from .deps import ok, services

router = APIRouter()


@router.get("/ai/presets")
def presets() -> dict[str, Any]:
    return {"presets": PRESETS, "claude_models": CLAUDE_MODELS}


@router.get("/ai/ollama/models")
def ollama_models() -> list[dict[str, Any]]:
    host = seed.get_setting("llm", {}).get("ollama_host", "http://127.0.0.1:11434")
    return list_models(host)


@router.get("/ai/local/{name}/models")
def local_models(name: str, url: str | None = None) -> list[dict[str, Any]]:
    """Models offered by LM Studio (``lmstudio``) or Unsloth Studio (``unsloth``). ``url`` tests an unsaved address."""
    llm = seed.get_setting("llm", {})
    key = services().cfg.unsloth_api_key if name == "unsloth" else None
    return openai_compat.list_models(name, url or llm.get(f"{name}_url"), key)


@router.get("/projects/{pid}/ai/sources")
def get_sources(pid: str) -> list[dict[str, Any]]:
    projects.get_project(pid)
    return writer.list_sources(pid)


@router.post("/projects/{pid}/ai/sources")
async def add_source(pid: str, kind: str = Form(...), text: str | None = Form(None), uri: str | None = Form(None),
                     title: str | None = Form(None), file: UploadFile | None = File(None)) -> dict[str, Any]:
    projects.get_project(pid)
    if kind == "topic":
        if not (text or "").strip():
            raise PodsmithError("VALIDATION_ERROR", "Write a topic or brief", 422)
        return writer.add_source(pid, "topic", title or (text or "")[:60], text or "")
    if kind == "url":
        if not uri:
            raise PodsmithError("VALIDATION_ERROR", "Enter a URL", 422)
        src = writer.add_source(pid, "url", uri, "", uri=uri, status="pending")
        queue.enqueue("ingest_source", {"source_id": src["id"]}, project_id=pid, ref_id=src["id"], priority=2)
        return src
    if kind == "file":
        if file is None:
            raise PodsmithError("VALIDATION_ERROR", "Choose a file", 422)
        data = await file.read()
        try:
            content = ingest.file_text(file.filename or "file.txt", data)
            return writer.add_source(pid, "file", file.filename or "Document", content, uri=file.filename)
        except PodsmithError as e:
            return writer.add_source(pid, "file", file.filename or "Document", "", uri=file.filename, status="error",
                                     error=e.message)
    raise PodsmithError("VALIDATION_ERROR", "kind must be topic, url or file", 422)


@router.patch("/projects/{pid}/ai/sources/{sid}")
def patch_source(pid: str, sid: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    fields = {k: v for k, v in body.items() if k in ("title", "text")}
    if "text" in fields:
        fields["status"] = "ok"
        fields["error"] = None
    return writer.update_source(sid, **fields)


@router.delete("/projects/{pid}/ai/sources/{sid}")
def del_source(pid: str, sid: str) -> dict[str, Any]:
    writer.delete_source(sid)
    return ok()


@router.get("/projects/{pid}/ai/run")
def get_run(pid: str) -> dict[str, Any] | None:
    return writer.latest_run(pid)


@router.post("/projects/{pid}/ai/outline")
def outline(pid: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    projects.get_project(pid)
    llm = seed.get_setting("llm", {})
    provider = body.get("provider") or llm.get("provider", "claude")
    if provider not in ("claude", *writer.LOCAL_PROVIDERS):
        raise PodsmithError("VALIDATION_ERROR", f"Unknown writer '{provider}'", 422)
    model = body.get("model") or (llm.get(f"{provider}_model") if provider in writer.LOCAL_PROVIDERS
                                  else llm.get("claude_model", "claude-opus-5-5"))
    if provider == "claude" and not services().cfg.anthropic_api_key:
        import os

        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise PodsmithError("NO_API_KEY", "Add your Anthropic API key in Settings → AI script writer, or switch to a local writer.", 400)
    if provider == "unsloth" and not services().cfg.unsloth_api_key:
        raise PodsmithError("NO_API_KEY", "Add your Unsloth Studio API key in Settings → AI script writer "
                                          "(create one in Unsloth Studio → Settings → API).", 400)
    params = {k: body[k] for k in ("preset", "minutes", "tone", "audience", "australian", "topic", "extra", "intro_outro")
              if k in body and body[k] is not None}
    run = writer.create_run(pid, provider, model or "", params)
    job_id = queue.enqueue("ai_outline", {"run_id": run["id"]}, project_id=pid, ref_id=run["id"], priority=3)
    return {"run_id": run["id"], "job_id": job_id}


@router.put("/projects/{pid}/ai/outline")
def save_outline(pid: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    from ..ai.schemas import Outline

    run = writer.get_run(body["run_id"])
    if run["project_id"] != pid:
        raise PodsmithError("VALIDATION_ERROR", "run does not belong to this project", 400)
    outline_obj = Outline.model_validate(body["outline"])
    writer.update_run(run["id"], outline=outline_obj.model_dump(), status="outlined")
    return writer.get_run(run["id"])


@router.post("/projects/{pid}/ai/script")
def script(pid: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    run = writer.get_run(body["run_id"])
    job_id = queue.enqueue("ai_script", {"run_id": run["id"], "segment_ids": body.get("segment_ids"),
                                         "instruction": body.get("instruction")}, project_id=pid, ref_id=run["id"], priority=3)
    return {"job_id": job_id}
