from __future__ import annotations

from PySide6.QtWidgets import QTextEdit


class LogPanel(QTextEdit):
    def __init__(self) -> None:
        super().__init__()
        self.setReadOnly(True)
        self.setMinimumHeight(120)

    def append_log(self, message: str) -> None:
        self.append(message)

