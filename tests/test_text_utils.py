from __future__ import annotations

from src.utils.text_utils import shorten


def test_shorten() -> None:
    assert shorten("a b c", limit=10) == "a b c"
    assert shorten("abcdefghijk", limit=8) == "abcde..."

