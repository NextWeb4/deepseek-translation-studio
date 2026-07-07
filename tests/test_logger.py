from __future__ import annotations

import sys

from loguru import logger

from src.utils.logger import setup_logger


def test_setup_logger_works_without_stderr(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(sys, "stderr", None)

    setup_logger(tmp_path)
    logger.info("windowed exe logging works")

    assert (tmp_path / "studio.log").exists()
    assert "windowed exe logging works" in (tmp_path / "studio.log").read_text(
        encoding="utf-8"
    )
