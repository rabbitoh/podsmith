"""LM Studio / Unsloth Studio provider against a fake OpenAI-compatible server (httpx.MockTransport, no network)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from conftest import Api

from podsmith.ai.providers import openai_compat
from podsmith.ai.providers.base import Prompt, Usage
from podsmith.ai.providers.openai_compat import OpenAICompatProvider, extract_json, normalize_url
from podsmith.ai.schemas import Outline
from podsmith.errors import PodsmithError

OUTLINE = {"title": "Flat whites", "summary": "Coffee chat", "segments": [
    {"id": "seg1", "title": "Origins", "goal": "history", "key_points": ["Melbourne"], "target_minutes": 1,
     "speakers": ["MIA"]}]}
PROMPT = Prompt("system", "Cast (use these exact keys):\n- MIA", "Create an outline.")


def _sse(text: str, *, think: str = "", usage: bool = True) -> bytes:
    events: list[dict[str, Any]] = []
    if think:
        events.append({"choices": [{"delta": {"reasoning_content": think}}]})
    for i in range(0, len(text), 20):
        events.append({"choices": [{"delta": {"content": text[i:i + 20]}, "finish_reason": None}]})
    events.append({"choices": [{"delta": {}, "finish_reason": "stop"}]})
    if usage:
        events.append({"choices": [], "usage": {"prompt_tokens": 120, "completion_tokens": 40}})
    return ("".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n").encode()


class FakeServer:
    """Records requests; ``reject_formats`` makes it 400 on those response_format types (as an undocumented server might)."""

    def __init__(self, reply: str | list[str], *, reject_formats: tuple[str, ...] = (), key: str | None = None) -> None:
        self.replies = [reply] if isinstance(reply, str) else list(reply)
        self.reject = reject_formats
        self.key = key
        self.requests: list[dict[str, Any]] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        if self.key and req.headers.get("authorization") != f"Bearer {self.key}":
            return httpx.Response(401, json={"error": "bad key"})
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"object": "list", "data": [
                {"id": "text-embedding-nomic", "object": "model"},
                {"id": "zeta-7b", "object": "model"},
                {"id": "qwen3-14b", "object": "model", "loaded": True}]})
        body = json.loads(req.content)
        self.requests.append(body)
        fmt = (body.get("response_format") or {}).get("type")
        if fmt in self.reject:
            return httpx.Response(400, json={"error": f"response_format {fmt} not supported"})
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return httpx.Response(200, content=_sse(reply, think="hmm"), headers={"content-type": "text/event-stream"})


def test_normalize_url() -> None:
    fl = openai_compat.FLAVORS["lmstudio"]
    assert normalize_url("", fl) == "http://127.0.0.1:1234/v1"
    assert normalize_url("localhost:1234", fl) == "http://localhost:1234/v1"
    assert normalize_url("http://192.168.1.5:1234/v1/", fl) == "http://192.168.1.5:1234/v1"


def test_extract_json_strips_think_and_fences() -> None:
    assert extract_json('<think>plan</think>\n```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('Sure! {"a": {"b": 2}} hope that helps') == {"a": {"b": 2}}


def test_lmstudio_json_schema_streaming_and_usage() -> None:
    srv = FakeServer(json.dumps(OUTLINE))
    p = OpenAICompatProvider("lmstudio", None, "qwen3-14b", transport=httpx.MockTransport(srv))
    usage, seen = Usage(), []
    out = p.generate(PROMPT, Outline, 4000, seen.append, usage)
    assert out.segments[0].title == "Origins"
    req = srv.requests[0]
    assert req["model"] == "qwen3-14b" and req["stream"] is True and req["max_tokens"] == 4000
    assert req["response_format"]["type"] == "json_schema"
    assert req["response_format"]["json_schema"]["schema"]["title"] == "Outline"
    assert usage.input_tokens == 120 and usage.output_tokens == 40
    assert seen and seen[-1] >= len(json.dumps(OUTLINE))  # progress counts reasoning + content


def test_unsloth_steps_down_formats_and_sends_key() -> None:
    srv = FakeServer("```json\n" + json.dumps(OUTLINE) + "\n```", reject_formats=("json_schema", "json_object"),
                     key="sk-unsloth-abc")
    p = OpenAICompatProvider("unsloth", "http://localhost:8888", "unsloth/gemma", "sk-unsloth-abc",
                             transport=httpx.MockTransport(srv))
    out = p.generate(PROMPT, Outline, 4000, None, Usage())
    assert out.title == "Flat whites"
    assert [(r.get("response_format") or {}).get("type") for r in srv.requests] == ["json_schema", "json_object", None]
    assert "JSON schema for your answer" in srv.requests[-1]["messages"][1]["content"]


def test_invalid_json_retries_once_then_errors() -> None:
    srv = FakeServer(["not json", json.dumps(OUTLINE)])
    p = OpenAICompatProvider("lmstudio", None, "m", transport=httpx.MockTransport(srv))
    assert p.generate(PROMPT, Outline, 4000, None, Usage()).title == "Flat whites"
    assert "invalid JSON" in srv.requests[1]["messages"][-1]["content"]

    bad = OpenAICompatProvider("lmstudio", None, "m", transport=httpx.MockTransport(FakeServer("nope")))
    with pytest.raises(PodsmithError) as e:
        bad.generate(PROMPT, Outline, 4000, None, Usage())
    assert e.value.code == "AI_BAD_OUTPUT"


def test_errors_are_friendly() -> None:
    with pytest.raises(PodsmithError) as e:
        OpenAICompatProvider("unsloth", None, "m", None)
    assert e.value.code == "NO_API_KEY"
    with pytest.raises(PodsmithError) as e:
        OpenAICompatProvider("lmstudio", None, "")
    assert e.value.code == "NO_LOCAL_MODEL"

    p = OpenAICompatProvider("unsloth", None, "m", "wrong", transport=httpx.MockTransport(FakeServer("{}", key="right")))
    with pytest.raises(PodsmithError) as e:
        p.generate(PROMPT, Outline, 100, None, Usage())
    assert e.value.code == "API_AUTH" and "Settings → API" in e.value.message

    def refuse(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=req)

    with pytest.raises(PodsmithError) as e:
        openai_compat.list_models("lmstudio", None, None, transport=httpx.MockTransport(refuse))
    assert e.value.code == "LOCAL_LLM_UNREACHABLE" and "LM Studio is not running" in e.value.message


def test_list_models_hides_embeddings_and_puts_loaded_first() -> None:
    models = openai_compat.list_models("lmstudio", None, None, transport=httpx.MockTransport(FakeServer("{}")))
    assert [m["name"] for m in models] == ["qwen3-14b", "zeta-7b"]


def test_outline_route_accepts_local_writers(api: Api) -> None:
    pid = api.post("/projects", {"name": "x", "type": "podcast", "speakers": [{"name": "MIA"}]})["id"]
    r = api.raw("POST", f"/projects/{pid}/ai/outline", json={"provider": "unsloth", "model": "m", "minutes": 1})
    assert r.status_code == 400 and r.json()["error"]["code"] == "NO_API_KEY"
    r = api.raw("POST", f"/projects/{pid}/ai/outline", json={"provider": "gpt", "minutes": 1})
    assert r.status_code == 422
    llm = api.get("/settings")["llm"]
    assert llm["lmstudio_url"] == "http://127.0.0.1:1234/v1" and llm["unsloth_url"] == "http://127.0.0.1:8888/v1"


def test_saved_llm_settings_pick_up_new_provider_defaults(api: Api) -> None:
    api.put("/settings", {"llm": {"provider": "ollama", "ollama_model": "qwen", "ollama_host": "http://h:1"}})
    llm = api.get("/settings")["llm"]
    assert llm["provider"] == "ollama" and llm["ollama_model"] == "qwen"
    assert llm["lmstudio_model"] == "" and llm["unsloth_url"] == "http://127.0.0.1:8888/v1"
