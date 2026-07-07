from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from src.config.settings import Settings


@dataclass(frozen=True)
class BrowserProfileSwitchResult:
    backup_path: Path | None
    profile_path: Path


def rotate_browser_profile(settings: Settings) -> BrowserProfileSwitchResult:
    app_data_dir = settings.app_data_dir.resolve()
    profile_dir = settings.browser_profile_dir.resolve()
    try:
        profile_dir.relative_to(app_data_dir)
    except ValueError as exc:
        raise RuntimeError("浏览器配置目录不在应用数据目录内，已拒绝切换账号。") from exc
    if profile_dir == app_data_dir:
        raise RuntimeError("浏览器配置目录不能等于应用数据目录，已拒绝切换账号。")

    app_data_dir.mkdir(parents=True, exist_ok=True)
    if not profile_dir.exists():
        profile_dir.mkdir(parents=True, exist_ok=True)
        return BrowserProfileSwitchResult(backup_path=None, profile_path=profile_dir)

    backup_root = app_data_dir / "browser_profile_backups"
    backup_root.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_path = backup_root / f"{profile_dir.name}.{timestamp}"
    suffix = 1
    while backup_path.exists():
        backup_path = backup_root / f"{profile_dir.name}.{timestamp}.{suffix}"
        suffix += 1

    profile_dir.rename(backup_path)
    profile_dir.mkdir(parents=True, exist_ok=True)
    return BrowserProfileSwitchResult(backup_path=backup_path, profile_path=profile_dir)
