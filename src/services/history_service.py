from __future__ import annotations

from src.database.repositories import HistoryRepository
from src.models.history import HistoryRecord


class HistoryService:
    def __init__(self, repository: HistoryRepository) -> None:
        self.repository = repository

    def create_running(self, source_text: str, prompt_text: str, engine: str) -> int:
        return self.repository.create_pending(source_text, prompt_text, engine)

    def finish(
        self,
        history_id: int,
        translated_text: str,
        status: str,
        note: str = "",
        continue_click_count: int | None = None,
    ) -> None:
        self.repository.update_result(
            history_id,
            translated_text,
            status,
            note,
            continue_click_count=continue_click_count,
        )

    def update_continue_click_count(self, history_id: int, count: int) -> None:
        self.repository.update_continue_click_count(history_id, count)

    def get(self, history_id: int) -> HistoryRecord | None:
        return self.repository.get(history_id)
