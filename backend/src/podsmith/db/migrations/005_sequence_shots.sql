-- Video sequences: a segment can start a new shot (from its own image, or its prompt alone) instead of continuing
-- from the previous segment's last frames, joined to the segment before by a transition (cut, crossfade, fade
-- through black, ...) of transition_s seconds.
ALTER TABLE sequence_segments ADD COLUMN start_mode TEXT NOT NULL DEFAULT 'continue';
ALTER TABLE sequence_segments ADD COLUMN image_path TEXT;
ALTER TABLE sequence_segments ADD COLUMN image_hash TEXT;
ALTER TABLE sequence_segments ADD COLUMN transition TEXT NOT NULL DEFAULT 'cut';
ALTER TABLE sequence_segments ADD COLUMN transition_s REAL NOT NULL DEFAULT 1.0;
