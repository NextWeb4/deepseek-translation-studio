from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication

from src.app import create_services
from src.config.constants import (
    ENGINE_API,
    ENGINE_WEB,
    GENERAL_CAPTURE_TEMPLATE_NAME,
    TASK_MODE_GENERAL_CAPTURE,
    TASK_MODE_TRANSLATION,
)
from src.config.settings import Settings
from src.models.translation_task import TranslationResult
from src.ui.main_window import MainWindow
from src.utils.logger import setup_logger


def _app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_engine_switch_hides_api_fields_in_web_mode(tmp_path) -> None:
    _app()
    settings = Settings.load()
    settings = Settings(
        app_data_dir=tmp_path,
        database_path=tmp_path / "studio.sqlite3",
        browser_profile_dir=tmp_path / "browser",
        log_dir=tmp_path / "logs",
        deepseek_api_key="",
        deepseek_api_base="https://api.deepseek.com",
        deepseek_model="deepseek-chat",
        deepseek_web_url="https://chat.deepseek.com/",
    )
    settings.ensure_dirs()
    setup_logger(settings.log_dir)
    window = MainWindow(settings, *create_services(settings))

    assert window.export_srt_button.text() == "导出 SRT"
    assert window.stop_button.text() == "停止"
    assert window.switch_web_account_button.text() == "切换 Web 账号"
    assert window.fetch_models_button.text() == "获取模型"
    assert window.test_api_button.text() == "测试 API"
    assert window.engine_combo.currentData() == ENGINE_WEB
    assert window.task_mode_combo.currentData() == TASK_MODE_TRANSLATION
    assert window.api_key_input.isHidden()
    assert window.fetch_models_button.isHidden()
    assert window.test_api_button.isHidden()
    assert not window.auto_continue_toggle.isHidden()
    assert not window.stop_button.isHidden()
    assert not window.stop_button.isEnabled()
    assert not window.switch_web_account_button.isHidden()
    assert window.switch_web_account_button.isEnabled()

    window.engine_combo.setCurrentIndex(window.engine_combo.findData(ENGINE_WEB))
    window.on_engine_changed()

    assert window.api_key_input.isHidden()
    assert not window.auto_continue_toggle.isHidden()

    window.engine_combo.setCurrentIndex(window.engine_combo.findData(ENGINE_API))
    window.on_engine_changed()

    assert not window.api_key_input.isHidden()
    assert not window.fetch_models_button.isHidden()
    assert not window.test_api_button.isHidden()
    assert window.fetch_models_button.isEnabled()
    assert window.test_api_button.isEnabled()
    assert window.auto_continue_toggle.isHidden()
    assert window.stop_button.isHidden()
    assert window.switch_web_account_button.isHidden()
    window.close()


def test_general_capture_mode_updates_template_and_result_labels(tmp_path) -> None:
    _app()
    settings = Settings(
        app_data_dir=tmp_path,
        database_path=tmp_path / "studio.sqlite3",
        browser_profile_dir=tmp_path / "browser",
        log_dir=tmp_path / "logs",
        deepseek_api_key="",
        deepseek_api_base="https://api.deepseek.com",
        deepseek_model="deepseek-chat",
        deepseek_web_url="https://chat.deepseek.com/",
    )
    settings.ensure_dirs()
    setup_logger(settings.log_dir)
    window = MainWindow(settings, *create_services(settings))

    window.task_mode_combo.setCurrentIndex(
        window.task_mode_combo.findData(TASK_MODE_GENERAL_CAPTURE)
    )

    assert window.task_mode_combo.currentData() == TASK_MODE_GENERAL_CAPTURE
    assert window.start_button.text() == "开始捕获"
    assert window.input_section_label.text() == "提示词 / 输入内容"
    assert window.result_section_label.text() == "捕获结果"
    assert window.export_srt_button.isHidden()
    assert window.best_length_label.text() == "当前有效内容长度：0"
    assert window._selected_template() is not None
    assert window._selected_template().name == GENERAL_CAPTURE_TEMPLATE_NAME

    window.on_status_ready(
        {
            "capture_status": "snapshot_capture",
            "best_length": 42,
            "continue_click_count": 0,
        }
    )

    assert window.best_length_label.text() == "当前有效内容长度：42"
    window.close()


def test_api_model_fetch_result_updates_model_selector(tmp_path) -> None:
    _app()
    settings = Settings(
        app_data_dir=tmp_path,
        database_path=tmp_path / "studio.sqlite3",
        browser_profile_dir=tmp_path / "browser",
        log_dir=tmp_path / "logs",
        deepseek_api_key="",
        deepseek_api_base="https://api.deepseek.com",
        deepseek_model="deepseek-chat",
        deepseek_web_url="https://chat.deepseek.com/",
    )
    settings.ensure_dirs()
    setup_logger(settings.log_dir)
    window = MainWindow(settings, *create_services(settings))
    window.engine_combo.setCurrentIndex(window.engine_combo.findData(ENGINE_API))

    window.on_api_operation_succeeded(
        "models",
        ["deepseek-chat", "deepseek-reasoner"],
    )

    assert window.api_model_input.count() == 2
    assert window.api_model_input.currentText() == "deepseek-chat"
    assert "已获取 API 模型" in window.log_panel.toPlainText()
    window.close()


