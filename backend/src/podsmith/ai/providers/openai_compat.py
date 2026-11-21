"""OpenAI-compatible local servers: LM Studio and Unsloth Studio.

Both expose ``/v1/models`` and ``/v1/chat/completions`` (SSE streaming). Structured output:

* LM Studio documents ``response_format={"type": "json_schema", "json_schema": {...}}`` (grammar-constrained).
* Unsloth Studio does not document ``response_format``. We try ``json_schema`` first, step down to ``json_object``
  and then to plain prompting if the server rejects the field (HTTP 400/422), and always validate with pydantic.

Unsloth Studio needs ``Authorization: Bearer sk-unsloth-…`` (Settings → API in Studio); LM Studio ignores the header.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from ...errors import PodsmithError
from .base import Prompt, Usage

log = logging.getLogger("podsmith.ai.openai_compat")
T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True)
class Flavor:
    name: str
    label: str
    default_url: str
    needs_key: bool


FLAVORS: dict[str, Flavor] = {
    "lmstudio": Flavor("lmstudio", "LM Studio", "http://127.0.0.1:1234/v1", needs_key=False),
    "unsloth": Flavor("unsloth", "Unsloth Studio", "http://127.0.0.1:8888/v1", needs_key=True),
}

# Most capable first; we step down when a server rejects a response_format type.
FORMAT_MODES: tuple[str | None, ...] = ("json_schema", "json_object", None)
THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def flavor(name: str) -> Flavor:
    try:
        return FLAVORS[name]
    except KeyError:
        raise PodsmithError("VALIDATION_ERROR", f"Unknown local writer '{name}'", 422) from None


def normalize_url(url: str | None, fl: Flavor) -> str:
    """Accept ``localhost:1234``, ``http://host:1234`` or ``http://host:1234/v1``; return ``…/v1`` without a slash."""
    u = (url or "").strip().rstrip("/") or fl.default_url
    if "://" not in u:
        u = "http://" + u
    if not u.endswith("/v1"):
        u += "/v1"
    return u


def _headers(api_key: str | None) -> dict[str, str]:
    return {"Authorization": f"Bearer {api_key}"} if api_key else {}


def _http_error(fl: Flavor, url: str, e: Exception) -> PodsmithError:
    if isinstance(e, httpx.HTTPStatusError):
        code = e.response.status_code
        if code in (401, 403):
            hint = " Create a key in Unsloth Studio → Settings → API and paste it in Podsmith's Settings." if fl.needs_key else ""
            return PodsmithError("API_AUTH", f"{fl.label} rejected the request (HTTP {code}).{hint}", 401)
        body = e.response.text[:300]
        return PodsmithError("LOCAL_LLM_ERROR", f"{fl.label} error {code}: {body}", 502)
    if isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout)):
        return PodsmithError("LOCAL_LLM_UNREACHABLE",
                             f"{fl.label} is not running at {url}. Start its server, load a model and retry.", 502)
    return PodsmithError("LOCAL_LLM_ERROR", f"{fl.label} error: {e}", 502)


def list_models(name: str, url: str | None, api_key: str | None,
                transport: httpx.BaseTransport | None = None) -> list[dict[str, Any]]:
    fl = flavor(name)
    base = normalize_url(url, fl)
    try:
        with httpx.Client(timeout=5, transport=transport) as c:
            r = c.get(f"{base}/models", headers=_headers(api_key))
            r.raise_for_status()
            data = r.json().get("data") or []
    except Exception as e:
        raise _http_error(fl, base, e) from e
    out = []
    for m in data:
        mid = m.get("id")
        if not mid or "embed" in mid.lower():  # LM Studio lists embedding models alongside LLMs
            continue
        out.append({"name": mid, "loaded": m.get("loaded")})
    out.sort(key=lambda m: (m["loaded"] is not True, m["name"].lower()))
    return out


def extract_json(raw: str) -> Any:
    """Drop reasoning blocks and code fences, then parse the outermost JSON object."""
    text = THINK_RE.sub("", raw).strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", text).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise
        return json.loads(text[start:end + 1])


