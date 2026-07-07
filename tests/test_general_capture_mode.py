from __future__ import annotations

import asyncio

from src.config.constants import ENGINE_WEB, TASK_MODE_GENERAL_CAPTURE
from src.database.db import Database
from src.database.repositories import CaptureVersionRepository, HistoryRepository
from src.engines.deepseek_web import WebTranslationResult
from src.models.translation_task import TranslationRequest
from src.services.capture_service import CaptureService
from src.services.history_service import HistoryService
from src.services.translation_service import TranslationService


SRT_SOURCE = """1
00:00:01,000 --> 00:00:02,000
Hello
"""


class _UnusedApiEngine:
    pass


class _GeneralCaptureWebEngine:
    def __init__(self) -> None:
        self.kwargs: dict[str, object] = {}
        self.prompts: list[str] = []

    async def translate(self, prompt_text, on_capture, on_log=None, **kwargs):
        self.prompts.append(prompt_text)
        self.kwargs = kwargs
        first = "第一段回答"
        final = "第一段回答\n第二段回答"
        on_capture(first, "mutation_capture")
        on_capture(final, "snapshot_capture")
        return WebTranslationResult(
            latest_text=final,
            continue_click_count=1,
            outputs=(first, final),
        )


class _SrtLikeGeneralWebEngine:
    def __init__(self) -> None:
        self.kwargs: dict[str, object] = {}

    async def translate(self, prompt_text, on_capture, on_log=None, **kwargs):
        self.kwargs = kwargs
        raw = """已思考（用时 3 秒）
这是普通对话回答，不应按 SRT 清理。

1
00:00:01,000 --> 00:00:02,000
Hello

本回答由 AI 生成，内容仅供参考，请仔细甄别
"""
        on_capture(raw, "snapshot_capture")
        return WebTranslationResult(
            latest_text=raw,
            continue_click_count=0,
            outputs=(raw,),
        )


class _StoppedGeneralWebEngine:
    async def translate(self, prompt_text, on_capture, on_log=None, **kwargs):
        partial = "已经捕获的通用回答"
        on_capture(partial, "stop_requested_capture")
        return WebTranslationResult(
            latest_text=partial,
            continue_click_count=0,
            outputs=(partial,),
            stopped_by_user=True,
        )


class _ContinueBeforeCaptureWebEngine:
    async def translate(self, prompt_text, on_capture, on_log=None, **kwargs):
        before_continue = kwargs.get("on_before_continue")
        assert before_continue is not None
        before_continue("截断前回答", 1)
        final = "截断前回答\n继续后的回答"
        on_capture(final, "after_continue_click")
        return WebTranslationResult(
            latest_text=final,
            continue_click_count=1,
            outputs=(final,),
        )


def _service(tmp_path, web_engine):
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    history_service = HistoryService(HistoryRepository(database))
    service = TranslationService(
        history_service=history_service,
        capture_service=CaptureService(CaptureVersionRepository(database)),
        api_engine=_UnusedApiEngine(),
        web_engine=web_engine,
    )
    return service, history_service


def _service_with_capture_repository(tmp_path, web_engine):
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    history_service = HistoryService(HistoryRepository(database))
    capture_repository = CaptureVersionRepository(database)
    service = TranslationService(
        history_service=history_service,
        capture_service=CaptureService(capture_repository),
        api_engine=_UnusedApiEngine(),
        web_engine=web_engine,
    )
    return service, history_service, capture_repository


def test_general_capture_emits_raw_web_text_and_persists_best_version(tmp_path) -> None:
    web_engine = _GeneralCaptureWebEngine()
    service, history_service = _service(tmp_path, web_engine)
    emitted_texts: list[str] = []
    statuses: list[dict[str, object]] = []

    result = asyncio.run(
        service.translate(
            TranslationRequest(
                source_text="请写一个两段说明。",
                prompt_text="请写一个两段说明。",
                engine=ENGINE_WEB,
                task_mode=TASK_MODE_GENERAL_CAPTURE,
            ),
            on_text=emitted_texts.append,
            on_status=statuses.append,
        )
    )

    record = history_service.get(result.history_id or 0)

    assert result.status == "success"
    assert result.translated_text == "第一段回答\n第二段回答"
    assert emitted_texts[:2] == ["第一段回答", "第一段回答\n第二段回答"]
    assert record is not None
    assert record.translated_text == "第一段回答\n第二段回答"
    assert record.continue_click_count == 1
    assert statuses[-1]["best_length"] == len("第一段回答\n第二段回答")
    assert web_engine.kwargs["next_prompt_callback"] is None
    assert web_engine.kwargs["capture_complete_callback"] is None
    assert web_engine.kwargs["enable_deep_thinking"] is True


def test_general_capture_records_text_before_continue_click(tmp_path) -> None:
    service, history_service, capture_repository = _service_with_capture_repository(
        tmp_path,
        _ContinueBeforeCaptureWebEngine(),
    )
    statuses: list[dict[str, object]] = []

    result = asyncio.run(
        service.translate(
            TranslationRequest(
                source_text="请写长回答。",
                prompt_text="请写长回答。",
                engine=ENGINE_WEB,
                task_mode=TASK_MODE_GENERAL_CAPTURE,
            ),
            on_status=statuses.append,
        )
    )

    versions = capture_repository.list_by_task(result.history_id or 0)
    record = history_service.get(result.history_id or 0)

    assert result.status == "success"
    assert result.translated_text == "截断前回答\n继续后的回答"
    assert record is not None
    assert record.continue_click_count == 1
    assert any(
        version.event_type == "before_continue_click"
        and version.captured_text == "截断前回答"
        for version in versions
    )
    assert any(
        status["capture_status"] == "before_continue_click"
        for status in statuses
    )


def test_general_capture_stop_status_is_not_srt_cleanup(tmp_path) -> None:
    service, _history_service = _service(tmp_path, _StoppedGeneralWebEngine())
    statuses: list[dict[str, object]] = []

    result = asyncio.run(
        service.translate(
            TranslationRequest(
                source_text="请写一段话。",
                prompt_text="请写一段话。",
                engine=ENGINE_WEB,
                task_mode=TASK_MODE_GENERAL_CAPTURE,
            ),
            on_status=statuses.append,
        )
    )

    assert result.status == "warning"
    assert result.translated_text == "已经捕获的通用回答"
    assert any(
        status["capture_status"] == "stop_requested_capture_cleanup"
        for status in statuses
    )
    assert all(
        status["capture_status"] != "stop_requested_srt_cleanup"
        for status in statuses
    )


def test_general_capture_does_not_apply_srt_cleanup_to_srt_like_input(tmp_path) -> None:
    web_engine = _SrtLikeGeneralWebEngine()
    service, _history_service = _service(tmp_path, web_engine)

    result = asyncio.run(
        service.translate(
            TranslationRequest(
                source_text=SRT_SOURCE,
                prompt_text="请分析这个 SRT 片段。",
                engine=ENGINE_WEB,
                task_mode=TASK_MODE_GENERAL_CAPTURE,
            )
        )
    )

    assert result.status == "success"
    assert "已思考" in result.translated_text
    assert "本回答由 AI 生成" in result.translated_text
    assert "Hello" in result.translated_text
    assert web_engine.kwargs["next_prompt_callback"] is None
    assert web_engine.kwargs["capture_complete_callback"] is None
