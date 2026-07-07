from __future__ import annotations

from src.config.constants import ENGINE_WEB
from src.database.db import Database
from src.database.repositories import CaptureVersionRepository, HistoryRepository
from src.engines.deepseek_web import BrowserClosedByUserError, is_browser_closed_error
from src.models.translation_task import TranslationRequest
from src.services.capture_service import CaptureService
from src.services.history_service import HistoryService
from src.services.translation_service import TranslationService


class _UnusedApiEngine:
    pass


class _ClosingWebEngine:
    async def translate(self, prompt_text, on_capture, on_log=None, **kwargs):
        on_capture("已经捕获的译文", "snapshot_capture")
        raise BrowserClosedByUserError("浏览器已关闭，任务已取消。")


def test_browser_closed_error_detection() -> None:
    assert is_browser_closed_error(
        RuntimeError("Locator.count: Target page, context or browser has been closed")
    )


async def _translate_with_closed_browser(tmp_path):
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    history_service = HistoryService(HistoryRepository(database))
    service = TranslationService(
        history_service=history_service,
        capture_service=CaptureService(CaptureVersionRepository(database)),
        api_engine=_UnusedApiEngine(),
        web_engine=_ClosingWebEngine(),
    )
    result = await service.translate(
        TranslationRequest(
            source_text="source",
            prompt_text="prompt",
            engine=ENGINE_WEB,
        )
    )
    record = history_service.get(result.history_id or 0)
    return result, record


def test_closed_browser_is_cancelled_and_keeps_capture(tmp_path) -> None:
    import asyncio

    result, record = asyncio.run(_translate_with_closed_browser(tmp_path))

    assert result.status == "cancelled"
    assert result.translated_text == "已经捕获的译文"
    assert record is not None
    assert record.status == "cancelled"
    assert record.translated_text == "已经捕获的译文"
