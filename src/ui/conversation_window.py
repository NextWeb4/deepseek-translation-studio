from __future__ import annotations

import asyncio
from pathlib import Path
from threading import Event

from loguru import logger
from PySide6.QtCore import QObject, QThread, Signal, Slot
from PySide6.QtGui import QCloseEvent, QIcon, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStyle,
    QSpinBox,
    QSplitter,
    QTextEdit,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from src.config.constants import (
    CONVERSATION_APP_NAME,
    CONVERSATION_APP_NAME_ZH,
    DEFAULT_CONTINUE_CHECK_INTERVAL_MS,
    DEFAULT_MAX_CONTINUE_CLICKS,
    ENGINE_WEB,
    GENERAL_CAPTURE_TEMPLATE_NAME,
    TASK_MODE_GENERAL_CAPTURE,
)
from src.config.settings import Settings
from src.database.repositories import PromptTemplateRepository
from src.models.prompt import PromptTemplate
from src.models.translation_task import TranslationRequest, TranslationResult
from src.services.browser_profile_service import rotate_browser_profile
from src.services.export_service import ExportService
from src.services.history_service import HistoryService
from src.services.prompt_service import PromptError, PromptService
from src.services.translation_service import TranslationService
from src.ui.theme import apply_dark_mode
from src.ui.widgets.log_panel import LogPanel
from src.ui.widgets.prompt_panel import PromptTemplateCombo
from src.ui.widgets.result_panel import ResultPanel
from src.ui.widgets.source_editor import SourceEditor


class ConversationWorker(QObject):
    text_ready = Signal(str)
    log_ready = Signal(str)
    status_ready = Signal(object)
    finished = Signal(object)

    def __init__(self, service: TranslationService, request: TranslationRequest) -> None:
        super().__init__()
        self.service = service
        self.request = request
        self._stop_requested = Event()

    @Slot()
    def request_stop(self) -> None:
        self._stop_requested.set()

    def should_stop(self) -> bool:
        return self._stop_requested.is_set()

    @Slot()
    def run(self) -> None:
        result = asyncio.run(
            self.service.translate(
                self.request,
                on_text=self.text_ready.emit,
                on_log=self.log_ready.emit,
                on_status=self.status_ready.emit,
                should_stop=self.should_stop,
            )
        )
        self.finished.emit(result)


