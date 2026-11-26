-- A segment can use the user's own video instead of generating one: source 'clip'. own_json holds that clip as
-- fitted to the video (size, frame rate), its hand-off frame, its sound (if it had any), its frame count and the
-- original upload, which is kept so a change of video size can fit it again. Generated takes stay in takes_json, so
-- switching back to 'generate' brings them back.
ALTER TABLE sequence_segments ADD COLUMN source TEXT NOT NULL DEFAULT 'generate';
ALTER TABLE sequence_segments ADD COLUMN own_json TEXT;
