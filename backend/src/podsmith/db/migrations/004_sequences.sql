-- Video sequences: a start image and a chain of prompted LTX segments, each starting from the previous segment's
-- last frame, stitched into one video. Independent of podcast projects.
CREATE TABLE sequences (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    settings_json TEXT NOT NULL DEFAULT '{}',
    image_path TEXT,
    image_hash TEXT,
    soundtrack_path TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- One row per segment. The selected take's files and hashes are copied into the row; takes_json keeps every take
-- so an earlier one can be picked again. made_hash is the input hash the selected take was made from: when it no
-- longer matches the segment's current input (prompt, length, seed, size or start frame) the take is out of date.
CREATE TABLE sequence_segments (
    id TEXT PRIMARY KEY,
    sequence_id TEXT NOT NULL REFERENCES sequences(id) ON DELETE CASCADE,
    sort REAL NOT NULL,
    prompt TEXT NOT NULL DEFAULT '',
    duration_s REAL NOT NULL DEFAULT 5,
    seed INTEGER NOT NULL DEFAULT 0,
    take_id TEXT,
    clip_path TEXT,
    last_path TEXT,
    last_hash TEXT,
    made_hash TEXT,
    takes_json TEXT NOT NULL DEFAULT '[]',
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_sequence_segments_seq ON sequence_segments(sequence_id, sort);
