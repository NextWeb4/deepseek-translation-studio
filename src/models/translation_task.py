from __future__ import annotations

from dataclasses import dataclass

from src.config.constants import TASK_MODE_TRANSLATION


@dataclass(frozen=True)
class TranslationRequest:
    source_text: str
    prompt_text: str
    engine: str
    task_mode: str = TASK_MODE_TRANSLATION
    prefix: str = ""
    suffix: str = ""
    api_key: str = ""
    api_base_url: str = ""
    api_model: str = ""
    auto_continue_enabled: bool = True
    max_continue_clicks: int = 5
    continue_check_interval_ms: int = 800
    continue_click_cooldown_ms: int = 2000


@dataclass(frozen=True)
class TranslationResult:
    translated_text: str
    status: str
    note: str = ""
    history_id: int | None = None
