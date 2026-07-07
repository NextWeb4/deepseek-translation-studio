from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PromptTemplate:
    id: int | None
    name: str
    category: str
    content: str
    is_favorite: bool = False
    is_builtin: bool = False
    created_at: str = ""
    updated_at: str = ""

