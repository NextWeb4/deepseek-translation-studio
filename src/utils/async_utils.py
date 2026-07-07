from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import TypeVar

T = TypeVar("T")


def run_coro(coro: Awaitable[T]) -> T:
    return asyncio.run(coro)

