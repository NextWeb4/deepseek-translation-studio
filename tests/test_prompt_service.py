from __future__ import annotations

import pytest

from src.models.prompt import PromptTemplate
from src.services.prompt_service import PromptError, PromptService


def test_build_prompt_layers_text() -> None:
    template = PromptTemplate(
        id=1,
        name="通用",
        category="基础",
        content="请翻译：\n{{TEXT}}",
    )
    prompt = PromptService().build_prompt(
        template=template,
        source_text="Hello",
        prefix="Use academic tone.",
        suffix="Return only translation.",
    )

    assert "固定前缀" in prompt
    assert "Use academic tone." in prompt
    assert "原文内容" in prompt
    assert "Hello" in prompt
    assert "固定后缀" in prompt
    assert "Return only translation." in prompt


def test_build_prompt_requires_placeholder() -> None:
    template = PromptTemplate(id=1, name="bad", category="", content="No placeholder")

    with pytest.raises(PromptError):
        PromptService().build_prompt(template=template, source_text="Hello")


def test_build_prompt_keeps_srt_source_in_original_template_flow() -> None:
    template = PromptTemplate(
        id=1,
        name="字幕翻译",
        category="字幕",
        content="请翻译成中文，只要字幕译文。\n{{TEXT}}",
    )
    source = "1\n00:00:00,000 --> 00:00:01,000\nhello\n"

    prompt = PromptService().build_prompt(template=template, source_text=source)

    assert "只输出一个合法 JSON 对象" not in prompt
    assert "原文内容" in prompt
    assert "00:00:00,000 --> 00:00:01,000" in prompt
    assert "hello" in prompt
