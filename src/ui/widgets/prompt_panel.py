from __future__ import annotations

from PySide6.QtWidgets import QComboBox

from src.models.prompt import PromptTemplate


class PromptTemplateCombo(QComboBox):
    def set_templates(self, templates: list[PromptTemplate]) -> None:
        self.clear()
        for template in templates:
            label = f"{template.name} ({template.category})" if template.category else template.name
            self.addItem(label, template.id)

