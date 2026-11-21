"""Shared API helpers."""

from __future__ import annotations

from typing import Any

from ..services import Services, get


def services() -> Services:
    return get()


def ok(**extra: Any) -> dict[str, Any]:
    return {"ok": True, **extra}
