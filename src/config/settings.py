from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from src.config.constants import (
    DEFAULT_DEEPSEEK_API_BASE,
    DEFAULT_DEEPSEEK_MODEL,
    DEFAULT_DEEPSEEK_WEB_URL,
)


def _default_app_data_dir(app_dir_name: str = "DeepSeekTranslationStudio") -> Path:
    local_app_data = os.getenv("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / app_dir_name
    return Path.home() / f".{app_dir_name.lower()}"


@dataclass(frozen=True)
class Settings:
    app_data_dir: Path
    database_path: Path
    browser_profile_dir: Path
    log_dir: Path
    deepseek_api_key: str
    deepseek_api_base: str
    deepseek_model: str
    deepseek_web_url: str

    @classmethod
    def load(
        cls,
        *,
        app_data_env: str = "DST_APP_DATA_DIR",
        default_app_dir_name: str = "DeepSeekTranslationStudio",
    ) -> "Settings":
        app_data_dir = Path(
            os.getenv(
                app_data_env,
                str(_default_app_data_dir(default_app_dir_name)),
            )
        ).expanduser()
        return cls(
            app_data_dir=app_data_dir,
            database_path=app_data_dir / "studio.sqlite3",
            browser_profile_dir=app_data_dir / "browser_profile",
            log_dir=app_data_dir / "logs",
            deepseek_api_key=os.getenv("DEEPSEEK_API_KEY", ""),
            deepseek_api_base=os.getenv("DEEPSEEK_API_BASE", DEFAULT_DEEPSEEK_API_BASE),
            deepseek_model=os.getenv("DEEPSEEK_MODEL", DEFAULT_DEEPSEEK_MODEL),
            deepseek_web_url=os.getenv("DEEPSEEK_WEB_URL", DEFAULT_DEEPSEEK_WEB_URL),
        )

    def ensure_dirs(self) -> None:
        self.app_data_dir.mkdir(parents=True, exist_ok=True)
        self.browser_profile_dir.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)
