"""Worker HTTP server: auth, routing, error envelope, GPU serialisation, ready handshake.

Usage from an engine package::

    def main() -> None:
        serve(lambda: MyAdapter())

Command line: ``<worker> --port 0 --token T --parent-pid P`` prints
``PODSMITH_WORKER_READY port=<n>`` on stdout once listening. ``<worker> --download [model ...]``
downloads weights and exits. ``<worker> --manifest`` prints the manifest JSON and exits.
"""

from __future__ import annotations

import argparse
import json
import logging
import socket
import sys
import threading
import time
import traceback
from collections.abc import Callable
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from . import watchdog
from .adapter import EngineAdapter, EngineError
from .protocol import (
    DenoiseRequest,
    DesignRequest,
    DialogueRequest,
    LoadRequest,
    SeparateRequest,
    SynthBatchRequest,
    SynthRequest,
    TranscribeRequest,
    VadRequest,
)

log = logging.getLogger("podsmith.worker")


def _classify(exc: BaseException) -> tuple[str, str]:
    if isinstance(exc, EngineError):
        return exc.code, exc.message
    text = str(exc)
    if "out of memory" in text.lower() or type(exc).__name__ == "OutOfMemoryError":
        return "OOM", text
    return "INTERNAL", f"{type(exc).__name__}: {text}"


def build_app(adapter: EngineAdapter, token: str) -> FastAPI:
    app = FastAPI(title=f"podsmith-worker-{adapter.manifest.id}")
    gpu_lock = threading.Lock()

    @app.middleware("http")
    async def auth(request: Request, call_next):  # type: ignore[no-untyped-def]
        if token and request.headers.get("x-podsmith-token") != token:
            return JSONResponse({"error": {"code": "UNAUTHORIZED", "message": "bad token"}}, status_code=401)
        return await call_next(request)

    @app.exception_handler(Exception)
    async def on_error(_request: Request, exc: Exception):  # type: ignore[no-untyped-def]
        code, message = _classify(exc)
        log.error("worker error %s: %s\n%s", code, message, traceback.format_exc())
        status = 400 if code in ("UNSUPPORTED", "BAD_REFERENCE", "BAD_REQUEST") else 500
        return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)

    def locked(fn: Callable[[], Any]) -> Any:
        with gpu_lock:
            return fn()

    @app.get("/manifest")
    def manifest() -> dict[str, Any]:
        return adapter.manifest.model_dump()

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "loaded_models": adapter.loaded_models(), "vram_used_mb": adapter.vram_used_mb()}

    @app.post("/load")
    def load(req: LoadRequest) -> dict[str, Any]:
        model = req.model or adapter.manifest.default_model
        return locked(lambda: adapter.load(model)).model_dump()

    @app.post("/unload")
    def unload(req: LoadRequest) -> dict[str, Any]:
        locked(lambda: adapter.unload(req.model))
        return {"ok": True, "vram_used_mb": adapter.vram_used_mb()}

    @app.post("/synthesize")
    def synthesize(req: SynthRequest) -> dict[str, Any]:
        return locked(lambda: adapter.synthesize(req)).model_dump()

    @app.post("/synthesize_batch")
    def synthesize_batch(req: SynthBatchRequest) -> list[dict[str, Any]]:
        return [r.model_dump() for r in locked(lambda: adapter.synthesize_batch(req.items))]

    @app.post("/design")
    def design(req: DesignRequest) -> list[dict[str, Any]]:
        return [r.model_dump() for r in locked(lambda: adapter.design(req))]

    @app.post("/dialogue")
    def dialogue(req: DialogueRequest) -> dict[str, Any]:
        return locked(lambda: adapter.dialogue(req)).model_dump()

    @app.post("/transcribe")
    def transcribe(req: TranscribeRequest) -> dict[str, Any]:
        return locked(lambda: adapter.transcribe(req)).model_dump()

    @app.post("/separate")
    def separate(req: SeparateRequest) -> dict[str, Any]:
        return locked(lambda: adapter.separate(req)).model_dump()

    @app.post("/denoise")
    def denoise(req: DenoiseRequest) -> dict[str, Any]:
        return locked(lambda: adapter.denoise(req)).model_dump()

    @app.post("/vad")
    def vad(req: VadRequest) -> dict[str, Any]:
        return locked(lambda: adapter.vad(req)).model_dump()

    @app.post("/shutdown")
    def shutdown() -> dict[str, Any]:
        threading.Thread(target=lambda: (time.sleep(0.2), _hard_exit()), daemon=True).start()
        return {"ok": True}

    adapter.extra_routes(app)
    return app


def _hard_exit() -> None:
    import os

    os._exit(0)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def serve(factory: Callable[[], EngineAdapter], argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--token", default="")
    parser.add_argument("--parent-pid", type=int, default=0)
    parser.add_argument("--download", nargs="*", default=None)
    parser.add_argument("--manifest", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    adapter = factory()

    if args.manifest:
        print(json.dumps(adapter.manifest.model_dump()))
        return
    if args.download is not None:
        adapter.download(args.download or None)
        print("PODSMITH_DOWNLOAD_DONE", flush=True)
        return

    watchdog.start(args.parent_pid)
    port = args.port or _free_port()
    app = build_app(adapter, args.token)
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)
    server = uvicorn.Server(config)

    def announce() -> None:
        while not server.started:
            time.sleep(0.05)
        print(f"PODSMITH_WORKER_READY port={port}", flush=True)

    threading.Thread(target=announce, daemon=True).start()
    server.run()
