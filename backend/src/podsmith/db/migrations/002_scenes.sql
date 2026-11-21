-- MOSS-TTSD scene mode (MASTER_PROMPT §8.8): a contiguous block of speech lines rendered in one engine pass.
-- A scene is used by the layout only while it is ready and its input_hash matches the current lines; otherwise
-- the lines fall back to their individual takes.
CREATE TABLE scenes (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    line_ids_json TEXT NOT NULL,
    engine TEXT NOT NULL,
    model_id TEXT,
    input_hash TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'rendering', 'ready', 'error')),
    seed INTEGER NOT NULL DEFAULT 0,
    path TEXT,
    duration_ms INTEGER,
    segments_json TEXT,
    segments_source TEXT CHECK (segments_source IN ('engine', 'transcript', 'estimate')),
    qa_json TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_scenes_project ON scenes(project_id);
