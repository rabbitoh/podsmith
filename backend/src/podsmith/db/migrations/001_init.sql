-- Podsmith schema v1 (MASTER_PROMPT §7)

CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL
);

CREATE TABLE voices (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('cloned', 'designed')),
    description TEXT,
    language TEXT NOT NULL DEFAULT 'en',
    accent TEXT,
    gender TEXT,
    age_range TEXT,
    tags_json TEXT NOT NULL DEFAULT '[]',
    anchor_path TEXT NOT NULL,
    anchor_sha TEXT NOT NULL,
    anchor_transcript TEXT NOT NULL DEFAULT '',
    anchor_duration_ms INTEGER,
    preview_path TEXT,
    default_engine TEXT NOT NULL,
    default_delivery_json TEXT NOT NULL DEFAULT '{}',
    consent_source TEXT NOT NULL CHECK (consent_source IN ('self', 'consented', 'licensed', 'designed')),
    consent_subject TEXT,
    consent_note TEXT,
    consent_at TEXT NOT NULL,
    design_engine TEXT,
    design_seed INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT
);
CREATE INDEX idx_voices_name ON voices(name);
CREATE INDEX idx_voices_kind ON voices(kind);

CREATE TABLE voice_clips (
    id TEXT PRIMARY KEY,
    voice_id TEXT NOT NULL REFERENCES voices(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('original', 'cleaned', 'segment')),
    path TEXT NOT NULL,
    sha TEXT NOT NULL,
    duration_ms INTEGER,
    transcript TEXT,
    clean_steps_json TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_voice_clips_voice ON voice_clips(voice_id);

CREATE TABLE projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    type TEXT NOT NULL CHECK (type IN ('podcast', 'dialogue', 'narration', 'social')),
    settings_json TEXT NOT NULL DEFAULT '{}',
    cover_path TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT
);

CREATE TABLE speakers (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    color TEXT NOT NULL,
    voice_id TEXT REFERENCES voices(id),
    engine TEXT,
    engine_params_json TEXT NOT NULL DEFAULT '{}',
    pan REAL NOT NULL DEFAULT 0,
    gain_db REAL NOT NULL DEFAULT 0,
    sort INTEGER NOT NULL DEFAULT 0,
    persona TEXT,
    UNIQUE (project_id, name)
);

CREATE TABLE takes (
    id TEXT PRIMARY KEY,
    line_id TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    engine TEXT NOT NULL,
    model_id TEXT,
    engine_version TEXT,
    seed INTEGER,
    params_json TEXT NOT NULL DEFAULT '{}',
    path TEXT NOT NULL,
    duration_ms INTEGER NOT NULL,
    sample_rate INTEGER NOT NULL,
    trim_start_ms INTEGER NOT NULL DEFAULT 0,
    trim_end_ms INTEGER NOT NULL DEFAULT 0,
    gain_db REAL NOT NULL DEFAULT 0,
    qa_json TEXT,
    word_timings_json TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_takes_line ON takes(line_id);
CREATE INDEX idx_takes_hash ON takes(input_hash);

CREATE TABLE lines (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    sort REAL NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('speech', 'backchannel', 'chapter', 'music_cue', 'sfx_cue', 'pause')),
    speaker_id TEXT REFERENCES speakers(id) ON DELETE SET NULL,
    text TEXT NOT NULL DEFAULT '',
    delivery_json TEXT NOT NULL DEFAULT '{}',
    gap_ms INTEGER,
    parent_line_id TEXT REFERENCES lines(id) ON DELETE SET NULL,
    anchor_ratio REAL,
    pinned_start_ms INTEGER,
    engine_override TEXT,
    seed INTEGER,
    selected_take_id TEXT REFERENCES takes(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'stale', 'queued', 'rendering', 'ready', 'qa_failed', 'error')),
    cue_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_lines_project_sort ON lines(project_id, sort);
CREATE INDEX idx_lines_project_status ON lines(project_id, status);

CREATE TABLE assets (
    id TEXT PRIMARY KEY,
    project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('music', 'sfx', 'image')),
    name TEXT NOT NULL,
    path TEXT NOT NULL,
    sha TEXT NOT NULL,
    duration_ms INTEGER,
    loudness_lufs REAL,
    created_at TEXT NOT NULL
);

CREATE TABLE timeline_items (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    track TEXT NOT NULL CHECK (track IN ('music', 'sfx')),
    start_ms INTEGER NOT NULL,
    end_ms INTEGER,
    offset_ms INTEGER NOT NULL DEFAULT 0,
    gain_db REAL NOT NULL DEFAULT 0,
    fade_in_ms INTEGER NOT NULL DEFAULT 0,
    fade_out_ms INTEGER NOT NULL DEFAULT 0,
    duck INTEGER NOT NULL DEFAULT 1,
    loop INTEGER NOT NULL DEFAULT 0,
    line_id TEXT
);
CREATE INDEX idx_timeline_items_project ON timeline_items(project_id);

CREATE TABLE sources (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('topic', 'url', 'file')),
    title TEXT NOT NULL,
    uri TEXT,
    text TEXT NOT NULL DEFAULT '',
    token_estimate INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'ok' CHECK (status IN ('ok', 'error', 'pending')),
    error TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE ai_runs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    preset TEXT NOT NULL,
    params_json TEXT NOT NULL DEFAULT '{}',
    outline_json TEXT,
    status TEXT NOT NULL DEFAULT 'draft',
    usage_json TEXT,
    error TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE jobs (
    id TEXT PRIMARY KEY,
    type TEXT NOT NULL,
    project_id TEXT,
    ref_id TEXT,
    payload_json TEXT NOT NULL DEFAULT '{}',
    result_json TEXT,
    priority INTEGER NOT NULL DEFAULT 5,
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'done', 'failed', 'cancelled')),
    progress REAL NOT NULL DEFAULT 0,
    message TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    engine TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);
CREATE INDEX idx_jobs_status ON jobs(status, priority, created_at);
CREATE INDEX idx_jobs_ref ON jobs(ref_id);

CREATE TABLE exports (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    preset_json TEXT NOT NULL,
    outputs_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

CREATE TABLE files (
    id TEXT PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    mime TEXT NOT NULL,
    created_at TEXT NOT NULL
);
