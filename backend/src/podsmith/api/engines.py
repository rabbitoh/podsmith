"""Engine registry, install, self-test routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from ..jobs import queue
from .deps import ok, services

router = APIRouter(prefix="/engines")


@router.get("")
def list_engines() -> list[dict[str, Any]]:
    s = services()
    loaded = s.gpu.snapshot()["loaded"]
    out = s.registry.list()
    for e in out:
        e["loaded_models"] = [x["model"] for x in loaded if x["engine"] == e["id"]]  # type: ignore[index]
    return out


@router.get("/{engine_id}")
def get_engine(engine_id: str) -> dict[str, Any]:
    return services().registry.describe(engine_id)


@router.post("/{engine_id}/install")
def install(engine_id: str) -> dict[str, Any]:
    services().registry.get(engine_id)
    job_id = queue.enqueue("install_engine", {"engine": engine_id}, ref_id=engine_id, priority=3)
    return {"job_id": job_id}


@router.post("/{engine_id}/selftest")
def selftest(engine_id: str) -> dict[str, Any]:
    services().registry.get(engine_id)
    job_id = queue.enqueue("selftest", {"engine": engine_id}, ref_id=engine_id, engine=engine_id, priority=2)
    return {"job_id": job_id}


@router.post("/{engine_id}/reset")
def reset(engine_id: str) -> dict[str, Any]:
    s = services()
    s.registry.reset_unavailable(engine_id)
    return ok(engine=s.registry.describe(engine_id))


@router.post("/{engine_id}/stop")
def stop(engine_id: str) -> dict[str, Any]:
    s = services()
    s.gpu.forget_engine(engine_id)
    s.registry.stop(engine_id)
    return ok()


@router.post("/unload-all")
def unload_all() -> dict[str, Any]:
    services().gpu.unload_all()
    return ok()


@router.post("/eject")
def eject() -> dict[str, Any]:
    """Stop all engine workers so their models and CUDA contexts leave the GPU (they restart when next needed)."""
    s = services()
    res = s.gpu.eject()
    return {**res, **s.gpu.snapshot()}
