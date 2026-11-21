"""Provider interface for the AI script writer."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


@dataclass
class Prompt:
    system: str
    prefix: str  # stable, cacheable (brief + sources)
    task: str  # varies per call


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0
    calls: list[dict[str, Any]] = field(default_factory=list)

    def add(self, **u: int) -> None:
        for k, v in u.items():
            setattr(self, k, getattr(self, k) + int(v or 0))
        self.calls.append(dict(u))


class Provider(Protocol):
    name: str
    model: str

    def generate(self, prompt: Prompt, schema: type[T], max_tokens: int, progress: Callable[[int], None] | None,
                 usage: Usage) -> T: ...
