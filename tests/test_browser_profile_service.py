from __future__ import annotations

import pytest

from src.config.settings import Settings
from src.services.browser_profile_service import rotate_browser_profile


def _settings(tmp_path, profile_name: str = "browser") -> Settings:
    return Settings(
        app_data_dir=tmp_path,
        database_path=tmp_path / "studio.sqlite3",
        browser_profile_dir=tmp_path / profile_name,
        log_dir=tmp_path / "logs",
        deepseek_api_key="",
        deepseek_api_base="https://api.deepseek.com",
        deepseek_model="deepseek-chat",
        deepseek_web_url="https://chat.deepseek.com/",
    )


def test_rotate_browser_profile_moves_existing_login_state_to_backup(tmp_path) -> None:
    settings = _settings(tmp_path)
    settings.browser_profile_dir.mkdir(parents=True)
    cookie_file = settings.browser_profile_dir / "Cookies"
    cookie_file.write_text("login-state", encoding="utf-8")

    result = rotate_browser_profile(settings)

    assert result.backup_path is not None
    assert result.profile_path == settings.browser_profile_dir
    assert settings.browser_profile_dir.exists()
    assert not cookie_file.exists()
    assert (result.backup_path / "Cookies").read_text(encoding="utf-8") == "login-state"


def test_rotate_browser_profile_creates_empty_profile_when_missing(tmp_path) -> None:
    settings = _settings(tmp_path)

    result = rotate_browser_profile(settings)

    assert result.backup_path is None
    assert settings.browser_profile_dir.exists()


def test_rotate_browser_profile_rejects_path_outside_app_data(tmp_path) -> None:
    settings = _settings(tmp_path)
    unsafe = Settings(
        app_data_dir=tmp_path / "app",
        database_path=tmp_path / "app" / "studio.sqlite3",
        browser_profile_dir=tmp_path / "outside",
        log_dir=tmp_path / "app" / "logs",
        deepseek_api_key="",
        deepseek_api_base=settings.deepseek_api_base,
        deepseek_model=settings.deepseek_model,
        deepseek_web_url=settings.deepseek_web_url,
    )

    with pytest.raises(RuntimeError, match="浏览器配置目录不在应用数据目录内"):
        rotate_browser_profile(unsafe)
