from __future__ import annotations

from src.database.db import Database
from src.database.repositories import HistoryRepository, PromptTemplateRepository
from src.models.prompt import PromptTemplate
from src.services.history_service import HistoryService


def test_history_create_and_finish(tmp_path) -> None:
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    service = HistoryService(HistoryRepository(database))

    history_id = service.create_running("source", "prompt", "api")
    service.finish(history_id, "translated", "success")
    record = service.get(history_id)

    assert record is not None
    assert record.source_text == "source"
    assert record.translated_text == "translated"
    assert record.status == "success"
    assert record.continue_click_count == 0


def test_history_continue_click_count(tmp_path) -> None:
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    service = HistoryService(HistoryRepository(database))

    history_id = service.create_running("source", "prompt", "web")
    service.update_continue_click_count(history_id, 3)
    service.finish(history_id, "translated", "success", continue_click_count=3)
    record = service.get(history_id)

    assert record is not None
    assert record.continue_click_count == 3


def test_prompt_template_content_can_be_updated(tmp_path) -> None:
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    repository = PromptTemplateRepository(database)
    template = repository.create(
        PromptTemplate(
            id=None,
            name="editable",
            category="test",
            content="old {{TEXT}}",
        )
    )

    updated = repository.update_content(template.id or 0, "new {{TEXT}}")

    assert updated.content == "new {{TEXT}}"
    assert repository.get(template.id or 0).content == "new {{TEXT}}"
