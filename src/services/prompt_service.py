from __future__ import annotations

from src.models.prompt import PromptTemplate


class PromptError(ValueError):
    pass


class PromptService:
    def build_prompt(
        self,
        template: PromptTemplate,
        source_text: str,
        prefix: str = "",
        suffix: str = "",
        glossary_text: str = "",
        temporary_requirement: str = "",
    ) -> str:
        if "{{TEXT}}" not in template.content:
            raise PromptError("Prompt 模板必须包含 {{TEXT}} 占位符。")
        if not source_text.strip():
            raise PromptError("原文不能为空。")

        text_layers = [
            ("术语库要求", glossary_text.strip()),
            ("固定前缀", prefix.strip()),
            ("临时补充要求", temporary_requirement.strip()),
            ("原文内容", source_text.strip()),
            ("固定后缀", suffix.strip()),
        ]
        layered_text = "\n\n".join(
            f"{title}：\n{content}" for title, content in text_layers if content
        )
        return template.content.replace("{{TEXT}}", layered_text)
