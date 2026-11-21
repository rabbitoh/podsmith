-- Per-voice effects (pitch/formant shift, reverb, character presets) applied to derived copies of takes.
ALTER TABLE voices ADD COLUMN effects_json TEXT;
