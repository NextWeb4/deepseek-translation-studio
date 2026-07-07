from __future__ import annotations

import re
from pathlib import Path

from src.models.history import HistoryRecord


class ExportService:
    def export_txt(self, record: HistoryRecord, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self._plain_text(record), encoding="utf-8-sig")

    def export_markdown(self, record: HistoryRecord, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self._markdown(record), encoding="utf-8")

    def export_srt(self, record: HistoryRecord, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(record.translated_text.strip() + "\n", encoding="utf-8-sig")

    def _plain_text(self, record: HistoryRecord) -> str:
        return (
            f"原文:\n{record.source_text}\n\n"
            f"译文:\n{record.translated_text}\n\n"
            f"Prompt:\n{record.prompt_text}\n\n"
            f"引擎: {record.engine}\n"
            f"状态: {record.status}\n"
            f"创建时间: {record.created_at}\n"
            f"备注: {record.note}\n"
        )

    def _markdown(self, record: HistoryRecord) -> str:
        return (
            "# DeepSeek Translation Studio 导出\n\n"
            "## 原文\n\n"
            f"{record.source_text}\n\n"
            "## 译文\n\n"
            f"{record.translated_text}\n\n"
            "## Prompt\n\n"
            f"{self._markdown_code_block(record.prompt_text)}\n\n"
            "## 元数据\n\n"
            f"- 引擎: {record.engine}\n"
            f"- 状态: {record.status}\n"
            f"- 创建时间: {record.created_at}\n"
            f"- 备注: {record.note}\n"
        )

    @staticmethod
    def _markdown_code_block(text: str) -> str:
        longest_backtick_run = max(
            (len(match.group(0)) for match in re.finditer(r"`+", text)),
            default=0,
        )
        fence = "`" * max(3, longest_backtick_run + 1)
        return f"{fence}text\n{text}\n{fence}"
