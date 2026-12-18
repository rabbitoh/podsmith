"""Characters for video sequences: @Name in prompts, the shared cast, and shots' starting pictures made with Qwen
Image (against the fake ComfyUI from test_video)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from conftest import Api
from test_video import FakeComfy, _png

from podsmith.db import database
from podsmith.db.database import now_iso
from podsmith.video import characters as chars
from podsmith.video import qwen
from podsmith.video import sequence as sq
from podsmith.video.comfy import ComfyClient


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeComfy:
    f = FakeComfy(tmp_path)
    monkeypatch.setattr(sq, "ComfyClient", lambda url: ComfyClient(url, transport=httpx.MockTransport(f)))
    return f


def _cast(tmp_path: Path) -> list[dict[str, Any]]:
    img = tmp_path / "mara.png"
    img.write_bytes(b"png")
    return [{"name": "Mara", "description": "woman in her 30s, short red hair", "image_path": str(img)},
            {"name": "Old Tom", "description": "", "image_path": str(tmp_path / "missing.png")},
            {"name": "Tom", "description": "a grey cat", "image_path": None}]


def test_mentions_expand_once_with_the_description(tmp_path: Path) -> None:
    cast = _cast(tmp_path)
    text = "@mara waves at @Old Tom while @Tom sleeps; @Mara laughs. @Bob's hat"
    assert [c["name"] for c in chars.mentioned(text, cast)] == ["Mara", "Old Tom", "Tom"]  # longest name wins
    assert chars.expand(text, cast) == ("Mara (woman in her 30s, short red hair) waves at Old Tom while Tom (a grey "
                                        "cat) sleeps; Mara laughs. Bob's hat")
    assert chars.expand("no characters here", cast) == "no characters here"
    assert chars.expand("@Tomato soup", cast) == "Tomato soup"  # not a name: the @ goes, nothing else


def test_picture_prompt_introduces_characters_with_pictures(tmp_path: Path) -> None:
    cast = _cast(tmp_path)
    prompt, refs = chars.picture_prompt("@Mara and @Tom on a sofa", cast, "35 mm film")
    assert refs == [Path(cast[0]["image_path"])]  # Tom has no picture: described in words instead
    # the scene first (Tom described in words), then Mara named by her picture, for her look only
    assert prompt == ("Mara and Tom (a grey cat) on a sofa\n\n35 mm film\n\nMara is the character in <image1>. "
                      "Use their picture only for how they look (face, hair and clothes), not for their pose or "
                      "background: show them acting out this scene in one new picture.")
    two = dict(cast[2], image_path=cast[0]["image_path"])  # Tom with a picture too
    prompt, _ = chars.picture_prompt("@Tom pours @Mara a coffee", [cast[0], two], first=2)
    assert prompt.startswith("Tom pours Mara a coffee\n\nTom is the character in <image2> and Mara is the character "
                             "in <image3>. Use their pictures only")
    assert prompt.endswith("acting out this scene together in one new picture.")
    assert chars.picture_prompt("a quiet beach at dawn", cast) == ("a quiet beach at dawn", [])


def test_qwen_graph_and_canvas() -> None:
    assert qwen.canvas(1280, 704) == (1376, 768) and qwen.canvas(768, 768) == (1024, 1024)
    assert qwen.canvas(704, 1280) == (768, 1376)
    g = qwen.build(qwen.PictureSpec("<image1> on a beach", 1376, 768, 7, ["a.png", "b.png"]))
    enc = g["qenc"]["inputs"]
    assert enc["images.image_1"] == ["qref1", 0] and enc["images.image_2"] == ["qref2", 0]
    assert g["qref2"]["inputs"]["image"] == "b.png" and g["qempty"]["inputs"]["width"] == 1376
    assert g["qks"]["inputs"]["latent_image"] == ["qempty", 0] and g["qks"]["inputs"]["cfg"] == 1.0
    with pytest.raises(ValueError):
        qwen.build(qwen.PictureSpec("x", 100, 768, 1))


def _render(api: Api, sid: str) -> None:
    job = api.post(f"/sequences/{sid}/render", {})["job_id"]
    assert api.wait_job(job, 120)["status"] == "done"


def _err(api: Api, method: str, path: str, **kw: Any) -> tuple[int, str]:
    r = api.raw(method, path, **kw)
    return r.status_code, r.json()["error"]["code"] if r.status_code >= 400 else ""


def test_characters_in_prompts_and_pictures(api: Api, tmp_path: Path, fake: FakeComfy) -> None:
    v = api.post("/sequences", {"name": "Café", "size": "768x768"})
    sid, s1 = v["id"], v["segments"][0]["id"]
    api.put(f"/sequences/{sid}/segments/{s1}", {"prompt": "a waiter pours coffee", "duration_s": 2})
    _render(api, sid)
    assert api.get(f"/sequences/{sid}")["segments"][0]["state"] == "ready"

    # the shared cast; a prompt that names no one stays up to date when characters are added
    cast = api.post("/characters", {"name": " Mara ", "description": "short red hair"})
    assert [c["name"] for c in cast] == ["Mara"] and cast[0]["image_url"] is None
    mara = cast[0]["id"]
    assert _err(api, "POST", "/characters", json={"name": "mara"}) == (409, "CHARACTER_EXISTS")
    assert _err(api, "POST", "/characters", json={"name": "@Joe"}) == (422, "VALIDATION_ERROR")
    joe = next(c["id"] for c in api.post("/characters", {"name": "Joe"}) if c["name"] == "Joe")
    r = api.raw("POST", f"/characters/{mara}/image", files=[("file", ("m.png", _png(tmp_path / "m.png", "red"), "image/png"))])
    assert r.status_code == 200 and next(c for c in r.json() if c["id"] == mara)["image_url"]
    v = api.get(f"/sequences/{sid}")
    assert v["segments"][0]["state"] == "ready" and [c["name"] for c in v["characters"]] == ["Joe", "Mara"]

    # @Name in a segment prompt: the LTX prompt gets the description the first time
    api.put(f"/sequences/{sid}/segments/{s1}", {"prompt": "@Mara sips coffee and @mara smiles"})
    _render(api, sid)
    assert fake.prompts[-1]["pos"]["inputs"]["text"] == "Mara (short red hair) sips coffee and Mara smiles"
    # changing the description changes the prompt: out of date; a rename follows into the prompt
    api.put(f"/characters/{mara}", {"description": "long red hair"})
    assert api.get(f"/sequences/{sid}")["segments"][0]["state"] == "stale"
    api.put(f"/characters/{mara}", {"description": "short red hair", "name": "Mara Lee"})
    v = api.get(f"/sequences/{sid}")
    assert v["segments"][0]["prompt"] == "@Mara Lee sips coffee and @Mara Lee smiles" and v["segments"][0]["state"] == "stale"

    # segment 1's picture is the video's start image, made from the picture prompt with Mara's picture as reference
    v = api.post(f"/sequences/{sid}/segments/{s1}/picture", {"picture_prompt": "@Mara Lee and @Joe at a café table"})
    assert v["segments"][0]["picture_prompt"] == "@Mara Lee and @Joe at a café table" and v["segments"][0]["picture_job"]
    assert api.wait_job(v["job_id"], 120)["status"] == "done"
    g = fake.prompts[-1]
    assert g["qenc"]["inputs"]["images.image_1"] == ["qref1", 0] and "images.image_2" not in g["qenc"]["inputs"]
    assert g["qenc"]["inputs"]["prompt"].startswith("Mara Lee and Joe at a café table")
    assert "Mara Lee is the character in <image1>." in g["qenc"]["inputs"]["prompt"] and "podsmith_character_1.png" in fake.uploads
    assert (g["qempty"]["inputs"]["width"], g["qempty"]["inputs"]["height"]) == (1024, 1024)
    v = api.get(f"/sequences/{sid}")
    assert v["image_url"] and v["segments"][0]["picture_job"] is None and v["segments"][0]["start_url"]

    # a new shot gets its own picture; a continuing segment has none
    v = api.post(f"/sequences/{sid}/segments", {"start": "new"})
    s2 = v["segments"][1]["id"]
    v = api.post(f"/sequences/{sid}/segments/{s2}/picture", {"picture_prompt": "@Joe alone at the counter"})
    assert api.wait_job(v["job_id"], 120)["status"] == "done"
    assert "images.image_1" not in fake.prompts[-1]["qenc"]["inputs"]  # Joe has no picture
    assert api.get(f"/sequences/{sid}")["segments"][1]["image_url"]
    s3 = api.post(f"/sequences/{sid}/segments", {})["segments"][2]["id"]
    assert _err(api, "POST", f"/sequences/{sid}/segments/{s3}/picture", json={"picture_prompt": "x"})[0] == 400
    assert _err(api, "POST", f"/sequences/{sid}/segments/{s2}/picture", json={"picture_prompt": " "})[0] == 400

    # deleting a character leaves the name in the prompt, without the @
    api.delete(f"/characters/{joe}")
    assert sq.full_prompt(sq.get(sid), sq.get_segment(s2) | {"prompt": "@Joe waves"}) == "Joe waves"


def test_list_says_where_each_character_is_named(api: Api) -> None:
    mara = api.post("/characters", {"name": "Mara"})[0]["id"]
    api.post("/characters", {"name": "Joe"})
    v1 = api.post("/sequences", {"name": "Quay", "size": "768x768"})
    api.put(f"/sequences/{v1['id']}/segments/{v1['segments'][0]['id']}", {"prompt": "@Mara waves", "picture_prompt": "@mara on the quay"})
    v2 = api.post("/sequences", {"name": "Attic", "size": "768x768"})
    api.put(f"/sequences/{v2['id']}", {"style": "35 mm film, @Mara in every shot"})
    api.post("/sequences", {"name": "Nobody", "size": "768x768"})
    with database.transaction() as conn:
        for k, prompt in enumerate(["@Mara at night", "@MARA and @Joe", "a beach"]):
            conn.execute("INSERT INTO images(id, path, prompt, width, height, created_at) VALUES (?,?,?,?,?,?)",
                         (f"i{k}", f"x{k}.png", prompt, 64, 64, now_iso()))
    cast = {c["name"]: c for c in api.get("/characters")}
    assert [v["name"] for v in cast["Mara"]["used_in"]["videos"]] == ["Attic", "Quay"]  # once each, by name
    assert cast["Mara"]["used_in"]["pictures"] == 2
    assert cast["Joe"]["used_in"] == {"videos": [], "pictures": 1}
    assert cast["Mara"]["id"] == mara


def test_possessive_mentions_name_the_character() -> None:
    """"@Bram's tent" used to miss Bram (no description, no reference picture) and silently drop the @."""
    cast = [{"id": "1", "name": "Tom", "description": "a grey cat"}, {"id": "2", "name": "O", "description": "a robot"},
            {"id": "3", "name": "O'Neil", "description": "old sailor"}]
    assert chars.expand("@Tom's tail twitches; @tom yawns", cast) == "Tom (a grey cat)'s tail twitches; Tom yawns"
    assert [c["name"] for c in chars.mentioned("@Tom’s bowl", cast)] == ["Tom"]
    assert chars.expand("@O'Neil and @O talk", cast) == "O'Neil (old sailor) and O (a robot) talk"  # still not "O"
    assert chars.expand("mail me@example.com, @Nobody", cast) == "mail me@example.com, Nobody"
