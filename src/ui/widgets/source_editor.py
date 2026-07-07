from __future__ import annotations

from PySide6.QtWidgets import QTextEdit


class SourceEditor(QTextEdit):
    def __init__(self) -> None:
        super().__init__()
        self.setPlaceholderText("请输入需要翻译的原文。")

