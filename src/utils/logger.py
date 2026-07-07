from __future__ import annotations

import sys
from pathlib import Path

from loguru import logger


def setup_logger(log_dir: Path) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    logger.remove()
    if sys.stderr is not None:
        logger.add(sys.stderr, level="INFO")
    logger.add(
        log_dir / "studio.log",
        rotation="5 MB",
        retention=5,
        encoding="utf-8",
        level="INFO",
    )


def safe_log_message(message: str) -> str:
    redacted = message
    for key in ("DEEPSEEK_API_KEY", "Authorization", "api_key"):
        redacted = redacted.replace(key, "[REDACTED]")
    return redacted
