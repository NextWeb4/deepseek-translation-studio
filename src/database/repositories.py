from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.database.db import Database
from src.models.history import CaptureVersion, HistoryRecord
from src.models.prompt import PromptTemplate


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _bool(value: Any) -> bool:
    return bool(int(value))


class PromptTemplateRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    def count(self) -> int:
        with self.database.connect() as connection:
            row = connection.execute("SELECT COUNT(*) AS total FROM prompt_templates").fetchone()
        return int(row["total"])

    def seed_from_json(self, path: Path) -> None:
        prompts = json.loads(path.read_text(encoding="utf-8"))
        for item in prompts:
            if self.get_by_name(item["name"]) is not None:
                continue
            self.create(
                PromptTemplate(
                    id=None,
                    name=item["name"],
                    category=item.get("category", ""),
                    content=item["content"],
                    is_favorite=bool(item.get("is_favorite", False)),
                    is_builtin=True,
                )
            )

    def list_all(self) -> list[PromptTemplate]:
        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT id, name, category, content, is_favorite, is_builtin, created_at, updated_at
                FROM prompt_templates
                ORDER BY is_favorite DESC, is_builtin DESC, name ASC
                """
            ).fetchall()
        return [self._from_row(row) for row in rows]

    def get(self, template_id: int) -> PromptTemplate | None:
        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT id, name, category, content, is_favorite, is_builtin, created_at, updated_at
                FROM prompt_templates
                WHERE id = ?
                """,
                (template_id,),
            ).fetchone()
        return self._from_row(row) if row else None

    def get_by_name(self, name: str) -> PromptTemplate | None:
        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT id, name, category, content, is_favorite, is_builtin, created_at, updated_at
                FROM prompt_templates
                WHERE name = ?
                """,
                (name,),
            ).fetchone()
        return self._from_row(row) if row else None

    def create(self, template: PromptTemplate) -> PromptTemplate:
        timestamp = now_iso()
        with self.database.connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO prompt_templates
                    (name, category, content, is_favorite, is_builtin, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    template.name,
                    template.category,
                    template.content,
                    int(template.is_favorite),
                    int(template.is_builtin),
                    timestamp,
                    timestamp,
                ),
            )
            new_id = int(cursor.lastrowid)
        return PromptTemplate(
            id=new_id,
            name=template.name,
            category=template.category,
            content=template.content,
            is_favorite=template.is_favorite,
            is_builtin=template.is_builtin,
            created_at=timestamp,
            updated_at=timestamp,
        )

    def update_content(self, template_id: int, content: str) -> PromptTemplate:
        timestamp = now_iso()
        with self.database.connect() as connection:
            connection.execute(
                """
                UPDATE prompt_templates
                SET content = ?, updated_at = ?
                WHERE id = ?
                """,
                (content, timestamp, template_id),
            )
        template = self.get(template_id)
        if template is None:
            raise ValueError(f"Prompt 模板不存在: {template_id}")
        return template

    @staticmethod
    def _from_row(row: Any) -> PromptTemplate:
        return PromptTemplate(
            id=int(row["id"]),
            name=str(row["name"]),
            category=str(row["category"]),
            content=str(row["content"]),
            is_favorite=_bool(row["is_favorite"]),
            is_builtin=_bool(row["is_builtin"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )


class HistoryRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    def create_pending(self, source_text: str, prompt_text: str, engine: str) -> int:
        timestamp = now_iso()
        with self.database.connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO history
                    (source_text, translated_text, prompt_text, engine, status, created_at, updated_at)
                VALUES (?, '', ?, ?, 'running', ?, ?)
                """,
                (source_text, prompt_text, engine, timestamp, timestamp),
            )
            return int(cursor.lastrowid)

    def update_result(
        self,
        history_id: int,
        translated_text: str,
        status: str,
        note: str = "",
        continue_click_count: int | None = None,
    ) -> None:
        timestamp = now_iso()
        with self.database.connect() as connection:
            if continue_click_count is None:
                connection.execute(
                    """
                    UPDATE history
                    SET translated_text = ?, status = ?, note = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (translated_text, status, note, timestamp, history_id),
                )
            else:
                connection.execute(
                    """
                    UPDATE history
                    SET translated_text = ?, status = ?, note = ?,
                        continue_click_count = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        translated_text,
                        status,
                        note,
                        continue_click_count,
                        timestamp,
                        history_id,
                    ),
                )

    def update_continue_click_count(self, history_id: int, count: int) -> None:
        timestamp = now_iso()
        with self.database.connect() as connection:
            connection.execute(
                """
                UPDATE history
                SET continue_click_count = ?, updated_at = ?
                WHERE id = ?
                """,
                (count, timestamp, history_id),
            )

    def get(self, history_id: int) -> HistoryRecord | None:
        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT id, source_text, translated_text, prompt_text, engine, status,
                       created_at, updated_at, source_file, note, continue_click_count
                FROM history
                WHERE id = ?
                """,
                (history_id,),
            ).fetchone()
        return self._from_row(row) if row else None

    def list_recent(self, limit: int = 20) -> list[HistoryRecord]:
        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT id, source_text, translated_text, prompt_text, engine, status,
                       created_at, updated_at, source_file, note, continue_click_count
                FROM history
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [self._from_row(row) for row in rows]

    @staticmethod
    def _from_row(row: Any) -> HistoryRecord:
        return HistoryRecord(
            id=int(row["id"]),
            source_text=str(row["source_text"]),
            translated_text=str(row["translated_text"]),
            prompt_text=str(row["prompt_text"]),
            engine=str(row["engine"]),
            status=str(row["status"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            source_file=str(row["source_file"]),
            note=str(row["note"]),
            continue_click_count=int(row["continue_click_count"]),
        )


class CaptureVersionRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    def append(
        self,
        task_id: int,
        captured_text: str,
        contains_error_message: bool,
        event_type: str = "snapshot_capture",
    ) -> CaptureVersion:
        timestamp = now_iso()
        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT COALESCE(MAX(version_index), 0) + 1 AS next_index
                FROM web_capture_versions
                WHERE task_id = ?
                """,
                (task_id,),
            ).fetchone()
            version_index = int(row["next_index"])
            cursor = connection.execute(
                """
                INSERT INTO web_capture_versions
                    (task_id, version_index, captured_text, text_length,
                     contains_error_message, event_type, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    task_id,
                    version_index,
                    captured_text,
                    len(captured_text),
                    int(contains_error_message),
                    event_type,
                    timestamp,
                ),
            )
            new_id = int(cursor.lastrowid)
        return CaptureVersion(
            id=new_id,
            task_id=task_id,
            version_index=version_index,
            captured_text=captured_text,
            text_length=len(captured_text),
            contains_error_message=contains_error_message,
            created_at=timestamp,
            event_type=event_type,
        )

    def list_by_task(self, task_id: int) -> list[CaptureVersion]:
        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT id, task_id, version_index, captured_text, text_length,
                       contains_error_message, event_type, created_at
                FROM web_capture_versions
                WHERE task_id = ?
                ORDER BY version_index ASC
                """,
                (task_id,),
            ).fetchall()
        return [
            CaptureVersion(
                id=int(row["id"]),
                task_id=int(row["task_id"]),
                version_index=int(row["version_index"]),
                captured_text=str(row["captured_text"]),
                text_length=int(row["text_length"]),
                contains_error_message=_bool(row["contains_error_message"]),
                created_at=str(row["created_at"]),
                event_type=str(row["event_type"]),
            )
            for row in rows
        ]
