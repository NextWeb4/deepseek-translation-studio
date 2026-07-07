PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS prompt_templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL,
    is_favorite INTEGER NOT NULL DEFAULT 0,
    is_builtin INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_prompt_templates_category
ON prompt_templates(category);

CREATE INDEX IF NOT EXISTS idx_prompt_templates_favorite
ON prompt_templates(is_favorite);

CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_text TEXT NOT NULL,
    translated_text TEXT NOT NULL DEFAULT '',
    prompt_text TEXT NOT NULL,
    engine TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('pending', 'running', 'success', 'warning', 'error', 'cancelled')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    source_file TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    continue_click_count INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_history_created_at
ON history(created_at);

CREATE INDEX IF NOT EXISTS idx_history_engine
ON history(engine);

CREATE INDEX IF NOT EXISTS idx_history_status
ON history(status);

CREATE TABLE IF NOT EXISTS web_capture_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    version_index INTEGER NOT NULL,
    captured_text TEXT NOT NULL,
    text_length INTEGER NOT NULL,
    contains_error_message INTEGER NOT NULL DEFAULT 0,
    event_type TEXT NOT NULL DEFAULT 'snapshot_capture',
    created_at TEXT NOT NULL,
    FOREIGN KEY(task_id) REFERENCES history(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_web_capture_versions_task
ON web_capture_versions(task_id, version_index);

CREATE INDEX IF NOT EXISTS idx_web_capture_versions_error
ON web_capture_versions(contains_error_message);
