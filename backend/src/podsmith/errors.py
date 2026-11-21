"""Application error type mapped to the JSON error envelope."""

from __future__ import annotations

from typing import Any


class PodsmithError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 400, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.details = details or {}

    def envelope(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message, "details": self.details}}


def not_found(kind: str, ident: str) -> PodsmithError:
    return PodsmithError(f"{kind.upper()}_NOT_FOUND", f"{kind} '{ident}' not found", 404)
