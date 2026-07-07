from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class HistoryRecord:
    id: int | None
    source_text: str
    translated_text: str
    prompt_text: str
    engine: str
    status: str
    created_at: str
    updated_at: str
    source_file: str = ""
    note: str = ""
    continue_click_count: int = 0


@dataclass(frozen=True)
class CaptureVersion:
    id: int | None
    task_id: int
    version_index: int
    captured_text: str
    text_length: int
    contains_error_message: bool
    created_at: str
    event_type: str = "snapshot_capture"
