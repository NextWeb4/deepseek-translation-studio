from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Callable

LogCallback = Callable[[str], None]


class TranslationEngine(ABC):
    name: str

    @abstractmethod
    async def translate(self, prompt_text: str, on_log: LogCallback | None = None) -> str:
        raise NotImplementedError