class ConversationWindow(QMainWindow):
    def __init__(
        self,
        settings: Settings,
        prompt_repository: PromptTemplateRepository,
        prompt_service: PromptService,
        translation_service: TranslationService,
        history_service: HistoryService,
        export_service: ExportService,
    ) -> None:
        super().__init__()
        self.settings = settings
        self.prompt_repository = prompt_repository
        self.prompt_service = prompt_service
        self.translation_service = translation_service
        self.history_service = history_service
        self.export_service = export_service
        self.templates: dict[int, PromptTemplate] = {}
        self.last_result: TranslationResult | None = None
        self.worker_thread: QThread | None = None
        self.worker: ConversationWorker | None = None
        self._loading_template = False

        self.setWindowTitle(f"{CONVERSATION_APP_NAME} - {CONVERSATION_APP_NAME_ZH}")
        icon_path = Path(__file__).resolve().parents[1] / "resources" / "icons" / "app_icon.ico"
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))
        self.resize(1120, 760)
        self._build_ui()
        self._load_templates()
        self._connect_signals()
        self.update_prompt_preview()

    def _build_ui(self) -> None:
        self.toolbar = QToolBar("主工具栏")
        self.addToolBar(self.toolbar)
        self.start_button = QPushButton("开始捕获")
        self.stop_button = QPushButton("停止")
        self.stop_button.setEnabled(False)
        self.switch_web_account_button = QPushButton("切换 Web 账号")
        self.clear_button = QPushButton("清空")
        self.export_txt_button = QPushButton("导出 TXT")
        self.export_md_button = QPushButton("导出 Markdown")
        self.dark_mode_toggle = QCheckBox("深色模式")
        self.dark_mode_toggle.setChecked(True)
        self.start_button.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay))
        self.stop_button.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MediaStop))
        self.switch_web_account_button.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_BrowserReload))
        self.clear_button.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DialogResetButton))
        self.export_txt_button.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DialogSaveButton))
        self.export_md_button.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DialogSaveButton))
        self.start_button.setObjectName("primaryButton")
        self.stop_button.setObjectName("dangerButton")
        self.switch_web_account_button.setObjectName("tonalButton")
        self.clear_button.setObjectName("tonalButton")
        self.export_txt_button.setObjectName("tonalButton")
        self.export_md_button.setObjectName("tonalButton")
        self.toolbar.addWidget(self.start_button)
        self.toolbar.addWidget(self.stop_button)
        self.toolbar.addWidget(self.switch_web_account_button)
        self.toolbar.addWidget(self.clear_button)
        self.toolbar.addWidget(self.export_txt_button)
        self.toolbar.addWidget(self.export_md_button)
        self.toolbar.addWidget(self.dark_mode_toggle)

        self.template_combo = PromptTemplateCombo()
        self.template_content_editor = QTextEdit()
        self.template_content_editor.setPlaceholderText("Prompt 模板内容，必须包含 {{TEXT}}。")
        self.template_content_editor.setMinimumHeight(170)
        self.save_template_button = QPushButton("保存模板")
        self.prefix_input = QTextEdit()
        self.prefix_input.setPlaceholderText("固定前缀，例如角色、语气、输出格式。")
        self.prefix_input.setMaximumHeight(90)
        self.suffix_input = QTextEdit()
        self.suffix_input.setPlaceholderText("固定后缀，例如额外限制。")
        self.suffix_input.setMaximumHeight(90)

        self.auto_continue_toggle = QCheckBox("自动继续生成")
        self.auto_continue_toggle.setChecked(True)
        self.max_continue_label = QLabel("最大继续次数")
        self.max_continue_input = QSpinBox()
        self.max_continue_input.setRange(0, 20)
        self.max_continue_input.setValue(DEFAULT_MAX_CONTINUE_CLICKS)
        self.continue_interval_label = QLabel("截断检测延迟 ms")
        self.continue_interval_input = QSpinBox()
        self.continue_interval_input.setRange(500, 5000)
        self.continue_interval_input.setSingleStep(100)
        self.continue_interval_input.setValue(DEFAULT_CONTINUE_CHECK_INTERVAL_MS)

        left_panel = QWidget()
        left_panel.setObjectName("sidePanel")
        left_layout = QFormLayout(left_panel)
        left_layout.addRow("Prompt 模板", self.template_combo)
        left_layout.addRow("模板内容", self.template_content_editor)
        left_layout.addRow("", self.save_template_button)
        left_layout.addRow("固定前缀", self.prefix_input)
        left_layout.addRow("固定后缀", self.suffix_input)
        left_layout.addRow("", self.auto_continue_toggle)
        left_layout.addRow(self.max_continue_label, self.max_continue_input)
        left_layout.addRow(self.continue_interval_label, self.continue_interval_input)

        self.source_input = SourceEditor()
        self.source_input.setPlaceholderText("请输入要发送给 DeepSeek Web 的提示词或内容。")
        self.prompt_preview = QTextEdit()
        self.prompt_preview.setReadOnly(True)
        self.prompt_preview.setPlaceholderText("最终 Prompt 预览会自动生成。")
        middle_panel = QWidget()
        middle_panel.setObjectName("workPanel")
        middle_layout = QVBoxLayout(middle_panel)
        middle_layout.addWidget(self._section_label("提示词 / 输入内容"))
        middle_layout.addWidget(self.source_input, 3)
        middle_layout.addWidget(self._section_label("最终 Prompt 预览"))
        middle_layout.addWidget(self.prompt_preview, 2)

        self.result_output = ResultPanel()
        self.result_output.setPlaceholderText("捕获结果会显示在这里。")
        self.continue_count_label = QLabel("已自动继续生成 0 次")
        self.capture_status_label = QLabel("当前捕获状态：就绪")
        self.best_length_label = QLabel("当前有效内容长度：0")
        right_panel = QWidget()
        right_panel.setObjectName("resultPanel")
        right_layout = QVBoxLayout(right_panel)
        right_layout.addWidget(self._section_label("捕获结果"))
        right_layout.addWidget(self.continue_count_label)
        right_layout.addWidget(self.capture_status_label)
        right_layout.addWidget(self.best_length_label)
        right_layout.addWidget(self.result_output)

        splitter = QSplitter()
        splitter.addWidget(left_panel)
        splitter.addWidget(middle_panel)
        splitter.addWidget(right_panel)
        splitter.setSizes([270, 500, 420])

        brand_header = QWidget()
        brand_header.setObjectName("brandHeader")
        brand_layout = QHBoxLayout(brand_header)
        brand_layout.setContentsMargins(14, 10, 14, 10)
        brand_layout.setSpacing(12)
        icon_label = QLabel()
        icon_path = Path(__file__).resolve().parents[1] / "resources" / "icons" / "app_icon.png"
        if icon_path.exists():
            icon_label.setPixmap(QIcon(str(icon_path)).pixmap(42, 42))
        title_label = QLabel(
            f"<b>{CONVERSATION_APP_NAME}</b><br>"
            "<span>DeepSeek Web 对话提示词发送与可见回答捕获</span>"
        )
        title_label.setObjectName("brandTitle")
        author_label = QLabel(
            '署名 HaoXiang Huang · '
            '<a href="mailto:didadida1688@gmail.com">didadida1688@gmail.com</a> · '
            '<a href="https://nextweb4.github.io/">Nextweb4.github.io</a>'
        )
        author_label.setObjectName("authorLabel")
        author_label.setOpenExternalLinks(True)
        brand_layout.addWidget(icon_label)
        brand_layout.addWidget(title_label, 1)
        brand_layout.addWidget(author_label)

        self.log_panel = LogPanel()
        central = QWidget()
        central_layout = QVBoxLayout(central)
        central_layout.addWidget(brand_header)
        central_layout.addWidget(splitter, 1)
        central_layout.addWidget(self._section_label("日志"))
        central_layout.addWidget(self.log_panel)
        self.setCentralWidget(central)

        self.statusBar().showMessage("就绪")
        apply_dark_mode(self, True)

    @staticmethod
    def _section_label(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("sectionLabel")
        return label

    def _connect_signals(self) -> None:
        self.source_input.textChanged.connect(self.update_prompt_preview)
        self.prefix_input.textChanged.connect(self.update_prompt_preview)
        self.suffix_input.textChanged.connect(self.update_prompt_preview)
        self.template_content_editor.textChanged.connect(self.update_prompt_preview)
        self.template_combo.currentIndexChanged.connect(self.on_template_changed)
        self.save_template_button.clicked.connect(self.save_current_template)
        self.dark_mode_toggle.toggled.connect(lambda checked: apply_dark_mode(self, checked))
        self.start_button.clicked.connect(self.start_capture)
        self.stop_button.clicked.connect(self.stop_capture)
        self.switch_web_account_button.clicked.connect(self.switch_web_account)
        self.clear_button.clicked.connect(self.clear_workspace)
        self.export_txt_button.clicked.connect(lambda: self.export_current("txt"))
        self.export_md_button.clicked.connect(lambda: self.export_current("md"))

    def _load_templates(self) -> None:
        templates = self.prompt_repository.list_all()
        self.templates = {template.id: template for template in templates if template.id is not None}
        self.template_combo.set_templates(templates)
        self._select_general_template()
        self._load_selected_template_content()

    def _select_general_template(self) -> None:
        for index in range(self.template_combo.count()):
            template_id = self.template_combo.itemData(index)
            template = self.templates.get(int(template_id)) if template_id is not None else None
            if template and template.name == GENERAL_CAPTURE_TEMPLATE_NAME:
                self.template_combo.setCurrentIndex(index)
                return

    def _selected_template(self) -> PromptTemplate | None:
        template_id = self.template_combo.currentData()
        if template_id is None:
            return None
        return self.templates.get(int(template_id))

    def _template_for_prompt(self) -> PromptTemplate | None:
        template = self._selected_template()
        if not template:
            return None
        return PromptTemplate(
            id=template.id,
            name=template.name,
            category=template.category,
            content=self.template_content_editor.toPlainText(),
            is_favorite=template.is_favorite,
            is_builtin=template.is_builtin,
            created_at=template.created_at,
            updated_at=template.updated_at,
        )

    def _load_selected_template_content(self) -> None:
        template = self._selected_template()
        self._loading_template = True
        try:
            self.template_content_editor.setPlainText(template.content if template else "")
        finally:
            self._loading_template = False

    @Slot()
    def on_template_changed(self) -> None:
        self._load_selected_template_content()
        self.update_prompt_preview()

    @Slot()
    def save_current_template(self) -> None:
        template = self._selected_template()
        if not template or template.id is None:
            QMessageBox.warning(self, "缺少模板", "请先选择 Prompt 模板。")
            return
        content = self.template_content_editor.toPlainText()
        if "{{TEXT}}" not in content:
            QMessageBox.warning(self, "模板错误", "Prompt 模板必须包含 {{TEXT}} 占位符。")
            return
        updated = self.prompt_repository.update_content(template.id, content)
        self.templates[template.id] = updated
        self.log_panel.append_log(f"已保存模板: {updated.name}")
        self.update_prompt_preview()

    @Slot()
    def update_prompt_preview(self) -> None:
        if self._loading_template:
            return
        template = self._template_for_prompt()
        if not template:
            self.prompt_preview.setPlainText("")
            return
        try:
            prompt = self.prompt_service.build_prompt(
                template=template,
                source_text=self.source_input.toPlainText(),
                prefix=self.prefix_input.toPlainText(),
                suffix=self.suffix_input.toPlainText(),
            )
        except PromptError as exc:
            self.prompt_preview.setPlainText(str(exc))
            return
        self.prompt_preview.setPlainText(prompt)

    @Slot()
    def start_capture(self) -> None:
        template = self._template_for_prompt()
        if not template:
            QMessageBox.warning(self, "缺少模板", "请先选择 Prompt 模板。")
            return
        try:
            prompt = self.prompt_service.build_prompt(
                template=template,
                source_text=self.source_input.toPlainText(),
                prefix=self.prefix_input.toPlainText(),
                suffix=self.suffix_input.toPlainText(),
            )
        except PromptError as exc:
            QMessageBox.warning(self, "Prompt 错误", str(exc))
            return

        request = TranslationRequest(
            source_text=self.source_input.toPlainText(),
            prompt_text=prompt,
            engine=ENGINE_WEB,
            task_mode=TASK_MODE_GENERAL_CAPTURE,
            prefix=self.prefix_input.toPlainText(),
            suffix=self.suffix_input.toPlainText(),
            auto_continue_enabled=self.auto_continue_toggle.isChecked(),
            max_continue_clicks=self.max_continue_input.value(),
            continue_check_interval_ms=self.continue_interval_input.value(),
        )
        self.result_output.clear()
        self.continue_count_label.setText("已自动继续生成 0 次")
        self.capture_status_label.setText("当前捕获状态：任务已创建")
        self.best_length_label.setText("当前有效内容长度：0")
        self.log_panel.append_log("任务已创建。")
        self.statusBar().showMessage("捕获中")
        self.start_button.setEnabled(False)
        self.switch_web_account_button.setEnabled(False)
        self.stop_button.setEnabled(True)

        self.worker_thread = QThread(self)
        self.worker = ConversationWorker(self.translation_service, request)
        self.worker.moveToThread(self.worker_thread)
        self.worker_thread.started.connect(self.worker.run)
        self.worker.text_ready.connect(self.on_text_ready)
        self.worker.log_ready.connect(self.on_log_ready)
        self.worker.status_ready.connect(self.on_status_ready)
        self.worker.finished.connect(self.on_capture_finished)
        self.worker.finished.connect(self.worker_thread.quit)
        self.worker.finished.connect(self.worker.deleteLater)
        self.worker_thread.finished.connect(self.worker_thread.deleteLater)
        self.worker_thread.start()

    @Slot()
    def stop_capture(self) -> None:
        if self.worker_thread is None or not self.worker_thread.isRunning() or self.worker is None:
            return
        self._request_running_task_stop("已请求停止网页输出，等待整理当前捕获结果。")

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.worker_thread is not None and self.worker_thread.isRunning():
            self._request_running_task_stop("窗口关闭前已请求停止当前任务；任务结束后可再次关闭。")
            event.ignore()
            return
        super().closeEvent(event)

    def _request_running_task_stop(self, log_message: str) -> None:
        if self.worker is not None:
            self.worker.request_stop()
        self.stop_button.setEnabled(False)
        self.capture_status_label.setText("当前捕获状态：已请求停止，正在整理捕获内容")
        self.statusBar().showMessage("停止中，正在整理当前结果")
        self.log_panel.append_log(log_message)

    @Slot()
    def switch_web_account(self) -> None:
        if self.worker_thread is not None and self.worker_thread.isRunning():
            QMessageBox.information(self, "正在捕获", "请等待当前任务完成后再切换 Web 账号。")
            return
        reply = QMessageBox.question(
            self,
            "切换 Web 账号",
            "将把当前 Web 登录态移到备份目录，并创建一个新的浏览器配置。"
            "下一次捕获时需要在打开的 DeepSeek 网页里重新登录。是否继续？",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        try:
            result = rotate_browser_profile(self.settings)
        except Exception as exc:
            QMessageBox.warning(self, "切换失败", str(exc))
            self.log_panel.append_log(f"切换 Web 账号失败：{exc}")
            return
        if result.backup_path is None:
            message = "已准备新的 Web 浏览器配置；下一次捕获时请登录目标账号。"
        else:
            message = (
                "已切换 Web 账号配置；旧登录态已备份到 "
                f"{result.backup_path}。下一次捕获时请登录目标账号。"
            )
        self.log_panel.append_log(message)
        self.statusBar().showMessage("Web 账号配置已切换")

    @Slot()
    def clear_workspace(self) -> None:
        if self.worker_thread is not None and self.worker_thread.isRunning():
            QMessageBox.information(self, "正在捕获", "请等待当前任务完成后再清空。")
            return
        self.source_input.clear()
        self.result_output.clear()
        self.prompt_preview.clear()
        self.last_result = None
        self.continue_count_label.setText("已自动继续生成 0 次")
        self.capture_status_label.setText("当前捕获状态：就绪")
        self.best_length_label.setText("当前有效内容长度：0")
        self.statusBar().showMessage("已清空")
        self.log_panel.append_log("已清空当前输入和结果。")

    @Slot(str)
    def on_text_ready(self, text: str) -> None:
        self.result_output.setPlainText(text)
        self.result_output.moveCursor(QTextCursor.MoveOperation.End)

    @Slot(str)
    def on_log_ready(self, message: str) -> None:
        logger.info(message)
        self.log_panel.append_log(message)

    @Slot(object)
    def on_status_ready(self, status: object) -> None:
        if not isinstance(status, dict):
            return
        continue_count = int(status.get("continue_click_count", 0))
        best_length = int(status.get("best_length", 0))
        capture_status = str(status.get("capture_status", ""))
        self.continue_count_label.setText(f"已自动继续生成 {continue_count} 次")
        self.capture_status_label.setText(f"当前捕获状态：{capture_status}")
        self.best_length_label.setText(f"当前有效内容长度：{best_length}")

    @Slot(object)
    def on_capture_finished(self, result: TranslationResult) -> None:
        self.last_result = result
        if result.translated_text:
            self.result_output.setPlainText(result.translated_text)
        if result.note:
            self.log_panel.append_log(result.note)
        self.statusBar().showMessage(f"任务完成：{result.status}")
        self.start_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self.switch_web_account_button.setEnabled(True)
        self.worker_thread = None
        self.worker = None

    @Slot()
    def export_current(self, extension: str) -> None:
        if not self.last_result or self.last_result.history_id is None:
            QMessageBox.information(self, "暂无结果", "请先完成一次捕获。")
            return
        record = self.history_service.get(self.last_result.history_id)
        if not record:
            QMessageBox.warning(self, "历史缺失", "未找到当前捕获历史。")
            return
        if extension == "txt":
            selected, _ = QFileDialog.getSaveFileName(
                self, "导出 TXT", "capture.txt", "Text Files (*.txt)"
            )
            if selected:
                self.export_service.export_txt(record, Path(selected))
        else:
            selected, _ = QFileDialog.getSaveFileName(
                self, "导出 Markdown", "capture.md", "Markdown Files (*.md)"
            )
            if selected:
                self.export_service.export_markdown(record, Path(selected))
        if selected:
            self.log_panel.append_log(f"已导出: {selected}")
