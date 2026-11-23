-- Characters for video sequences, shared by every video: a name written as @Name in prompts, a short look
-- description added where they're named, and a reference picture that Qwen Image uses to draw them into a shot's
-- starting picture.
CREATE TABLE characters (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    image_path TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX idx_characters_name ON characters(name COLLATE NOCASE);

-- What a shot's starting picture shows, for making it with Qwen Image (segment 1: the video's start image).
ALTER TABLE sequence_segments ADD COLUMN picture_prompt TEXT NOT NULL DEFAULT '';
