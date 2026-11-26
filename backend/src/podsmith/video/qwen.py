"""Qwen Image 2.1: a picture from a prompt and up to 10 reference pictures, as a ComfyUI API-format prompt.

Mirrors ComfyUI's "Image Edit (Qwen Image 2.1)" template (``image_qwen_image_2_1_image_edit``): the reference images
go to ``TextEncodeQwenImage21`` (seen by the vision encoder and spliced in as VAE latents) and are named in the
prompt as ``<image1>``, ``<image2>``, ... Differences from the template:

* the canvas is an empty latent at the video's shape (the template's ``custom_size``), not the first reference's
  size: the references are characters to put in a new scene, not a picture to edit;
* no prompt enhancer (the template's default), so the prompt Podsmith writes is the prompt the model gets;
* the output is a temp preview that Podsmith downloads, not a file in the user's output folder.

With no references it is plain text-to-image.

The Images page can swap the diffusion model for a fine-tune of Qwen Image 2.1 that shares its text encoder and VAE
(``IMAGE_MODELS``); video shot pictures always use the base model.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

UNET = "qwen_image_2.1_int8_convrot.safetensors"
TEXT_ENCODER = "qwen3vl_8b_int8_convrot.safetensors"
VAE = "qwen_image_2.1_vae_bf16.safetensors"
MODELS = {  # loader node, input, file
    "unet": ("UNETLoader", "unet_name", UNET),
    "text_encoder": ("CLIPLoader", "clip_name", TEXT_ENCODER),
    "vae": ("VAELoader", "vae_name", VAE),
}
# models the Images page offers: key -> (label, diffusion model file). Each shares the text encoder and VAE above.
IMAGE_MODELS: dict[str, tuple[str, str]] = {
    "qwen": ("Qwen Image 2.1", UNET),
    "noctq": ("NoctQ V4", "NoctQ_V4_int8_convrot.safetensors"),
}
DEFAULT_MODEL = "qwen"
REQUIRED_NODES = ["TextEncodeQwenImage21", "QwenImage21Cache"]
MAX_REFS = 10  # the template's limit (the node takes 16)
STEPS = 25
PIXELS = 1024 * 1024  # the model's default pixel budget


@dataclass
class PictureSpec:
    prompt: str
    width: int  # multiples of 32
    height: int
    seed: int
    refs: list[str] = field(default_factory=list)  # reference images in ComfyUI's input folder, <image1> first
    steps: int = STEPS
    unet: str = UNET  # the diffusion model file (see IMAGE_MODELS)
    cfg: float = 1.0  # above 1 the negative prompt takes effect (and sampling takes about twice as long)
    negative: str = ""


def canvas(width: int, height: int) -> tuple[int, int]:
    """A picture size with the video's shape and about the model's default pixel budget (multiples of 32)."""
    s = math.sqrt(PIXELS / (width * height))
    return max(32, round(width * s / 32) * 32), max(32, round(height * s / 32) * 32)


def build(spec: PictureSpec) -> dict[str, Any]:
    if spec.width % 32 or spec.height % 32:
        raise ValueError("width and height must be multiples of 32")
    if len(spec.refs) > MAX_REFS:
        raise ValueError(f"at most {MAX_REFS} reference images")

    def n(cls: str, **inputs: Any) -> dict[str, Any]:
        return {"class_type": cls, "inputs": inputs}

    g: dict[str, Any] = {
        "qunet": n("UNETLoader", unet_name=spec.unet, weight_dtype="default"),
        "qcache": n("QwenImage21Cache", model=["qunet", 0], device="auto", dtype="default"),
        "qclip": n("CLIPLoader", clip_name=TEXT_ENCODER, type="qwen_image", device="default"),
        "qvae": n("VAELoader", vae_name=VAE),
        "qenc": n("TextEncodeQwenImage21", clip=["qclip", 0], prompt=spec.prompt, negative_prompt=spec.negative,
                  resolution=1024, vae=["qvae", 0]),
        "qempty": n("EmptyLatentImage", width=spec.width, height=spec.height, batch_size=1),
        "qks": n("KSampler", model=["qcache", 0], positive=["qenc", 0], negative=["qenc", 1],
                 latent_image=["qempty", 0], seed=spec.seed, steps=spec.steps, cfg=spec.cfg, sampler_name="euler",
                 scheduler="simple", denoise=1.0),
        "qdec": n("VAEDecode", samples=["qks", 0], vae=["qvae", 0]),
        "qsave": n("PreviewImage", images=["qdec", 0]),
    }
    for k, name in enumerate(spec.refs, start=1):
        g[f"qref{k}"] = n("LoadImage", image=name)
        g["qenc"]["inputs"][f"images.image_{k}"] = [f"qref{k}", 0]
    return g
