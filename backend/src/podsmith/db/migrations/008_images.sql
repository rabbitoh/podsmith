-- The image library (the Images page): pictures made with Qwen Image 2.1 or a fine-tune of it, and pictures the
-- user brings in to edit or reuse. Generated rows keep every setting that made them so "use these settings again"
-- can refill the form; refs_json lists the library images that were references (<image1>, ... in that order).
CREATE TABLE images (
    id TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'generated',
    name TEXT NOT NULL DEFAULT '',
    prompt TEXT NOT NULL DEFAULT '',
    negative TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    seed INTEGER,
    steps INTEGER,
    cfg REAL,
    refs_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
CREATE INDEX idx_images_created ON images(created_at);
