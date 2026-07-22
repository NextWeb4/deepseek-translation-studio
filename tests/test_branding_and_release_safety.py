


from __future__ import annotations

from pathlib import Path

import scripts.build_exe as build_exe


PROJECT_ROOT = Path(__file__).resolve().parents[1]
AUTHOR_NAME = "HaoXiang Huang"
AUTHOR_EMAIL = "Rays688888@Gmail.com"
AUTHOR_URL = "https://nextweb4.github.io/"


def test_author_identity_is_hardcoded_in_release_metadata() -> None:
    assert build_exe.AUTHOR_NAME == AUTHOR_NAME
    assert build_exe.AUTHOR_EMAIL == AUTHOR_EMAIL
    assert build_exe.AUTHOR_URL == AUTHOR_URL


def test_author_identity_is_present_in_public_user_surfaces() -> None:
    files = [
        PROJECT_ROOT / "README.md",
        PROJECT_ROOT / "src" / "ui" / "main_window.py",
        PROJECT_ROOT / "src" / "ui" / "conversation_window.py",
        PROJECT_ROOT / "scripts" / "build_exe.py",
    ]

    for path in files:
        text = path.read_text(encoding="utf-8")
        assert AUTHOR_NAME in text, path
        assert AUTHOR_EMAIL in text, path
        assert AUTHOR_URL in text, path


def test_release_artifacts_and_private_runtime_state_are_gitignored() -> None:
    gitignore = (PROJECT_ROOT / ".gitignore").read_text(encoding="utf-8")
    required_patterns = [
        "build/",
        "dist/",
        ".build_tools/",
        "*.exe",
        "*.msi",
        "*.zip",
        ".env",
        "*.key",
        "*.pem",
        "*.sqlite3",
        "logs/",
        "browser_profile/",
        "browser_profile_backups/",
        "data/",
    ]

    for pattern in required_patterns:
        assert pattern in gitignore


def test_github_release_publisher_uses_ephemeral_token_sources() -> None:
    script = (PROJECT_ROOT / "scripts" / "publish_github_release.ps1").read_text(encoding="utf-8")

    assert "GITHUB_TOKEN" in script
    assert "GH_TOKEN" in script
    assert "git credential fill" in script
    assert "get-token.ps1" in script
    assert ".extraHeader" in script
    assert "uploads.github.com" in script
    assert "dist\\packages\\DeepSeek Translation Studio-0.1.0.msi" in script
