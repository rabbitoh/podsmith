"""Health, settings, files, GPU, WebSocket and shutdown routes."""

from __future__ import annotations

import asyncio
import os
import threading
import time
from typing import Any

from fastapi import APIRouter, Body, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

from .. import __version__, files
from ..audio import ffmpeg
from ..db import seed
from ..engines.gpu_manager import query_gpu
from ..events import bus
from .deps import ok, services

router = APIRouter()
_GPU_CACHE: dict[str, Any] = {"t": 0.0, "v": None}


def _gpu() -> dict[str, Any] | None:
    if time.time() - _GPU_CACHE["t"] > 5:
        _GPU_CACHE["v"] = query_gpu()
        _GPU_CACHE["t"] = time.time()
    return _GPU_CACHE["v"]


@router.get("/health")
def health() -> dict[str, Any]:
    s = services()
    return {
        "status": "ok",
        "version": __version__,
        "data_dir": str(s.cfg.data_dir),
        "gpu": _gpu(),
        "ffmpeg": ffmpeg.find_ffmpeg() is not None,
        "ffmpeg_version": ffmpeg.version() if ffmpeg.find_ffmpeg() else None,
        "anthropic_key": bool(s.cfg.anthropic_api_key),
        "first_run_complete": bool(seed.get_setting("first_run_complete", False)),
    }


@router.post("/shutdown")
def shutdown() -> dict[str, Any]:
    s = services()

    def stop() -> None:
        time.sleep(0.2)
        if s.scheduler:
            s.scheduler.stop()
        s.registry.stop_all()
        os._exit(0)

    threading.Thread(target=stop, daemon=True).start()
    return ok()


@router.get("/settings")
def get_settings() -> dict[str, Any]:
    data = seed.all_settings()
    data.pop("engine_state", None)
    return data


@router.put("/settings")
def put_settings(values: dict[str, Any] = Body(...)) -> dict[str, Any]:
    values.pop("engine_state", None)
    seed.put_settings(values)
    if "ffmpeg_path" in values:
        ffmpeg.set_override(values["ffmpeg_path"] or None)
    return get_settings()


@router.post("/secrets/anthropic")
def set_anthropic_key(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Electron main passes the decrypted key here after the user saves it (never persisted by the backend)."""
    key = (body.get("key") or "").strip() or None
    services().cfg.anthropic_api_key = key
    return ok(anthropic_key=bool(key))


@router.post("/secrets/unsloth")
def set_unsloth_key(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Unsloth Studio API key (sk-unsloth-…), same handling as the Anthropic key."""
    key = (body.get("key") or "").strip() or None
    services().cfg.unsloth_api_key = key
    return ok(unsloth_key=bool(key))


@router.get("/gpu")
def gpu() -> dict[str, Any]:
    return services().gpu.snapshot()


@router.post("/system/debug-bundle")
def debug_bundle() -> dict[str, Any]:
    from ..diagnostics import write_bundle

    s = services()
    out = write_bundle(s.cfg.data_dir, s.cfg.sub("exports", "diagnostics"), health=health(), engines=s.registry.list(),
                       gpu=s.gpu.snapshot(), settings=seed.all_settings(), version=__version__)
    return {"path": str(out), "filename": out.name}


@router.get("/files/{file_id}")
def get_file(file_id: str, download: int = Query(0)) -> FileResponse:
    path, mime = files.resolve(file_id)
    if download:
        return FileResponse(path, media_type=mime, filename=path.name)
    return FileResponse(path, media_type=mime)


@router.websocket("/ws")
async def ws(socket: WebSocket) -> None:
    if socket.query_params.get("token") != services().cfg.token:
        await socket.close(code=4401)
        return
    await socket.accept()
    q = bus.subscribe()
    try:
        await socket.send_json({"type": "hello", "version": __version__})
        while True:
            try:
                event = await asyncio.wait_for(q.get(), timeout=20)
                await socket.send_json(event)
            except TimeoutError:
                await socket.send_json({"type": "ping"})
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        bus.unsubscribe(q)