class OpenAICompatProvider:
    def __init__(self, name: str, url: str | None, model: str, api_key: str | None = None,
                 transport: httpx.BaseTransport | None = None):
        self.flavor = flavor(name)
        self.name = name
        if not model:
            raise PodsmithError("NO_LOCAL_MODEL", f"Choose a {self.flavor.label} model in Settings → AI script writer", 400)
        if self.flavor.needs_key and not api_key:
            raise PodsmithError("NO_API_KEY", f"Add your {self.flavor.label} API key in Settings → AI script writer "
                                              "(create one in Unsloth Studio → Settings → API).", 400)
        self.base = normalize_url(url, self.flavor)
        self.model = model
        self.api_key = api_key
        self.client = httpx.Client(timeout=httpx.Timeout(1800, connect=5), transport=transport)

    def _body(self, prompt: Prompt, schema: type[T], max_tokens: int, mode: str | None,
              extra: list[dict[str, str]]) -> dict[str, Any]:
        user = prompt.prefix + "\n\n" + prompt.task
        if mode != "json_schema":  # the server will not enforce the shape, so show it to the model
            user += "\n\nJSON schema for your answer:\n" + json.dumps(schema.model_json_schema())
        user += "\n\nRespond only with JSON matching the required schema."
        body: dict[str, Any] = {
            "model": self.model, "max_tokens": max_tokens, "stream": True, "stream_options": {"include_usage": True},
            "messages": [{"role": "system", "content": prompt.system}, {"role": "user", "content": user}, *extra],
        }
        if mode == "json_schema":
            body["response_format"] = {"type": "json_schema", "json_schema": {
                "name": schema.__name__, "strict": True, "schema": schema.model_json_schema()}}
        elif mode == "json_object":
            body["response_format"] = {"type": "json_object"}
        return body

    def _stream(self, body: dict[str, Any], progress: Callable[[int], None] | None, usage: Usage) -> Iterator[str]:
        chars = 0
        with self.client.stream("POST", f"{self.base}/chat/completions", json=body, headers=_headers(self.api_key)) as r:
            if r.status_code >= 400:
                r.read()
                r.raise_for_status()
            for line in r.iter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    evt = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if evt.get("error"):
                    raise PodsmithError("LOCAL_LLM_ERROR", f"{self.flavor.label}: {evt['error']}", 502)
                if evt.get("usage"):
                    u = evt["usage"]
                    usage.add(input_tokens=u.get("prompt_tokens") or 0, output_tokens=u.get("completion_tokens") or 0)
                for choice in evt.get("choices") or []:
                    delta = choice.get("delta") or {}
                    thinking = delta.get("reasoning_content") or delta.get("reasoning") or ""
                    piece = delta.get("content") or ""
                    chars += len(thinking) + len(piece)
                    if progress and (thinking or piece):
                        progress(chars)
                    if piece:
                        yield piece
                    if choice.get("finish_reason") == "length":
                        raise PodsmithError("AI_TRUNCATED", "The script was cut off (max tokens or the model's context "
                                                            f"length in {self.flavor.label}). Try a shorter segment, "
                                                            "or raise the context length when loading the model.", 422)

    def generate(self, prompt: Prompt, schema: type[T], max_tokens: int, progress: Callable[[int], None] | None,
                 usage: Usage) -> T:
        modes = list(FORMAT_MODES)
        extra: list[dict[str, str]] = []
        last_err = ""
        attempts = 0
        while attempts < 2 and modes:
            mode = modes[0]
            try:
                raw = "".join(self._stream(self._body(prompt, schema, max_tokens, mode, extra), progress, usage))
                return schema.model_validate(extract_json(raw))
            except httpx.HTTPStatusError as e:
                if e.response.status_code in (400, 422) and len(modes) > 1:
                    log.info("%s rejected response_format=%s (%s); stepping down", self.name, mode, e.response.text[:200])
                    modes.pop(0)
                    continue
                raise _http_error(self.flavor, self.base, e) from e
            except (ValidationError, json.JSONDecodeError) as e:
                attempts += 1
                last_err = str(e)[:500]
                log.warning("%s output invalid (attempt %s): %s", self.name, attempts, last_err)
                extra = [{"role": "user", "content": f"Your previous answer was invalid JSON for the schema ({last_err}). Try again."}]
            except PodsmithError:
                raise
            except Exception as e:
                raise _http_error(self.flavor, self.base, e) from e
        raise PodsmithError("AI_BAD_OUTPUT", f"The local model did not return valid JSON: {last_err}", 502)
