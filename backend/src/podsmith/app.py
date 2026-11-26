"""FastAPI application factory."""

from __future__ import annotations

import asyncio
import importlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import services as services_mod
from .config import Config
from .db import database, seed
from .errors import PodsmithError
from .events import bus
from .jobs.scheduler import Scheduler

log = logging.getLogger("podsmith.app")

HANDLER_MODULES = [
    "install", "selftest", "synthesize", "voices", "mix", "export", "ai", "audition", "scene", "video",
    "sequence", "images",
]
ROUTER_MODULES = [
    "system", "engines", "jobs", "voices", "projects", "lines", "assets", "ai", "export", "audition", "scenes",
    "video", "sequences", "characters", "images",
]
OPEN_PATHS = {"/api/v1/health"}


def _auto_eject_minutes() -> float:
    return float(seed.get_setting("gpu", {}).get("auto_eject_min") or 0)


def _gpu_work_pending() -> bool:
    from .jobs import queue

    gpu_types = set(queue.lane_types("gpu")) | {"video_render", "sequence_render", "sequence_picture",
                                                "image_generate"}
    return any(j["type"] in gpu_types for j in queue.list_jobs(status="queued,running", limit=500))


def _load_handlers() -> None:
    for name in HANDLER_MODULES:
        try:
            importlib.import_module(f"podsmith.jobs.handlers.{name}")
        except ModuleNotFoundError as e:
            if e.name != f"podsmith.jobs.handlers.{name}":
                raise


def create_app(cfg: Config, start_scheduler: bool = True) -> FastAPI:
    cfg.ensure_dirs()
    database.init(cfg.db_path)
    seed.seed()
    services = services_mod.init(cfg)
    _load_handlers()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        bus.bind_loop(asyncio.get_running_loop())
        try:
            from .backup import purge

            purged = purge(cfg.data_dir)
            if any(purged.values()):
                log.info("purged soft-deleted items: %s", purged)
        except Exception:
            log.exception("purge failed")
        if start_scheduler:
            services.scheduler = Scheduler(services)
            services.scheduler.start()
            services.gpu.start_idle_watch(_auto_eject_minutes, _gpu_work_pending)
        yield
        services.gpu.stop_idle_watch()
        if services.scheduler:
            services.scheduler.stop()
        services.registry.stop_all()

    app = FastAPI(title="Podsmith", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^(http://(localhost|127\.0\.0\.1)(:\d+)?|null|file://.*)$",
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def auth(request: Request, call_next):  # type: ignore[no-untyped-def]
        path = request.url.path
        if request.method == "OPTIONS" or path in OPEN_PATHS or not path.startswith("/api/"):
            return await call_next(request)
        header = request.headers.get("authorization", "")
        token = header[7:] if header.lower().startswith("bearer ") else request.query_params.get("token")
        if token != cfg.token:
            return JSONResponse({"error": {"code": "UNAUTHORIZED", "message": "Invalid token"}}, status_code=401)
        return await call_next(request)

    @app.exception_handler(PodsmithError)
    async def on_podsmith_error(_r: Request, exc: PodsmithError) -> JSONResponse:
        return JSONResponse(exc.envelope(), status_code=exc.http_status)

    @app.exception_handler(RequestValidationError)
    async def on_validation(_r: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            {"error": {"code": "VALIDATION_ERROR", "message": "Invalid request", "details": {"errors": exc.errors()}}},
            status_code=422,
        )

    @app.exception_handler(Exception)
    async def on_unhandled(_r: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error")
        return JSONResponse({"error": {"code": "INTERNAL", "message": f"{type(exc).__name__}: {exc}"}}, status_code=500)

    for name in ROUTER_MODULES:
        try:
            mod = importlib.import_module(f"podsmith.api.{name}")
        except ModuleNotFoundError as e:
            if e.name != f"podsmith.api.{name}":
                raise
            continue
        app.include_router(mod.router, prefix="/api/v1")

    # websocket auth is checked in the route via query token
    @app.middleware("http")
    async def no_cache(request: Request, call_next):  # type: ignore[no-untyped-def]
        resp = await call_next(request)
        if request.url.path.startswith("/api/v1/") and "/files/" not in request.url.path:
            resp.headers["Cache-Control"] = "no-store"
        return resp

    return app
