"""HTTP client for a running engine worker."""

from __future__ import annotations

import contextlib
from typing import Any

import httpx
from podsmith_engine_sdk.protocol import (
    DenoiseRequest,
    DenoiseResult,
    DesignRequest,
    DialogueRequest,
    DialogueResult,
    LoadResult,
    SeparateRequest,
    SeparateResult,
    SynthRequest,
    SynthResult,
    TranscribeRequest,
    TranscribeResult,
    VadRequest,
    VadResult,
)

from ..errors import PodsmithError


class WorkerError(PodsmithError):
    def __init__(self, engine: str, code: str, message: str):
        super().__init__(f"ENGINE_{code}", f"{engine}: {message}", 502, {"engine": engine, "worker_code": code})
        self.worker_code = code


class WorkerClient:
    def __init__(self, engine_id: str, port: int, token: str):
        self.engine_id = engine_id
        self.port = port
        self._http = httpx.Client(
            base_url=f"http://127.0.0.1:{port}", headers={"x-podsmith-token": token}, timeout=httpx.Timeout(None, connect=5)
        )

    def close(self) -> None:
        self._http.close()

    def _call(self, method: str, path: str, body: Any = None, timeout: float | None = None) -> Any:
        try:
            resp = self._http.request(method, path, json=body, timeout=timeout)
        except httpx.HTTPError as e:
            raise WorkerError(self.engine_id, "UNREACHABLE", str(e)) from e
        if resp.status_code >= 400:
            try:
                err = resp.json()["error"]
                raise WorkerError(self.engine_id, err.get("code", "INTERNAL"), err.get("message", resp.text))
            except (ValueError, KeyError):
                raise WorkerError(self.engine_id, "INTERNAL", resp.text) from None
        return resp.json()

    def health(self, timeout: float = 3) -> dict[str, Any]:
        return self._call("GET", "/health", timeout=timeout)

    def manifest(self) -> dict[str, Any]:
        return self._call("GET", "/manifest", timeout=10)

    def load(self, model: str | None) -> LoadResult:
        return LoadResult.model_validate(self._call("POST", "/load", {"model": model}))

    def unload(self, model: str | None) -> dict[str, Any]:
        return self._call("POST", "/unload", {"model": model}, timeout=60)

    def synthesize(self, req: SynthRequest) -> SynthResult:
        return SynthResult.model_validate(self._call("POST", "/synthesize", req.model_dump()))

    def synthesize_batch(self, items: list[SynthRequest]) -> list[SynthResult]:
        body = {"items": [i.model_dump() for i in items]}
        return [SynthResult.model_validate(r) for r in self._call("POST", "/synthesize_batch", body)]

    def design(self, req: DesignRequest) -> list[SynthResult]:
        return [SynthResult.model_validate(r) for r in self._call("POST", "/design", req.model_dump())]

    def dialogue(self, req: DialogueRequest) -> DialogueResult:
        return DialogueResult.model_validate(self._call("POST", "/dialogue", req.model_dump()))

    def transcribe(self, req: TranscribeRequest) -> TranscribeResult:
        return TranscribeResult.model_validate(self._call("POST", "/transcribe", req.model_dump()))

    def separate(self, req: SeparateRequest) -> SeparateResult:
        return SeparateResult.model_validate(self._call("POST", "/separate", req.model_dump()))

    def denoise(self, req: DenoiseRequest) -> DenoiseResult:
        return DenoiseResult.model_validate(self._call("POST", "/denoise", req.model_dump()))

    def vad(self, req: VadRequest) -> VadResult:
        return VadResult.model_validate(self._call("POST", "/vad", req.model_dump()))

    def shutdown(self) -> None:
        with contextlib.suppress(httpx.HTTPError):
            self._http.post("/shutdown", timeout=2)
