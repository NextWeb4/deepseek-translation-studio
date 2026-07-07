from __future__ import annotations

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QWidget


DARK_STYLE = """
QWidget {
    background: #0a0f16;
    color: #e7edf5;
    font-size: 13px;
}

QMainWindow {
    background: #0a0f16;
}

QLabel {
    color: #c9d7e3;
    padding: 2px 0;
}

QLabel#sectionLabel {
    color: #f0f6fc;
    font-weight: 700;
    letter-spacing: 0;
    padding: 4px 0 6px 0;
}

QWidget#brandHeader {
    background: #0d1621;
    border: 1px solid #1f2a37;
    border-radius: 8px;
}

QLabel#brandTitle {
    color: #f0f6fc;
    font-size: 13px;
}

QLabel#brandTitle span {
    color: #8b9bad;
}

QLabel#authorLabel {
    color: #93a4b7;
    font-size: 12px;
}

QLabel#authorLabel a {
    color: #7dd3fc;
    text-decoration: none;
}

QWidget#sidePanel, QWidget#workPanel, QWidget#resultPanel {
    background: #0d1117;
    border: 1px solid #1f2937;
    border-radius: 8px;
}

QTextEdit, QLineEdit, QComboBox, QSpinBox, QListWidget {
    background: #111821;
    border: 1px solid #273344;
    border-radius: 6px;
    color: #e7edf5;
    padding: 6px 8px;
    selection-background-color: #2563eb;
    selection-color: #ffffff;
}

QTextEdit:focus, QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
    border: 1px solid #7dd3fc;
    background: #0f1722;
}

QTextEdit:read-only {
    background: #0b1320;
    color: #dce6f0;
}

QComboBox::drop-down, QSpinBox::up-button, QSpinBox::down-button {
    border: 0;
    width: 18px;
}

QPushButton {
    background: #172033;
    border: 1px solid #2a3a4f;
    border-radius: 6px;
    color: #f0f6fc;
    padding: 7px 13px;
    min-height: 18px;
}

QPushButton:hover {
    background: #213047;
    border-color: #7dd3fc;
}

QPushButton:pressed {
    background: #111827;
}

QPushButton:disabled {
    color: #6b7a8d;
    background: #111821;
    border-color: #1f2937;
}

QPushButton#primaryButton {
    background: #1f883d;
    border-color: #33b864;
    color: #ffffff;
}

QPushButton#primaryButton:hover {
    background: #2fa65a;
}

QPushButton#dangerButton {
    background: #37171c;
    border-color: #ff6b66;
    color: #ffe2df;
}

QPushButton#dangerButton:hover {
    background: #5a1f22;
}

QPushButton#tonalButton {
    background: #142033;
    border-color: #28435f;
    color: #d8ecff;
}

QPushButton#tonalButton:hover {
    background: #1b2b45;
    border-color: #7dd3fc;
}

QToolBar, QStatusBar {
    background: #060a10;
    border: 0;
    spacing: 8px;
    padding: 8px;
}

QToolBar {
    border-bottom: 1px solid #1f2937;
}

QStatusBar {
    border-top: 1px solid #1f2937;
    color: #93a4b7;
}

QFormLayout {
    margin: 0;
}

QSplitter::handle {
    background: #1f2937;
}

QScrollBar:vertical, QScrollBar:horizontal {
    background: #0a0f16;
    border: 0;
    width: 12px;
    height: 12px;
}

QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    background: #334155;
    border-radius: 6px;
    min-height: 28px;
    min-width: 28px;
}

QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {
    background: #4b5f7a;
}

QScrollBar::add-line, QScrollBar::sub-line {
    border: 0;
    background: transparent;
    width: 0;
    height: 0;
}

QCheckBox {
    spacing: 8px;
    color: #c9d7e3;
}

QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #334155;
    background: #111821;
}

QCheckBox::indicator:checked {
    background: #2563eb;
    border-color: #7dd3fc;
}

QMessageBox {
    background: #0d1117;
}
"""


def apply_dark_mode(widget: QWidget, enabled: bool) -> None:
    widget.setFont(QFont("Microsoft YaHei UI", 10))
    widget.setStyleSheet(DARK_STYLE if enabled else "")
