from __future__ import annotations

from PySide6.QtWidgets import QTextEdit


class ResultPanel(QTextEdit):
    def __init__(self) -> None:
        super().__init__()
        self.setReadOnly(True)
        self.setPlaceholderText("翻译结果会显示在这里。")

