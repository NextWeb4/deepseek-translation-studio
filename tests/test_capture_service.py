from __future__ import annotations

from src.database.db import Database
from src.database.repositories import CaptureVersionRepository, HistoryRepository
from src.models.history import CaptureVersion
from src.services.capture_service import CaptureService, contains_error_message, normalize_capture_text


def test_capture_service_selects_longest_non_error_version(tmp_path) -> None:
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    history_id = HistoryRepository(database).create_pending("source", "prompt", "web")
    service = CaptureService(CaptureVersionRepository(database))

    service.record_version(history_id, "短译文")
    service.record_version(history_id, "这是一个更长的有效翻译结果", event_type="mutation_capture")
    service.record_version(history_id, "你好，这个问题我暂时无法回答，让我们换个话题再聊聊吧。")

    best = service.best_version(history_id)
    versions = CaptureVersionRepository(database).list_by_task(history_id)

    assert best is not None
    assert best.captured_text == "这是一个更长的有效翻译结果"
    assert service.has_error_version(history_id) is True
    assert versions[1].event_type == "mutation_capture"
    assert versions[2].event_type == "error_detected"


def test_capture_service_prefers_last_close_length_version(tmp_path) -> None:
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    history_id = HistoryRepository(database).create_pending("source", "prompt", "web")
    service = CaptureService(CaptureVersionRepository(database))

    service.record_version(history_id, "abcdefghi")
    service.record_version(history_id, "abcdefghj")

    best = service.best_version(history_id)

    assert best is not None
    assert best.version_index == 2


class _CountingCaptureVersionRepository:
    def __init__(self) -> None:
        self.versions: list[CaptureVersion] = []
        self.list_calls = 0

    def append(
        self,
        task_id: int,
        captured_text: str,
        contains_error_message: bool,
        event_type: str = "snapshot_capture",
    ) -> CaptureVersion:
        version = CaptureVersion(
            id=len(self.versions) + 1,
            task_id=task_id,
            version_index=len(self.versions) + 1,
            captured_text=captured_text,
            text_length=len(captured_text),
            contains_error_message=contains_error_message,
            created_at="now",
            event_type=event_type,
        )
        self.versions.append(version)
        return version

    def list_by_task(self, task_id: int) -> list[CaptureVersion]:
        self.list_calls += 1
        return [version for version in self.versions if version.task_id == task_id]


def test_capture_service_records_use_cached_best_version() -> None:
    repository = _CountingCaptureVersionRepository()
    service = CaptureService(repository)  # type: ignore[arg-type]

    for index in range(50):
        decision = service.record_version(1, f"持续增长的翻译结果 {index}")
        assert decision.best_version is not None

    best = service.best_version(1)

    assert best is not None
    assert best.version_index == 50
    assert repository.list_calls == 0


def test_error_marker_detection() -> None:
    assert contains_error_message("请求失败") is True
    assert contains_error_message("正常翻译结果") is False


def test_capture_service_merges_separate_answer_bubbles(tmp_path) -> None:
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    history_id = HistoryRepository(database).create_pending("source", "prompt", "web")
    service = CaptureService(CaptureVersionRepository(database))

    service.record_version(history_id, "第一段译文", event_type="snapshot_capture")
    service.record_version(history_id, "第二段译文", event_type="after_continue_click")

    assert service.final_text(history_id) == "第一段译文\n\n第二段译文"


def test_capture_normalization_preserves_srt_line_breaks() -> None:
    text = "966\r\n00:44:04,966 --> 00:44:06,499\r\n该怎么做好\r\n\r\n967\r\n"

    assert normalize_capture_text(text) == (
        "966\n00:44:04,966 --> 00:44:06,499\n该怎么做好\n\n967"
    )
