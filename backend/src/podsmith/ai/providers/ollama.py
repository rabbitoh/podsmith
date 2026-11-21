"""Ollama provider (local LLM). Schema-constrained JSON via ``format=<json schema>``; validated with pydantic."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from ...errors import PodsmithError
from .base import Prompt, Usage

log = logging.getLogger("podsmith.ai.ollama")
T = TypeVar("T", bound=BaseModel)


def list_models(host: str) -> list[dict[str, Any]]:
    import ollama

    try:
        res = ollama.Client(host=host, timeout=5).list()
    except Exception as e:
        raise PodsmithError("OLLAMA_UNREACHABLE", f"Ollama is not running at {host}. Start Ollama and retry.", 502) from e
    out = []
    for m in res["models"]:
        out.append({"name": m["model"], "size_gb": round((m.get("size") or 0) / 1e9, 1),
                    "parameter_size": (m.get("details") or {}).get("parameter_size")})
    return out


class OllamaProvider:
    name = "ollama"

    def __init__(self, host: str, model: str):
        if not model:
            raise PodsmithError("NO_OLLAMA_MODEL", "Choose an Ollama model in Settings → AI script writer", 400)
        import ollama

        self.client = ollama.Client(host=host, timeout=1800)
        self.model = model
        self.host = host

    def generate(self, prompt: Prompt, schema: type[T], max_tokens: int, progress: Callable[[int], None] | None,
                 usage: Usage) -> T:
        messages = [{"role": "system", "content": prompt.system},
                    {"role": "user", "content": prompt.prefix + "\n\n" + prompt.task +
                     "\n\nRespond only with JSON matching the required schema."}]
        last_err = ""
        for attempt in range(2):
            try:
                chunks: list[str] = []
                for part in self.client.chat(model=self.model, messages=messages, format=schema.model_json_schema(),
                                             options={"num_ctx": 32768, "num_predict": max_tokens}, keep_alive=0,
                                             stream=True):
                    piece = part["message"]["content"]
                    chunks.append(piece)
                    if progress:
                        progress(sum(len(c) for c in chunks))
                    if part.get("done"):
                        usage.add(input_tokens=part.get("prompt_eval_count") or 0, output_tokens=part.get("eval_count") or 0)
                raw = "".join(chunks)
                return schema.model_validate(json.loads(raw))
            except (ValidationError, json.JSONDecodeError) as e:
                last_err = str(e)[:500]
                log.warning("ollama output invalid (attempt %s): %s", attempt + 1, last_err)
                messages.append({"role": "user", "content": f"Your previous answer was invalid JSON for the schema ({last_err}). Try again."})
            except Exception as e:
                raise PodsmithError("OLLAMA_ERROR", f"Ollama error: {e}", 502) from e
        raise PodsmithError("AI_BAD_OUTPUT", f"The local model did not return valid JSON: {last_err}", 502)
