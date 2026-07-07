from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from src.app import create_services
from src.config.constants import (
    CONVERSATION_APP_NAME,
    GENERAL_CAPTURE_TEMPLATE_NAME,
)
from src.config.settings import Settings
from src.ui.conversation_window import ConversationWindow
from src.utils.logger import setup_logger


def _app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _settings(tmp_path) -> Settings:
    return Settings(
        app_data_dir=tmp_path,
        database_path=tmp_path / "studio.sqlite3",
        browser_profile_dir=tmp_path / "browser",
        log_dir=tmp_path / "logs",
        deepseek_api_key="",
        deepseek_api_base="https://api.deepseek.com",
        deepseek_model="deepseek-chat",
        deepseek_web_url="https://chat.deepseek.com/",
    )


def test_conversation_window_is_separate_general_capture_surface(tmp_path) -> None:
    _app()
    settings = _settings(tmp_path)
    settings.ensure_dirs()
    setup_logger(settings.log_dir)
    window = ConversationWindow(settings, *create_services(settings))

    assert CONVERSATION_APP_NAME in window.windowTitle()
    assert window.start_button.text() == "开始捕获"
    assert window.stop_button.text() == "停止"
    assert window.export_txt_button.text() == "导出 TXT"
    assert window.export_md_button.text() == "导出 Markdown"
    assert not hasattr(window, "export_srt_button")
    assert not hasattr(window, "engine_combo")
    assert not hasattr(window, "task_mode_combo")
    assert not hasattr(window, "api_key_input")
    assert window._selected_template() is not None
    assert window._selected_template().name == GENERAL_CAPTURE_TEMPLATE_NAME
    assert window.capture_status_label.text() == "当前捕获状态：就绪"
    assert window.best_length_label.text() == "当前有效内容长度：0"
    window.close()


def test_conversation_settings_uses_separate_data_env(monkeypatch, tmp_path) -> None:
    target = tmp_path / "conversation-data"
    monkeypatch.setenv("DCC_APP_DATA_DIR", str(target))

    settings = Settings.load(
        app_data_env="DCC_APP_DATA_DIR",
        default_app_dir_name="DeepSeekConversationCapture",
    )

    assert settings.app_data_dir == target
    assert settings.database_path == target / "studio.sqlite3"
    assert settings.browser_profile_dir == target / "browser_profile"
