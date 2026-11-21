"""Claude provider (anthropic SDK 2.12.0; verified against the installed package source).

* ``client.beta.messages.stream(..., output_format=Model, output_config={"effort": ...}, betas=[...], fallbacks="default")``
  then ``stream.get_final_message().parsed_output`` (validated pydantic instance).
* Prompt caching: system prompt and the brief+sources prefix carry ``cache_control: ephemeral``; every outline/segment
  call reuses the same prefix, so later calls read from cache (verify via ``usage.cache_read_input_tokens``).
* No temperature / top_p / budget_tokens / disabled thinking (400s on current models); no assistant prefill.
* Server-side refusal fallbacks are opt-in via the ``server-side-fallback-2026-07-01`` beta.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TypeVar

import anthropic
from pydantic import BaseModel

from ...errors import PodsmithError
from .base import Prompt, Usage

log = logging.getLogger("podsmith.ai.claude")
T = TypeVar("T", bound=BaseModel)

MODELS = ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"]
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class ClaudeProvider:
    name = "claude"

    def __init__(self, api_key: str | None, model: str = "claude-opus-5-5", effort: str = "medium",
                 client: anthropic.Anthropic | None = None):
        if client is None and not api_key:
            try:
                client = anthropic.Anthropic()  # honours ANTHROPIC_API_KEY / ant auth profiles
            except Exception as e:
                raise PodsmithError("NO_API_KEY", "Add your Anthropic API key in Settings → AI script writer", 400) from e
        self.client = client or anthropic.Anthropic(api_key=api_key)
        self.model = model
        self.effort = effort

    def generate(self, prompt: Prompt, schema: type[T], max_tokens: int, progress: Callable[[int], None] | None,
                 usage: Usage) -> T:
        system = [{"type": "text", "text": prompt.system, "cache_control": {"type": "ephemeral"}}]
        messages = [{"role": "user", "content": [
            {"type": "text", "text": prompt.prefix, "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": prompt.task},
        ]}]
        try:
            with self.client.beta.messages.stream(
                model=self.model, max_tokens=max_tokens, system=system, messages=messages,  # type: ignore[arg-type]
                output_format=schema, output_config={"effort": self.effort},  # type: ignore[typeddict-item]
                betas=[FALLBACK_BETA], fallbacks="default",
            ) as stream:
                chars = 0
                for event in stream:
                    if getattr(event, "type", "") == "content_block_delta":
                        delta = getattr(event, "delta", None)
                        piece = getattr(delta, "partial_json", None) or getattr(delta, "text", None) or ""
                        chars += len(piece)
                        if progress:
                            progress(chars)
                final = stream.get_final_message()
        except anthropic.AuthenticationError as e:
            raise PodsmithError("API_AUTH", "The Anthropic API key was rejected — check it in Settings.", 401) from e
        except anthropic.RateLimitError as e:
            raise PodsmithError("API_RATE_LIMIT", "Anthropic rate limit reached — wait a minute and retry.", 429) from e
        except anthropic.APIStatusError as e:
            raise PodsmithError("API_ERROR", f"Anthropic API error {e.status_code}: {e.message}", 502) from e
        except anthropic.APIConnectionError as e:
            raise PodsmithError("API_UNREACHABLE", "Could not reach the Anthropic API — check your connection.", 502) from e

        u = final.usage
        usage.add(input_tokens=u.input_tokens, output_tokens=u.output_tokens,
                  cache_read_input_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
                  cache_creation_input_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0)
        log.info("claude call: in=%s out=%s cache_read=%s", u.input_tokens, u.output_tokens,
                 getattr(u, "cache_read_input_tokens", 0))
        if final.stop_reason == "refusal":
            details = getattr(final, "stop_details", None)
            why = getattr(details, "explanation", None) or "the request was declined"
            raise PodsmithError("AI_REFUSED", f"Claude declined this request: {why}", 422)
        if final.stop_reason == "max_tokens":
            raise PodsmithError("AI_TRUNCATED", "The script was cut off (max tokens). Try a shorter segment or regenerate.", 422)
        parsed = final.parsed_output
        if parsed is None:
            raise PodsmithError("AI_BAD_OUTPUT", "Claude returned no structured output", 502)
        return parsed  # type: ignore[return-value]
