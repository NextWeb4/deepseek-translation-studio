from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from src.config.settings import Settings
from src.database.db import Database
from src.database.repositories import (
    CaptureVersionRepository,
    HistoryRepository,
    PromptTemplateRepository,
)
from src.engines.deepseek_api import DeepSeekApiEngine
from src.engines.deepseek_web import DeepSeekWebEngine
from src.services.capture_service import CaptureService
from src.services.export_service import ExportService
from src.services.history_service import HistoryService
from src.services.prompt_service import PromptService
from src.services.translation_service import TranslationService
from src.utils.logger import setup_logger


def bundled_chromium_executable() -> Path | None:
    if not getattr(sys, "frozen", False):
        return None

    runtime_root = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    browser_root = (
        runtime_root
        / "playwright"
        / "driver"
        / "package"
        / ".local-browsers"
    )
    for executable in sorted(browser_root.glob("chromium-*/chrome-win64/chrome.exe")):
        if executable.exists():
            return executable
    return None


def create_services(settings: Settings) -> tuple[
    PromptTemplateRepository,
    PromptService,
    TranslationService,
    HistoryService,
    ExportService,
]:
    database = Database(settings.database_path)
    database.initialize()
    prompt_repository = PromptTemplateRepository(database)
    prompt_repository.seed_from_json(
        path=Path(__file__).parent / "resources" / "default_prompts.json"
    )
    history_repository = HistoryRepository(database)
    capture_repository = CaptureVersionRepository(database)

    prompt_service = PromptService()
    history_service = HistoryService(history_repository)
    capture_service = CaptureService(capture_repository)
    export_service = ExportService()
    translation_service = TranslationService(
        history_service=history_service,
        capture_service=capture_service,
        api_engine=DeepSeekApiEngine(settings),
        web_engine=DeepSeekWebEngine(settings),
    )
    return (
        prompt_repository,
        prompt_service,
        translation_service,
        history_service,
        export_service,
    )


def run(smoke_test: bool = False) -> int:
    from src.ui.main_window import MainWindow

    settings = Settings.load()
    settings.ensure_dirs()
    setup_logger(settings.log_dir)
    app = QApplication(sys.argv)
    services = create_services(settings)
    window = MainWindow(settings, *services)
    window.show()
    if smoke_test:
        QTimer.singleShot(200, app.quit)
    return app.exec()


def run_conversation(smoke_test: bool = False) -> int:
    from src.ui.conversation_window import ConversationWindow

    settings = Settings.load(
        app_data_env="DCC_APP_DATA_DIR",
        default_app_dir_name="DeepSeekConversationCapture",
    )
    settings.ensure_dirs()
    setup_logger(settings.log_dir)
    app = QApplication(sys.argv)
    services = create_services(settings)
    window = ConversationWindow(settings, *services)
    window.show()
    if smoke_test:
        QTimer.singleShot(200, app.quit)
    return app.exec()


async def _playwright_smoke_test_async() -> None:
    settings = Settings.load()
    settings.ensure_dirs()
    setup_logger(settings.log_dir)
    from playwright.async_api import async_playwright

    with tempfile.TemporaryDirectory(prefix="dst-playwright-smoke-") as profile_dir:
        async with async_playwright() as playwright:
            launch_options = {
                "user_data_dir": profile_dir,
                "headless": True,
            }
            chromium_executable = bundled_chromium_executable()
            if chromium_executable is not None:
                launch_options["executable_path"] = str(chromium_executable)
            context = await playwright.chromium.launch_persistent_context(
                **launch_options,
            )
            await context.close()


def run_playwright_smoke_test() -> int:
    asyncio.run(_playwright_smoke_test_async())
    return 0