def test_clear_button_resets_reusable_input_and_result(tmp_path) -> None:
    _app()
    settings = Settings(
        app_data_dir=tmp_path,
        database_path=tmp_path / "studio.sqlite3",
        browser_profile_dir=tmp_path / "browser",
        log_dir=tmp_path / "logs",
        deepseek_api_key="",
        deepseek_api_base="https://api.deepseek.com",
        deepseek_model="deepseek-chat",
        deepseek_web_url="https://chat.deepseek.com/",
    )
    settings.ensure_dirs()
    setup_logger(settings.log_dir)
    window = MainWindow(settings, *create_services(settings))

    assert window.clear_button.text() == "清空"

    window.source_input.setPlainText("source")
    window.result_output.setPlainText("translated")
    window.prompt_preview.setPlainText("prompt")
    window.last_result = TranslationResult("translated", "success", history_id=1)
    window.continue_count_label.setText("已自动继续生成 3 次")
    window.capture_status_label.setText("当前捕获状态：snapshot_capture")
    window.best_length_label.setText("当前有效译文长度：100")

    window.clear_workspace()

    assert window.source_input.toPlainText() == ""
    assert window.result_output.toPlainText() == ""
    assert window.prompt_preview.toPlainText() == ""
    assert window.last_result is None
    assert window.continue_count_label.text() == "已自动继续生成 0 次"
    assert window.capture_status_label.text() == "当前捕获状态：就绪"
    assert window.best_length_label.text() == "当前有效译文长度：0"
    window.close()


def test_status_label_uses_subtitle_counts_when_available(tmp_path) -> None:
    _app()
    settings = Settings(
        app_data_dir=tmp_path,
        database_path=tmp_path / "studio.sqlite3",
        browser_profile_dir=tmp_path / "browser",
        log_dir=tmp_path / "logs",
        deepseek_api_key="",
        deepseek_api_base="https://api.deepseek.com",
        deepseek_model="deepseek-chat",
        deepseek_web_url="https://chat.deepseek.com/",
    )
    settings.ensure_dirs()
    setup_logger(settings.log_dir)
    window = MainWindow(settings, *create_services(settings))

    window.on_status_ready(
        {
            "capture_status": "snapshot_capture",
            "best_length": 156966,
            "continue_click_count": 0,
            "subtitle_completed_count": 3947,
            "subtitle_total_count": 3947,
        }
    )

    assert window.best_length_label.text() == "当前有效字幕条数：3947/3947"
    window.close()


def test_result_updates_scroll_to_latest_text(tmp_path) -> None:
    _app()
    settings = Settings(
        app_data_dir=tmp_path,
        database_path=tmp_path / "studio.sqlite3",
        browser_profile_dir=tmp_path / "browser",
        log_dir=tmp_path / "logs",
        deepseek_api_key="",
        deepseek_api_base="https://api.deepseek.com",
        deepseek_model="deepseek-chat",
        deepseek_web_url="https://chat.deepseek.com/",
    )
    settings.ensure_dirs()
    setup_logger(settings.log_dir)
    window = MainWindow(settings, *create_services(settings))

    text = "\n\n".join(
        f"{index}\n00:00:{index % 60:02d},000 --> 00:00:{index % 60:02d},500\n译文{index}"
        for index in range(1, 120)
    )
    window.on_text_ready(text)

    assert window.result_output.textCursor().atEnd()
    window.close()


def test_stop_button_requests_worker_stop(tmp_path) -> None:
    _app()
    settings = Settings(
        app_data_dir=tmp_path,
        database_path=tmp_path / "studio.sqlite3",
        browser_profile_dir=tmp_path / "browser",
        log_dir=tmp_path / "logs",
        deepseek_api_key="",
        deepseek_api_base="https://api.deepseek.com",
        deepseek_model="deepseek-chat",
        deepseek_web_url="https://chat.deepseek.com/",
    )
    settings.ensure_dirs()
    setup_logger(settings.log_dir)
    window = MainWindow(settings, *create_services(settings))

    class _RunningThread:
        def isRunning(self) -> bool:
            return True

    class _Worker:
        def __init__(self) -> None:
            self.stop_requested = False

        def request_stop(self) -> None:
            self.stop_requested = True

    worker = _Worker()
    window.worker_thread = _RunningThread()  # type: ignore[assignment]
    window.worker = worker  # type: ignore[assignment]
    window.stop_button.setEnabled(True)

    window.stop_translation()

    assert worker.stop_requested is True
    assert not window.stop_button.isEnabled()
    assert window.capture_status_label.text() == "当前捕获状态：已请求停止，正在整理 SRT"
    window.close()


def test_close_event_requests_stop_instead_of_destroying_running_worker(tmp_path) -> None:
    _app()
    settings = Settings(
        app_data_dir=tmp_path,
        database_path=tmp_path / "studio.sqlite3",
        browser_profile_dir=tmp_path / "browser",
        log_dir=tmp_path / "logs",
        deepseek_api_key="",
        deepseek_api_base="https://api.deepseek.com",
        deepseek_model="deepseek-chat",
        deepseek_web_url="https://chat.deepseek.com/",
    )
    settings.ensure_dirs()
    setup_logger(settings.log_dir)
    window = MainWindow(settings, *create_services(settings))

    class _RunningThread:
        def isRunning(self) -> bool:
            return True

    class _Worker:
        def __init__(self) -> None:
            self.stop_requested = False

        def request_stop(self) -> None:
            self.stop_requested = True

    worker = _Worker()
    window.worker_thread = _RunningThread()  # type: ignore[assignment]
    window.worker = worker  # type: ignore[assignment]
    event = QCloseEvent()

    window.closeEvent(event)

    assert worker.stop_requested is True
    assert not event.isAccepted()
    assert window.capture_status_label.text() == "当前捕获状态：已请求停止，正在整理 SRT"
    window.worker_thread = None
    window.worker = None
    window.close()
