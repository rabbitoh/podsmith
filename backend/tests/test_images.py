"""The Images page: pictures made with Qwen Image 2.1 or NoctQ V4, references, the library, and using a picture in a
video or on a character (against the fake ComfyUI from test_video)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from conftest import Api
from test_video import FakeComfy, _png

from podsmith.video import images, qwen
from podsmith.video.comfy import ComfyClient


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeComfy:
    f = FakeComfy(tmp_path)
    monkeypatch.setattr(images, "ComfyClient", lambda url: ComfyClient(url, transport=httpx.MockTransport(f)))
    return f


def _err(api: Api, method: str, path: str, **kw: Any) -> tuple[int, str]:
    r = api.raw(method, path, **kw)
    return r.status_code, r.json()["error"]["code"] if r.status_code >= 400 else ""


def _make(api: Api, **body: Any) -> dict[str, Any]:
    r = api.post("/images/generate", {"prompt": "a lighthouse at dusk", **body})
    done = api.wait_job(r["job_id"], timeout=120)
    assert done["status"] == "done", done
    return done["result"]


def _import(api: Api, tmp_path: Path, colour: str = "red") -> dict[str, Any]:
    data = _png(tmp_path / f"{colour}.png", colour)
    r = api.raw("POST", "/images/import", files=[("file", (f"My {colour}.png", data, "image/png"))])
    assert r.status_code == 200, r.text
    return r.json()["image"]


def test_graph_takes_the_model_guidance_and_negative_prompt() -> None:
    g = qwen.build(qwen.PictureSpec("p", 1024, 576, 3, unet=qwen.IMAGE_MODELS["noctq"][1], cfg=4.0, negative="text"))
    assert g["qunet"]["inputs"]["unet_name"] == "NoctQ_V4_int8_convrot.safetensors"
    assert g["qks"]["inputs"]["cfg"] == 4.0 and g["qenc"]["inputs"]["negative_prompt"] == "text"
    # video pictures keep the base model and the template's settings
    g = qwen.build(qwen.PictureSpec("p", 1024, 576, 3))
    assert g["qunet"]["inputs"]["unet_name"] == qwen.UNET and g["qks"]["inputs"]["cfg"] == 1.0
    assert g["qenc"]["inputs"]["negative_prompt"] == ""


def test_make_pictures_with_either_model(api: Api, fake: FakeComfy) -> None:
    lib = api.get("/images")
    assert lib["images"] == [] and [m["key"] for m in lib["models"]] == ["qwen", "noctq"]

    res = _make(api, model="noctq", width=1344, height=768, count=2, seed=7, steps=30, cfg=2.5, negative="text")
    assert len(res["images"]) == 2 and res["model"] == "NoctQ V4" and fake.freed == 1  # one load, freed at the end
    for g, seed in zip(fake.prompts[-2:], (7, 8), strict=True):
        assert g["qunet"]["inputs"]["unet_name"] == "NoctQ_V4_int8_convrot.safetensors"
        assert g["qks"]["inputs"]["seed"] == seed and g["qks"]["inputs"]["steps"] == 30
        assert g["qks"]["inputs"]["cfg"] == 2.5 and g["qenc"]["inputs"]["negative_prompt"] == "text"
        assert (g["qempty"]["inputs"]["width"], g["qempty"]["inputs"]["height"]) == (1344, 768)
        assert g["qenc"]["inputs"]["prompt"] == "a lighthouse at dusk"
    lib = api.get("/images")
    assert [i["seed"] for i in lib["images"]] == [8, 7]  # newest first
    img = lib["images"][0]
    assert img["model_label"] == "NoctQ V4" and img["source"] == "generated" and (img["width"], img["height"]) == (1344, 768)
    assert Path(img["path"]).exists() and img["url"] and lib["jobs"] == []

    _make(api)  # the defaults: base model, 1024², random seed, one picture
    g = fake.prompts[-1]
    assert g["qunet"]["inputs"]["unet_name"] == qwen.UNET and g["qks"]["inputs"]["cfg"] == 1.0
    assert api.get("/images")["images"][0]["model"] == "qwen"


def test_references_come_first_then_characters(api: Api, tmp_path: Path, fake: FakeComfy) -> None:
    ref = _import(api, tmp_path, "blue")
    assert ref["source"] == "imported" and ref["name"] == "My blue" and (ref["width"], ref["height"]) == (600, 800)
    mara = api.post("/characters", {"name": "Mara", "description": "short red hair"})[0]["id"]
    api.raw("POST", f"/characters/{mara}/image", files=[("file", ("m.png", _png(tmp_path / "m.png", "red"), "image/png"))])

    _make(api, prompt="@Mara stands in the room from <image1>", refs=[ref["id"]])
    enc = fake.prompts[-1]["qenc"]["inputs"]
    assert enc["images.image_1"] == ["qref1", 0] and enc["images.image_2"] == ["qref2", 0]
    assert fake.prompts[-1]["qref1"]["inputs"]["image"] == "podsmith_image_ref_1.png"
    assert fake.prompts[-1]["qref2"]["inputs"]["image"] == "podsmith_character_1.png"
    assert enc["prompt"].startswith("Mara (short red hair) looks exactly as in <image2>.")
    assert enc["prompt"].endswith("Mara stands in the room from <image1>")
    made = api.get("/images")["images"][0]
    assert made["refs"] == [ref["id"]] and made["prompt"] == "@Mara stands in the room from <image1>"

    # a reference's own seed is skipped (Qwen Image redraws the reference, overcooked); the seed used is stored
    _make(api, seed=50, count=2)
    ref50 = next(i for i in api.get("/images")["images"] if i["seed"] == 50)
    _make(api, prompt="the scene from <image1> at night", seed=49, count=3, refs=[ref50["id"]])
    assert [g["qks"]["inputs"]["seed"] for g in fake.prompts[-3:]] == [49, 50 + 7919, 51]
    assert sorted(i["seed"] for i in api.get("/images")["images"][:3]) == [49, 51, 50 + 7919]


def test_requests_are_checked(api: Api, tmp_path: Path, fake: FakeComfy) -> None:
    bad: list[dict[str, Any]] = [
        {"prompt": "  "}, {"model": "sdxl"}, {"width": 1000}, {"width": 2560, "height": 2560}, {"count": 5},
        {"steps": 0}, {"cfg": 0.5}, {"seed": -1}, {"refs": ["nope"]},
    ]
    for body in bad:
        code, _ = _err(api, "POST", "/images/generate", json={"prompt": "x", **body})
        assert code in (400, 404, 422), body
    ref = _import(api, tmp_path)
    assert _err(api, "POST", "/images/generate", json={"prompt": "x", "refs": [ref["id"], ref["id"]]})[0] == 422
    r = api.raw("POST", "/images/import", files=[("file", ("notes.txt", b"hello", "text/plain"))])
    assert r.status_code == 400
    assert fake.prompts == []


def test_missing_model_fails_with_a_clear_message(api: Api, fake: FakeComfy, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ComfyClient, "options", lambda self, node, name: [qwen.UNET])
    r = api.post("/images/generate", {"prompt": "x", "model": "noctq"})
    done = api.wait_job(r["job_id"], timeout=60)
    assert done["status"] == "failed" and "NoctQ V4" in str(done.get("error")), done
    assert fake.prompts == [] and api.get("/images")["images"] == []


def test_use_a_picture_in_a_video_or_on_a_character(api: Api, tmp_path: Path, fake: FakeComfy) -> None:
    _make(api, width=768, height=768)
    iid = api.get("/images")["images"][0]["id"]
    v = api.post("/sequences", {"name": "Lighthouse", "size": "768x768"})
    sid, s1 = v["id"], v["segments"][0]["id"]
    assert v["image_url"] is None

    r = api.post(f"/images/{iid}/use", {"target": "video", "sequence_id": sid})
    assert "start image" in r["message"] and api.get(f"/sequences/{sid}")["image_url"]
    s2 = api.post(f"/sequences/{sid}/segments", {})["segments"][1]["id"]  # continues the shot: no picture of its own
    assert _err(api, "POST", f"/images/{iid}/use", json={"target": "video", "sequence_id": sid, "segment_id": s2})[0] == 400
    s3 = api.post(f"/sequences/{sid}/segments", {"start": "new"})["segments"][2]["id"]
    r = api.post(f"/images/{iid}/use", {"target": "video", "sequence_id": sid, "segment_id": s3})
    assert "segment 3" in r["message"] and api.get(f"/sequences/{sid}")["segments"][2]["image_url"]
    r = api.post(f"/images/{iid}/use", {"target": "video", "sequence_id": sid, "segment_id": s1})
    assert "start image" in r["message"]

    r = api.post(f"/images/{iid}/use", {"target": "character", "name": "Ada"})
    assert r["message"] == "Added @Ada with this picture"
    ada = api.get("/characters")[0]
    assert ada["name"] == "Ada" and ada["image_url"]
    api.post(f"/images/{iid}/use", {"target": "character", "character_id": ada["id"]})
    assert _err(api, "POST", f"/images/{iid}/use", json={"target": "character", "name": "ada"})[0] == 409
    assert _err(api, "POST", f"/images/{iid}/use", json={"target": "poster"})[0] == 422

    # the library copy can go; what it was used for keeps its own copy
    path = Path(api.get("/images")["images"][0]["path"])
    assert api.delete(f"/images/{iid}")["images"] == [] and not path.exists()
    assert api.get(f"/sequences/{sid}")["image_url"] and api.get("/characters")[0]["image_url"]
    assert _err(api, "POST", f"/images/{iid}/use", json={"target": "video", "sequence_id": sid})[0] == 404
