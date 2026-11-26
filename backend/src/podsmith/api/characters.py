"""Character routes: the cast shared by every video sequence and the Images page (see video.characters). Each change returns the whole
list."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, File, UploadFile

from ..video import characters as chars
from .deps import services
from .sequences import _save_image, character_views

router = APIRouter()


def list_view() -> list[dict[str, Any]]:
    """The cast, each with where it's named (videos, and how many library pictures)."""
    used = chars.usage(chars.list_all())
    return [{**c, "used_in": used.get(c["id"], {"videos": [], "pictures": 0})} for c in character_views()]


@router.get("/characters")
def list_characters() -> list[dict[str, Any]]:
    return list_view()


@router.post("/characters")
def create_character(body: dict[str, Any] = Body(...)) -> list[dict[str, Any]]:
    chars.create(body.get("name"), str(body.get("description") or ""))
    return list_view()


@router.put("/characters/{cid}")
def put_character(cid: str, body: dict[str, Any] = Body(...)) -> list[dict[str, Any]]:
    chars.update(cid, body)
    return list_view()


@router.delete("/characters/{cid}")
def delete_character(cid: str) -> list[dict[str, Any]]:
    chars.delete(cid, services().cfg.data_dir)
    return list_view()


@router.post("/characters/{cid}/image")
async def upload_character_image(cid: str, file: UploadFile = File(...)) -> list[dict[str, Any]]:
    chars.get(cid)
    chars.set_image(cid, await _save_image(file, chars.folder(services().cfg.data_dir, cid)))
    return list_view()


@router.delete("/characters/{cid}/image")
def delete_character_image(cid: str) -> list[dict[str, Any]]:
    chars.set_image(cid, None)
    return list_view()
