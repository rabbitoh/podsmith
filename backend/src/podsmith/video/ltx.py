"""LTX-2.3 image + audio -> video, as a ComfyUI API-format prompt.

Mirrors ComfyUI's official "LTX-2.3: Image Audio to Video" template (``video_ltx2_3_ia2v``, templates 0.11.103):
stage 1 samples at half resolution with the distilled LoRA (8 manual sigmas), the latent is upscaled x2 and refined
(3 sigmas). The given audio is VAE-encoded and noise-masked so the model keeps it and lip-syncs the picture to it.

Differences from the template, all for chunked long-form rendering:
* no Gemma prompt enhancer (it would re-run per chunk and change the prompt every time);
* image resizing happens in Podsmith (centre crop + longest side 1536) before upload;
* outputs (ComfyUI temp files): the first ``keep`` frames as an H.264 MP4 (VHS Video Combine, no audio) and the
  hand-off frame as PNG, which seeds the next chunk.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

CHECKPOINT = "ltx-2.3-22b-dev-fp8.safetensors"
DISTILLED_LORA = "ltx_2.3_22b_distilled_1.1_lora_dynamic_fro09_avg_rank_111_bf16.safetensors"
TEXT_ENCODER = "gemma_3_12B_it_fp4_mixed.safetensors"
UPSCALER = "ltx-2.3-spatial-upscaler-x2-1.1.safetensors"
MODELS = {  # loader node, input, file
    "checkpoint": ("CheckpointLoaderSimple", "ckpt_name", CHECKPOINT),
    "lora": ("LoraLoaderModelOnly", "lora_name", DISTILLED_LORA),
    "text_encoder": ("LTXAVTextEncoderLoader", "text_encoder", TEXT_ENCODER),
    "upscaler": ("LatentUpscaleModelLoader", "model_name", UPSCALER),
}
REQUIRED_NODES = ["LTXVImgToVideoInplace", "LTXVAudioVAEEncode", "LTXVConcatAVLatent", "LTXVLatentUpsampler",
                  "LTXVCropGuides", "LTXAVTextEncoderLoader", "VHS_VideoCombine", "TrimAudioDuration", "ManualSigmas"]

STAGE1_SIGMAS = "1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725, 0.421875, 0.0"
STAGE2_SIGMAS = "0.85, 0.7250, 0.4219, 0.0"
NEGATIVE = "pc game, console game, video game, cartoon, childish, ugly, blurry, distorted face, extra limbs, text, watermark"
FRAME_STEP = 8  # LTX video length must be 8k + 1 frames


@dataclass
class ChunkSpec:
    image: str  # name in ComfyUI's input folder
    audio: str
    prompt: str
    width: int  # final size; stage 1 runs at half
    height: int
    frames: int  # 8k + 1
    keep: int  # frames to write to the MP4 (the rest are trimmed)
    fps: int
    seed: int
    prefix: str  # output filename prefix inside ComfyUI's output folder
    negative: str = NEGATIVE
    lora_strength: float = 0.5
    image_strength: float = 0.7
    text_only: bool = False  # ignore the start image: pure text-to-video (the template's "Switch to Text to Video")


def build(spec: ChunkSpec) -> dict[str, Any]:
    if (spec.frames - 1) % FRAME_STEP:
        raise ValueError("frames must be 8k + 1")
    if not 0 < spec.keep < spec.frames:
        raise ValueError("keep must be between 1 and frames - 1")
    if spec.width % 64 or spec.height % 64:
        raise ValueError("width and height must be multiples of 64")
    audio_s = (spec.frames - 1) / spec.fps

    def n(cls: str, **inputs: Any) -> dict[str, Any]:
        return {"class_type": cls, "inputs": inputs}

    g: dict[str, Any] = {
        "ckpt": n("CheckpointLoaderSimple", ckpt_name=CHECKPOINT),
        "lora": n("LoraLoaderModelOnly", model=["ckpt", 0], lora_name=DISTILLED_LORA, strength_model=spec.lora_strength),
        "te": n("LTXAVTextEncoderLoader", text_encoder=TEXT_ENCODER, ckpt_name=CHECKPOINT, device="default"),
        "avae": n("LTXVAudioVAELoader", ckpt_name=CHECKPOINT),
        "ups": n("LatentUpscaleModelLoader", model_name=UPSCALER),
        "img": n("LoadImage", image=spec.image),
        "pre": n("LTXVPreprocess", image=["img", 0], img_compression=18),
        "aud": n("LoadAudio", audio=spec.audio),
        "trim": n("TrimAudioDuration", audio=["aud", 0], start_index=0.0, duration=audio_s),
        "aenc": n("LTXVAudioVAEEncode", audio=["trim", 0], audio_vae=["avae", 0]),
        "mask": n("SolidMask", value=0.0, width=spec.width, height=spec.height),
        "amask": n("SetLatentNoiseMask", samples=["aenc", 0], mask=["mask", 0]),
        "pos": n("CLIPTextEncode", text=spec.prompt, clip=["te", 0]),
        "neg": n("CLIPTextEncode", text=spec.negative, clip=["te", 0]),
        "cond": n("LTXVConditioning", positive=["pos", 0], negative=["neg", 0], frame_rate=float(spec.fps)),
        "sampler": n("KSamplerSelect", sampler_name="euler"),
        # stage 1: half resolution
        "empty": n("EmptyLTXVLatentVideo", width=spec.width // 2, height=spec.height // 2, length=spec.frames, batch_size=1),
        "i2v1": n("LTXVImgToVideoInplace", vae=["ckpt", 2], image=["pre", 0], latent=["empty", 0],
                  strength=spec.image_strength, bypass=spec.text_only),
        "av1": n("LTXVConcatAVLatent", video_latent=["i2v1", 0], audio_latent=["amask", 0]),
        "g1": n("CFGGuider", model=["lora", 0], positive=["cond", 0], negative=["cond", 1], cfg=1.0),
        "n1": n("RandomNoise", noise_seed=spec.seed),
        "sig1": n("ManualSigmas", sigmas=STAGE1_SIGMAS),
        "s1": n("SamplerCustomAdvanced", noise=["n1", 0], guider=["g1", 0], sampler=["sampler", 0], sigmas=["sig1", 0],
                latent_image=["av1", 0]),
        "sep1": n("LTXVSeparateAVLatent", av_latent=["s1", 0]),
        # stage 2: x2 latent upscale + refine
        "up": n("LTXVLatentUpsampler", samples=["sep1", 0], upscale_model=["ups", 0], vae=["ckpt", 2]),
        "i2v2": n("LTXVImgToVideoInplace", vae=["ckpt", 2], image=["pre", 0], latent=["up", 0], strength=1.0,
                  bypass=spec.text_only),
        "av2": n("LTXVConcatAVLatent", video_latent=["i2v2", 0], audio_latent=["sep1", 1]),
        "crop": n("LTXVCropGuides", positive=["cond", 0], negative=["cond", 1], latent=["sep1", 0]),
        "g2": n("CFGGuider", model=["lora", 0], positive=["crop", 0], negative=["crop", 1], cfg=1.0),
        "n2": n("RandomNoise", noise_seed=spec.seed + 1),
        "sig2": n("ManualSigmas", sigmas=STAGE2_SIGMAS),
        "s2": n("SamplerCustomAdvanced", noise=["n2", 0], guider=["g2", 0], sampler=["sampler", 0], sigmas=["sig2", 0],
                latent_image=["av2", 0]),
        "sep2": n("LTXVSeparateAVLatent", av_latent=["s2", 0]),
        "dec": n("VAEDecodeTiled", samples=["sep2", 0], vae=["ckpt", 2], tile_size=768, overlap=64, temporal_size=4096,
                 temporal_overlap=4),
        # outputs
        "keep": n("ImageFromBatch", image=["dec", 0], batch_index=0, length=spec.keep),
        # frame ``keep`` is the first frame after the kept ones: the next chunk in the shot starts from it
        "last": n("ImageFromBatch", image=["dec", 0], batch_index=min(spec.keep, spec.frames - 1), length=1),
        "save": n("VHS_VideoCombine", images=["keep", 0], frame_rate=float(spec.fps), loop_count=0,
                  filename_prefix=f"{spec.prefix}", format="video/h264-mp4", pix_fmt="yuv420p", crf=16,
                  save_metadata=False, trim_to_audio=False, pingpong=False, save_output=False),
        # temp outputs: Podsmith downloads them, and ComfyUI clears its temp folder on restart instead of keeping
        # hundreds of chunk files in the user's output folder
        "savelast": n("PreviewImage", images=["last", 0]),
    }
    return g
