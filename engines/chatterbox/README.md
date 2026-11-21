# Chatterbox worker

- **Licence:** MIT (code and weights), Resemble AI.
- **Models:** `ResembleAI/chatterbox` (original, emotion exaggeration) and `ResembleAI/chatterbox-turbo` (350M, paralinguistic tags).
- **Watermark:** every output carries Resemble's inaudible PerTh watermark (`resemble-perth`). Podsmith keeps it by user decision.
  `resemble-perth` imports `pkg_resources`, hence the `setuptools<81` pin.
- **Torch:** `torch==2.6.0` from the cu126 index (pinned by chatterbox-tts 0.1.7), `transformers==5.2.0`, `numpy<2`.
- **Verified API (0.1.7):** `ChatterboxTTS.from_pretrained(device)`, `.generate(text, audio_prompt_path, exaggeration, cfg_weight, temperature)`;
  `ChatterboxTurboTTS.from_pretrained(device)`, `.generate(text, audio_prompt_path, temperature, top_p, ...)` (exaggeration/cfg ignored).
- **Turbo tokens** (from `added_tokens.json`, checked 2026-11-21): `[advertisement] [angry] [chuckle] [clear throat] [cough] [crying]
  [dramatic] [fear] [gasp] [groan] [happy] [laugh] [narration] [sarcastic] [shush] [sigh] [sniff] [surprised] [whispering]`.
  Non-verbal tags map 1:1; delivery emotions map to the style tokens (`angry`, `happy`, `sarcastic`, `surprised`, `fear`, `whispering`, `dramatic`).
- **Routing per line:** Turbo when the text contains tags (or `params.variant = "turbo"`), otherwise the original model.
