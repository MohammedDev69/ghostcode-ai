"""Optional settings window.  Everything here is also settable from config.json."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from pydantic import ValidationError
from PySide6.QtCore import QEvent, QSignalBlocker, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QFont, QKeySequence
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.controller import ApplicationController
from config.config_manager import (
    AppConfig,
    ConfigError,
    GenerationSettings,
    ProviderSettings,
    default_config,
)
from config.defaults import (
    APP_VERSION,
    DEFAULT_CANCEL_HOTKEY,
    DEFAULT_HOTKEY,
    DEFAULT_SYSTEM_PROMPT,
    EXTRACTION_STRATEGIES,
    LOG_LEVELS,
    TOKEN_HARBOR_HOST,
    TOKEN_HARBOR_MODEL,
)
from core.code_extractor import extract_code
from core.hotkey_manager import HotkeyRegisterError
from core.hotkey_spec import HotkeyFormatError, normalize_hotkey, parse_hotkey
from core.secrets import resolve_tokenharbor_key
from core.worker import AIRequest, AIRequestWorker, ModelListWorker
from ui.styles import (
    MUTED,
    STATE_CHIP_COLORS,
    APP_STYLESHEET,
)
from windows import startup

log = logging.getLogger(__name__)

_INPUT_MODES = (
    ("keyboard", "Keyboard capture (recommended)"),
    ("clipboard", "Clipboard input"),
    ("selection", "Selected text (auto-copy selection)"),
)

_STRATEGY_LABELS = {
    "auto": "Auto — best single result (recommended)",
    "single": "Largest code block",
    "multi": "All blocks with file markers",
    "raw": "Raw response text",
}

_MODE_HINTS = {
    "keyboard": (
        "Keys reach the foreground app normally; GhostCode keeps a private in-memory buffer only "
        "while the tray is yellow."
    ),
    "clipboard": "Pressing the hotkey reads the current clipboard text and sends it immediately.",
    "selection": (
        "Select text in another app, then press the hotkey. GhostCode sends Ctrl+C to copy the "
        "selection and sends it immediately."
    ),
}


def _field_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("Muted")
    return label


def _hint(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("FieldHint")
    label.setWordWrap(True)
    return label


def _divider() -> QFrame:
    line = QFrame()
    line.setObjectName("Divider")
    line.setFrameShape(QFrame.Shape.HLine)
    return line


class SettingsWindow(QDialog):
    def __init__(self, controller: ApplicationController, data_dir: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._data_dir = Path(data_dir)
        self._test_worker: AIRequestWorker | None = None
        self._model_worker: ModelListWorker | None = None
        self._populating = False
        self._form_error = ""

        self.setWindowTitle("GhostCode AI — Settings")
        self.setMinimumSize(880, 660)
        self.resize(960, 780)
        self.setStyleSheet(APP_STYLESHEET)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 16)
        root.setSpacing(12)
        root.addWidget(self._build_header())

        middle = QHBoxLayout()
        middle.setSpacing(14)

        sidebar = QVBoxLayout()
        sidebar.setSpacing(8)
        self.nav = QListWidget()
        self.nav.setObjectName("Nav")
        self.nav.setFixedWidth(188)
        for title in ("General", "AI Provider", "Generation", "Keyboard", "Privacy", "Advanced"):
            self.nav.addItem(title)
        sidebar.addWidget(self.nav, 1)
        version = QLabel(f"v{APP_VERSION}\nStandard user (asInvoker)")
        version.setObjectName("Muted")
        version.setStyleSheet("font-size: 8.5pt;")
        sidebar.addWidget(version)
        middle.addLayout(sidebar)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._scroll(self._build_general_page()))
        self.stack.addWidget(self._scroll(self._build_provider_page()))
        self.stack.addWidget(self._scroll(self._build_generation_page()))
        self.stack.addWidget(self._scroll(self._build_keyboard_page()))
        self.stack.addWidget(self._scroll(self._build_privacy_page()))
        self.stack.addWidget(self._scroll(self._build_advanced_page()))
        middle.addWidget(self.stack, 1)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)
        root.addLayout(middle, 1)

        result_row = QHBoxLayout()
        result_row.addWidget(_field_label("Last generated code"))
        result_row.addStretch(1)
        self.copy_result_button = QPushButton("Copy again")
        self.copy_result_button.clicked.connect(self._controller.copy_last_result)
        result_row.addWidget(self.copy_result_button)
        root.addLayout(result_row)
        self.result_edit = QPlainTextEdit()
        self.result_edit.setReadOnly(True)
        self.result_edit.setFont(QFont("Cascadia Mono", 9))
        self.result_edit.setMaximumHeight(108)
        self.result_edit.setPlaceholderText("No result yet. Generated code appears here and on the clipboard.")
        root.addWidget(self.result_edit)

        footer = QHBoxLayout()
        self.footer_status = QLabel(f"Config: {self._data_dir / 'config.json'}")
        self.footer_status.setObjectName("Muted")
        self.footer_status.setWordWrap(True)
        footer.addWidget(self.footer_status, 1)
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.hide)
        footer.addWidget(self.close_button)
        self.save_button = QPushButton("Save changes")
        self.save_button.setObjectName("Primary")
        self.save_button.clicked.connect(self._save)
        footer.addWidget(self.save_button)
        root.addLayout(footer)

        self._controller.state_changed.connect(self._refresh_status)
        self._controller.status_changed.connect(self._refresh_status)
        self._controller.result_ready.connect(lambda _code: self._refresh_status())
        self._controller.result_cleared.connect(self._refresh_status)
        self._controller.config_changed.connect(self._on_config_changed)

        self._wire_form_signals()
        self._populate()
        self._refresh_status()

    # ------------------------------------------------------------------ build
    def _scroll(self, content: QWidget) -> QScrollArea:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setWidget(content)
        return area

    def _page(self) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        page.setObjectName("Root")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 2, 12, 4)
        layout.setSpacing(12)
        return page, layout

    def _card(self) -> tuple[QWidget, QVBoxLayout]:
        card = QWidget()
        card.setObjectName("Card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        return card, layout

    def _form(self) -> QFormLayout:
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(10)
        return form

    def _section(self, title: str) -> QLabel:
        label = QLabel(title)
        label.setObjectName("SectionTitle")
        return label

    def _build_header(self) -> QWidget:
        card, layout = self._card()
        top = QHBoxLayout()
        self.state_chip = QLabel("IDLE")
        self.state_chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.state_chip.setFixedHeight(26)
        self.state_chip.setMinimumWidth(92)
        top.addWidget(self.state_chip)
        title = QLabel("GhostCode AI")
        title.setObjectName("Title")
        top.addWidget(title)
        top.addStretch(1)
        self.retry_button = QPushButton("Retry")
        self.retry_button.clicked.connect(self._controller.retry)
        top.addWidget(self.retry_button)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setObjectName("Danger")
        self.cancel_button.clicked.connect(self._controller.cancel)
        top.addWidget(self.cancel_button)
        layout.addLayout(top)

        self.status_details = QLabel("")
        self.status_details.setObjectName("Muted")
        self.status_details.setWordWrap(True)
        layout.addWidget(self.status_details)

        self.error_label = QLabel("")
        self.error_label.setObjectName("Error")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        layout.addWidget(self.error_label)

        self.hotkey_warning = QLabel("")
        self.hotkey_warning.setObjectName("Error")
        self.hotkey_warning.setWordWrap(True)
        self.hotkey_warning.hide()
        layout.addWidget(self.hotkey_warning)
        return card

    # ---------------------------------------------------------------- general
    def _build_general_page(self) -> QWidget:
        page, layout = self._page()
        layout.addWidget(self._section("General"))
        card, card_layout = self._card()
        self.start_windows = QCheckBox("Start GhostCode AI when I sign in (current user only)")
        self.launch_minimized = QCheckBox("Launch minimized to the system tray")
        self.show_during = QCheckBox("Show the compact status window while processing")
        self.notifications = QCheckBox("Enable notifications")
        self.notification_style = QCheckBox("Use Windows system notifications instead of GhostCode cards")
        self.minimize_tray = QCheckBox("Minimize the settings window to the tray")
        self.close_tray = QCheckBox("Close the settings window to the tray")
        for widget in (
            self.start_windows,
            self.launch_minimized,
            self.show_during,
            self.notifications,
            self.notification_style,
            self.minimize_tray,
            self.close_tray,
        ):
            card_layout.addWidget(widget)

        duration_row = QHBoxLayout()
        duration_row.addWidget(QLabel("Notification duration"))
        self.notification_duration = QSpinBox()
        self.notification_duration.setRange(2, 20)
        self.notification_duration.setSuffix(" s")
        duration_row.addWidget(self.notification_duration)
        self.notification_sound = QCheckBox("Play a sound")
        duration_row.addWidget(self.notification_sound)
        duration_row.addStretch(1)
        card_layout.addLayout(duration_row)
        self.confirm_clipboard = QCheckBox("Ask before sending clipboard or selected text")
        card_layout.addWidget(self.confirm_clipboard)
        card_layout.addWidget(_divider())
        test_row = QHBoxLayout()
        test_notification = QPushButton("Show test notification")
        test_notification.clicked.connect(self._test_notification)
        test_row.addWidget(test_notification)
        test_row.addStretch(1)
        card_layout.addLayout(test_row)
        card_layout.addWidget(
            _hint(
                "GhostCode cards appear above the taskbar and work even when Windows notifications "
                "are disabled or Focus Assist is on. System notifications depend on Windows "
                "per-app notification settings and app registration."
            )
        )
        card_layout.addWidget(
            _hint(
                "GhostCode AI is tray-first: closing this window or the status window never stops the agent. "
                "Use Exit in the tray menu to quit. No setting requires administrator rights."
            )
        )
        layout.addWidget(card)
        layout.addStretch(1)
        return page

    # --------------------------------------------------------------- provider
    def _build_provider_page(self) -> QWidget:
        page, layout = self._page()
        layout.addWidget(self._section("AI provider"))
        card, card_layout = self._card()
        form = self._form()

        self.provider_name = QLineEdit()
        self.provider_name.setPlaceholderText("OpenAI-compatible")
        form.addRow(_field_label("Provider label"), self.provider_name)

        self.base_url = QLineEdit()
        self.base_url.setPlaceholderText("https://api.example.com/v1")
        form.addRow(_field_label("Base URL"), self.base_url)

        key_row = QWidget()
        key_layout = QHBoxLayout(key_row)
        key_layout.setContentsMargins(0, 0, 0, 0)
        key_layout.setSpacing(6)
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key.setPlaceholderText("DPAPI fallback for custom providers")
        key_layout.addWidget(self.api_key, 1)
        self.show_key_button = QToolButton()
        self.show_key_button.setText("Show")
        self.show_key_button.setCheckable(True)
        self.show_key_button.toggled.connect(self._toggle_key_visibility)
        key_layout.addWidget(self.show_key_button)
        form.addRow(_field_label("API key"), key_row)

        self.model = QLineEdit()
        self.model.setPlaceholderText("Model name as required by your provider")
        form.addRow(_field_label("Model"), self.model)

        self.headers_edit = QPlainTextEdit()
        self.headers_edit.setPlaceholderText("Optional headers, one per line:\nHTTP-Referer: https://example.com")
        self.headers_edit.setFixedHeight(74)
        self.headers_edit.setTabChangesFocus(True)
        form.addRow(_field_label("Custom headers"), self.headers_edit)
        card_layout.addLayout(form)

        self.key_source = _hint("")
        self.key_source.setWordWrap(True)
        card_layout.addWidget(self.key_source)

        test_row = QHBoxLayout()
        self.test_button = QPushButton("Test API connection")
        self.test_button.clicked.connect(self.run_connection_test)
        test_row.addWidget(self.test_button)
        self.model_button = QPushButton("Check models")
        self.model_button.clicked.connect(self.check_models)
        test_row.addWidget(self.model_button)
        self.test_status = QLabel("")
        self.test_status.setWordWrap(True)
        test_row.addWidget(self.test_status, 1)
        card_layout.addLayout(test_row)
        card_layout.addWidget(
            _hint(
                "Any OpenAI-compatible endpoint works: OpenAI, OpenRouter, Groq, DeepSeek, LM Studio, "
                "Ollama's /v1 endpoint, or your own gateway. The key is encrypted for your Windows user "
                "and is never sent anywhere except this base URL. A connection test sends one tiny request."
            )
        )
        layout.addWidget(card)
        layout.addStretch(1)
        return page

    # ------------------------------------------------------------- generation
    def _build_generation_page(self) -> QWidget:
        page, layout = self._page()
        layout.addWidget(self._section("Generation"))
        card, card_layout = self._card()
        card_layout.addWidget(_field_label("System prompt (code-only enforcement)"))
        self.prompt_edit = QPlainTextEdit()
        self.prompt_edit.setMinimumHeight(180)
        self.prompt_edit.setFont(QFont("Segoe UI", 9.5))
        self.prompt_edit.setTabChangesFocus(True)
        card_layout.addWidget(self.prompt_edit)

        form = self._form()
        self.temperature = QDoubleSpinBox()
        self.temperature.setRange(0.0, 2.0)
        self.temperature.setSingleStep(0.1)
        self.temperature.setDecimals(2)
        form.addRow(_field_label("Temperature"), self.temperature)

        self.max_tokens = QSpinBox()
        self.max_tokens.setRange(1, 200_000)
        self.max_tokens.setSingleStep(256)
        form.addRow(_field_label("Maximum output tokens"), self.max_tokens)

        self.timeout = QDoubleSpinBox()
        self.timeout.setRange(1.0, 600.0)
        self.timeout.setDecimals(0)
        self.timeout.setSuffix(" s")
        form.addRow(_field_label("Request timeout"), self.timeout)

        self.strategy = QComboBox()
        for key, label in _STRATEGY_LABELS.items():
            self.strategy.addItem(label, key)
        form.addRow(_field_label("Response extraction"), self.strategy)
        card_layout.addLayout(form)
        card_layout.addWidget(
            _hint(
                "The default prompt asks for code only. If a response contains fences anyway, Auto returns "
                "one clean result, or keeps every block with file markers when the model names multiple files."
            )
        )
        layout.addWidget(card)
        layout.addStretch(1)
        return page

    # --------------------------------------------------------------- keyboard
    def _build_keyboard_page(self) -> QWidget:
        page, layout = self._page()
        layout.addWidget(self._section("Keyboard and input"))
        card, card_layout = self._card()
        form = self._form()
        self.global_hotkey = QKeySequenceEdit()
        if hasattr(self.global_hotkey, "setMaximumSequenceLength"):
            self.global_hotkey.setMaximumSequenceLength(1)
        form.addRow(_field_label("Global hotkey"), self.global_hotkey)
        self.cancel_hotkey = QKeySequenceEdit()
        if hasattr(self.cancel_hotkey, "setMaximumSequenceLength"):
            self.cancel_hotkey.setMaximumSequenceLength(1)
        form.addRow(_field_label("Cancel hotkey"), self.cancel_hotkey)

        self.input_mode = QComboBox()
        for key, label in _INPUT_MODES:
            self.input_mode.addItem(label, key)
        form.addRow(_field_label("Input mode"), self.input_mode)

        self.max_chars = QSpinBox()
        self.max_chars.setRange(100, 1_000_000)
        self.max_chars.setSingleStep(1000)
        self.max_chars.setSuffix(" chars")
        form.addRow(_field_label("Capture buffer limit"), self.max_chars)
        card_layout.addLayout(form)

        self.mode_hint = _hint("")
        card_layout.addWidget(self.mode_hint)
        card_layout.addWidget(_divider())
        card_layout.addWidget(
            _hint(
                "Keyboard capture uses a Windows low-level hook only after you activate a session, and the "
                "hook is removed the moment you send or cancel. Hotkeys are registered with RegisterHotKey "
                "as a normal user; if another app owns the combination you will get a clear error when saving."
            )
        )
        layout.addWidget(card)
        layout.addStretch(1)
        return page

    # ---------------------------------------------------------------- privacy
    def _build_privacy_page(self) -> QWidget:
        page, layout = self._page()
        layout.addWidget(self._section("Privacy"))
        card, card_layout = self._card()
        self.capture_indicator = QCheckBox("Show a notification when capture starts (the tray always turns yellow)")
        self.password_detection = QCheckBox("Stop and discard the session when a password field is detected (UI Automation)")
        self.disable_capture = QCheckBox("Disable keyboard capture entirely and force clipboard input")
        self.privacy_notifications = QCheckBox("Show notifications")
        for widget in (
            self.capture_indicator,
            self.password_detection,
            self.disable_capture,
            self.privacy_notifications,
        ):
            card_layout.addWidget(widget)

        actions = QHBoxLayout()
        clear_session = QPushButton("Clear current session")
        clear_session.clicked.connect(self._clear_session)
        actions.addWidget(clear_session)
        clear_result = QPushButton("Clear last result")
        clear_result.setObjectName("Danger")
        clear_result.clicked.connect(self._clear_result)
        actions.addWidget(clear_result)
        clear_history = QPushButton("Clear result history")
        clear_history.setObjectName("Danger")
        clear_history.clicked.connect(self._clear_history)
        actions.addWidget(clear_history)
        actions.addStretch(1)
        card_layout.addLayout(actions)
        card_layout.addWidget(_divider())
        card_layout.addWidget(
            _hint(
                "Captured text exists only in memory while the tray is yellow. It is never logged, written to "
                "disk, or sent anywhere except the configured provider. Generated code is copied to the "
                "clipboard and never executed. GhostCode AI does not capture the Windows secure desktop; "
                "password detection is best-effort and can be bypassed by custom controls, in which case "
                "clipboard input mode is the safer choice."
            )
        )
        layout.addWidget(card)
        layout.addStretch(1)
        return page

    # --------------------------------------------------------------- advanced
    def _build_advanced_page(self) -> QWidget:
        page, layout = self._page()
        layout.addWidget(self._section("Advanced"))
        card, card_layout = self._card()
        form = self._form()
        self.log_level = QComboBox()
        for level in LOG_LEVELS:
            self.log_level.addItem(level, level)
        form.addRow(_field_label("Log level"), self.log_level)

        self.retry_count = QSpinBox()
        self.retry_count.setRange(0, 5)
        form.addRow(_field_label("Retry attempts"), self.retry_count)

        self.advanced_timeout = QDoubleSpinBox()
        self.advanced_timeout.setRange(1.0, 600.0)
        self.advanced_timeout.setDecimals(0)
        self.advanced_timeout.setSuffix(" s")
        form.addRow(_field_label("Network timeout"), self.advanced_timeout)

        self.debug_mode = QCheckBox("Debug mode (verbose logs, captured input is still never logged)")
        card_layout.addLayout(form)
        card_layout.addWidget(self.debug_mode)
        card_layout.addWidget(_divider())

        paths = QHBoxLayout()
        open_data = QPushButton("Open data folder")
        open_data.clicked.connect(self._open_data_folder)
        paths.addWidget(open_data)
        open_log = QPushButton("Open log file")
        open_log.clicked.connect(self._open_log)
        paths.addWidget(open_log)
        restore = QPushButton("Restore defaults")
        restore.setObjectName("Danger")
        restore.clicked.connect(self._restore_defaults)
        paths.addWidget(restore)
        paths.addStretch(1)
        card_layout.addLayout(paths)
        self.data_path_label = QLabel(str(self._data_dir))
        self.data_path_label.setObjectName("Muted")
        self.data_path_label.setWordWrap(True)
        card_layout.addWidget(self.data_path_label)
        layout.addWidget(card)
        layout.addStretch(1)
        return page

    # ----------------------------------------------------------------- wiring
    def _wire_form_signals(self) -> None:
        self.input_mode.currentIndexChanged.connect(self._update_mode_hint)
        self.notifications.toggled.connect(self._sync_notifications_from_general)
        self.privacy_notifications.toggled.connect(self._sync_notifications_from_privacy)
        self.timeout.valueChanged.connect(self.advanced_timeout.setValue)
        self.advanced_timeout.valueChanged.connect(self.timeout.setValue)
        self.show_key_button.toggled.connect(self._toggle_key_visibility)
        self.base_url.textChanged.connect(self._update_key_source)

    def _update_key_source(self) -> None:
        from urllib.parse import urlsplit

        host = (urlsplit(self.base_url.text().strip()).hostname or "").lower()
        is_th = host == TOKEN_HARBOR_HOST
        self.api_key.setEnabled(not is_th)
        self.show_key_button.setEnabled(not is_th)
        if is_th:
            resolved = resolve_tokenharbor_key()
            if resolved.available:
                self.key_source.setText(
                    f"Token Harbor key loaded from {resolved.source}. The API key field is "
                    "ignored for Token Harbor and the key is never stored in config.json."
                )
                self.key_source.setStyleSheet("color: #34d399;")
            else:
                self.key_source.setText(
                    "Token Harbor key not found. Set TOKEN_HARBOR_API_KEY or create "
                    "%LOCALAPPDATA%\\GhostCodeAI\\tokenharbor.key."
                )
                self.key_source.setStyleSheet("color: #f87171;")
        else:
            self.key_source.setText(
                "Custom provider: the API key is encrypted with Windows DPAPI for this user."
            )
            self.key_source.setStyleSheet(f"color: {MUTED};")

    def _sync_notifications_from_general(self, checked: bool) -> None:
        blocker = QSignalBlocker(self.privacy_notifications)
        self.privacy_notifications.setChecked(checked)
        del blocker

    def _sync_notifications_from_privacy(self, checked: bool) -> None:
        blocker = QSignalBlocker(self.notifications)
        self.notifications.setChecked(checked)
        del blocker

    def _update_mode_hint(self) -> None:
        mode = self.input_mode.currentData() or "keyboard"
        self.mode_hint.setText(_MODE_HINTS.get(mode, ""))

    def _toggle_key_visibility(self, visible: bool) -> None:
        self.api_key.setEchoMode(
            QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password
        )
        self.show_key_button.setText("Hide" if visible else "Show")

    # ---------------------------------------------------------------- populate
    def _populate(self) -> None:
        config = self._controller.config
        self._populating = True
        try:
            self.start_windows.setChecked(
                startup.is_enabled() if sys.platform == "win32" else config.general.start_with_windows
            )
            self.launch_minimized.setChecked(config.general.launch_minimized)
            self.show_during.setChecked(config.general.show_window_during_processing)
            blocker_a = QSignalBlocker(self.privacy_notifications)
            blocker_b = QSignalBlocker(self.notifications)
            self.privacy_notifications.setChecked(config.general.enable_notifications)
            self.notifications.setChecked(config.general.enable_notifications)
            del blocker_a, blocker_b
            self.notification_style.setChecked(config.general.use_system_notifications)
            self.notification_duration.setValue(config.general.notification_duration_seconds)
            self.notification_sound.setChecked(config.general.notification_sound)
            self.confirm_clipboard.setChecked(config.general.confirm_clipboard_input)
            self.minimize_tray.setChecked(config.general.minimize_to_tray)
            self.close_tray.setChecked(config.general.close_to_tray)

            self.provider_name.setText(config.provider.provider_name)
            self.base_url.setText(config.provider.base_url)
            self.api_key.setText(config.provider.api_key)
            self.model.setText(config.provider.model)
            self.headers_edit.setPlainText(
                "\n".join(f"{key}: {value}" for key, value in config.provider.headers.items())
            )

            self.prompt_edit.setPlainText(config.generation.system_prompt)
            self.temperature.setValue(config.generation.temperature)
            self.max_tokens.setValue(config.generation.max_tokens)
            self.timeout.setValue(config.generation.timeout_seconds)
            index = self.strategy.findData(config.generation.extraction_strategy)
            self.strategy.setCurrentIndex(max(0, index))

            self.global_hotkey.setKeySequence(self._spec_to_sequence(config.keyboard.global_hotkey))
            self.cancel_hotkey.setKeySequence(self._spec_to_sequence(config.keyboard.cancel_hotkey))
            index = self.input_mode.findData(config.keyboard.input_mode)
            self.input_mode.setCurrentIndex(max(0, index))
            self.max_chars.setValue(config.keyboard.max_capture_chars)
            self._update_mode_hint()

            self.capture_indicator.setChecked(config.privacy.show_capture_indicator)
            self.password_detection.setChecked(config.privacy.detect_password_fields)
            self.disable_capture.setChecked(config.privacy.disable_input_capture)

            index = self.log_level.findData(config.advanced.log_level)
            self.log_level.setCurrentIndex(max(0, index))
            self.retry_count.setValue(config.advanced.retry_count)
            self.advanced_timeout.setValue(config.generation.timeout_seconds)
            self.debug_mode.setChecked(config.advanced.debug_mode)
            self._update_key_source()
        finally:
            self._populating = False

    @staticmethod
    def _spec_to_sequence(spec: str) -> QKeySequence:
        sequence = QKeySequence.fromString(spec, QKeySequence.SequenceFormat.PortableText)
        if sequence.isEmpty():
            sequence = QKeySequence(spec)
        return sequence

    @staticmethod
    def _sequence_to_spec(sequence: QKeySequence) -> str:
        return sequence.toString(QKeySequence.SequenceFormat.PortableText).strip()

    # ------------------------------------------------------------------- save
    def _parse_headers(self) -> dict[str, str]:
        headers: dict[str, str] = {}
        for number, line in enumerate(self.headers_edit.toPlainText().splitlines(), start=1):
            if not line.strip():
                continue
            if ":" not in line:
                raise ValueError(f"Header line {number} must look like 'Name: value'")
            name, value = line.split(":", 1)
            name = name.strip()
            value = value.strip()
            if not name:
                raise ValueError(f"Header line {number} has no name")
            headers[name] = value
        return headers

    def _collect(self) -> AppConfig:
        global_text = self._sequence_to_spec(self.global_hotkey.keySequence())
        cancel_text = self._sequence_to_spec(self.cancel_hotkey.keySequence())
        if not global_text:
            raise ValueError("Set a global hotkey, for example CTRL+SHIFT+G")
        if not cancel_text:
            raise ValueError("Set a cancel hotkey, for example CTRL+SHIFT+X")
        try:
            global_spec = normalize_hotkey(global_text)
            cancel_spec = normalize_hotkey(cancel_text)
        except HotkeyFormatError as exc:
            raise ValueError(str(exc)) from exc
        if parse_hotkey(global_spec) == parse_hotkey(cancel_spec):
            raise ValueError("The global and cancel hotkeys must be different")

        headers = self._parse_headers()
        data = {
            "general": {
                "start_with_windows": self.start_windows.isChecked(),
                "launch_minimized": self.launch_minimized.isChecked(),
                "show_window_during_processing": self.show_during.isChecked(),
                "enable_notifications": self.notifications.isChecked(),
                "use_system_notifications": self.notification_style.isChecked(),
                "notification_duration_seconds": self.notification_duration.value(),
                "notification_sound": self.notification_sound.isChecked(),
                "confirm_clipboard_input": self.confirm_clipboard.isChecked(),
                "minimize_to_tray": self.minimize_tray.isChecked(),
                "close_to_tray": self.close_tray.isChecked(),
            },
            "provider": {
                "provider_name": self.provider_name.text().strip() or "OpenAI-compatible",
                "base_url": self.base_url.text().strip(),
                "api_key": self.api_key.text().strip(),
                "model": self.model.text().strip(),
                "headers": headers,
            },
            "generation": {
                "system_prompt": self.prompt_edit.toPlainText(),
                "temperature": self.temperature.value(),
                "max_tokens": self.max_tokens.value(),
                "timeout_seconds": self.timeout.value(),
                "extraction_strategy": self.strategy.currentData() or "auto",
            },
            "keyboard": {
                "global_hotkey": global_spec,
                "cancel_hotkey": cancel_spec,
                "input_mode": self.input_mode.currentData() or "keyboard",
                "max_capture_chars": self.max_chars.value(),
            },
            "privacy": {
                "show_capture_indicator": self.capture_indicator.isChecked(),
                "detect_password_fields": self.password_detection.isChecked(),
                "disable_input_capture": self.disable_capture.isChecked(),
            },
            "advanced": {
                "log_level": self.log_level.currentData() or "INFO",
                "retry_count": self.retry_count.value(),
                "debug_mode": self.debug_mode.isChecked(),
            },
        }
        return AppConfig.model_validate(data)

    def _save(self) -> None:
        try:
            new_config = self._collect()
        except (ValidationError, ValueError) as exc:
            self._show_error(self._format_error(exc))
            return
        try:
            self._controller.update_config(new_config)
        except HotkeyRegisterError as exc:
            self._show_error(str(exc))
            return
        except ConfigError as exc:
            self._show_error(str(exc))
            return
        except Exception:
            log.exception("Unexpected failure while saving settings")
            self._show_error("Unexpected error while saving settings. See the log file.")
            return
        self._form_error = ""
        self.error_label.hide()
        self._populate()
        self.footer_status.setStyleSheet("color: #34d399;")
        self.footer_status.setText("Settings saved.")
        self._refresh_status()
        QTimer.singleShot(
            0, lambda: self.footer_status.setText(f"Config: {self._data_dir / 'config.json'}")
        )

    def _format_error(self, exc: Exception) -> str:
        if isinstance(exc, ValidationError):
            parts = []
            for error in exc.errors()[:4]:
                field = ".".join(str(part) for part in error.get("loc", ()))
                parts.append(f"{field}: {error.get('msg', 'invalid')}")
            return "Check these settings: " + "; ".join(parts)
        return str(exc)

    def _show_error(self, text: str) -> None:
        self._form_error = text
        self.footer_status.setStyleSheet("color: #f87171;")
        self.footer_status.setText(text)
        self.error_label.setText(text)
        self.error_label.show()

    # ----------------------------------------------------------------- status
    def _refresh_status(self) -> None:
        if not hasattr(self, "state_chip"):
            return
        snapshot = self._controller.status_snapshot()
        state = snapshot.get("state", "idle")
        background, foreground = STATE_CHIP_COLORS.get(state, STATE_CHIP_COLORS["idle"])
        self.state_chip.setText(snapshot.get("state_label", state).upper())
        self.state_chip.setStyleSheet(
            f"background: {background}; color: {foreground}; border-radius: 6px;"
            "font-weight: 600; font-size: 9pt; padding: 2px 10px;"
        )
        self.status_details.setText(
            f"Model: {snapshot.get('model', 'not configured')}   •   "
            f"Input: {snapshot.get('input_mode', 'keyboard')}   •   "
            f"Hotkey: {snapshot.get('hotkey', '')}"
            + (
                f"   •   Last usage: {snapshot['last_usage']} tokens"
                if snapshot.get("last_usage") is not None
                else ""
            )
        )
        hotkey_error = snapshot.get("hotkey_error", "")
        self.hotkey_warning.setText(hotkey_error)
        self.hotkey_warning.setVisible(bool(hotkey_error))
        error = snapshot.get("last_error", "")
        if error:
            self.error_label.setText(error)
            self.error_label.show()
        elif self._form_error:
            self.error_label.setText(self._form_error)
            self.error_label.show()
        else:
            self.error_label.hide()

        self.cancel_button.setEnabled(state in ("listening", "processing"))
        self.cancel_button.setText("Cancel request" if state == "processing" else "Cancel session")
        self.retry_button.setEnabled(
            state in ("error", "completed")
            and (
                snapshot.get("has_input")
                or snapshot.get("input_mode") in ("clipboard", "selection")
            )
        )
        self.copy_result_button.setEnabled(bool(snapshot.get("has_result")))
        preview = snapshot.get("result_preview", "")
        if self.result_edit.toPlainText() != preview:
            self.result_edit.setPlainText(preview)

    def _on_config_changed(self, _config) -> None:
        if not self.isVisible():
            self._populate()
        self._refresh_status()

    # --------------------------------------------------------------- actions
    def _clear_session(self) -> None:
        self._controller.clear_session()
        self.footer_status.setText("Current session cleared.")

    def _test_notification(self) -> None:
        self._controller.notifications.notify(
            "GhostCode AI — Test notification",
            "If you can see this card, desktop notifications are working.",
            "success",
            force=True,
        )

    def _clear_result(self) -> None:
        self._controller.clear_last_result()
        self.footer_status.setText("Last result cleared.")

    def _clear_history(self) -> None:
        self._controller.clear_result_history()
        self.footer_status.setText("Session result history cleared.")

    def _open_data_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._data_dir)))

    def _open_log(self) -> None:
        log_file = self._data_dir / "logs" / "ghostcode.log"
        if log_file.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(log_file)))
        else:
            self._show_error("No log file has been written yet.")

    def _restore_defaults(self) -> None:
        answer = QMessageBox.question(
            self,
            "Restore defaults",
            "Reset all settings except the API key to their defaults? Nothing is applied until you save.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        defaults = default_config()
        defaults.provider.api_key = self.api_key.text().strip()
        self._apply_config_to_fields(defaults)
        self.footer_status.setText("Defaults loaded. Review them, then save.")

    def _apply_config_to_fields(self, config: AppConfig) -> None:
        self._populating = True
        try:
            self.provider_name.setText(config.provider.provider_name)
            self.base_url.setText(config.provider.base_url)
            self.model.setText(config.provider.model)
            self.headers_edit.setPlainText(
                "\n".join(f"{key}: {value}" for key, value in config.provider.headers.items())
            )
            self.prompt_edit.setPlainText(config.generation.system_prompt)
            self.temperature.setValue(config.generation.temperature)
            self.max_tokens.setValue(config.generation.max_tokens)
            self.timeout.setValue(config.generation.timeout_seconds)
            self.advanced_timeout.setValue(config.generation.timeout_seconds)
            self.strategy.setCurrentIndex(max(0, self.strategy.findData(config.generation.extraction_strategy)))
            self.global_hotkey.setKeySequence(self._spec_to_sequence(DEFAULT_HOTKEY))
            self.cancel_hotkey.setKeySequence(self._spec_to_sequence(DEFAULT_CANCEL_HOTKEY))
            self.input_mode.setCurrentIndex(max(0, self.input_mode.findData(config.keyboard.input_mode)))
            self.max_chars.setValue(config.keyboard.max_capture_chars)
            self.capture_indicator.setChecked(config.privacy.show_capture_indicator)
            self.password_detection.setChecked(config.privacy.detect_password_fields)
            self.disable_capture.setChecked(config.privacy.disable_input_capture)
            blocker_a = QSignalBlocker(self.notifications)
            blocker_b = QSignalBlocker(self.privacy_notifications)
            self.notifications.setChecked(config.general.enable_notifications)
            self.privacy_notifications.setChecked(config.general.enable_notifications)
            del blocker_a, blocker_b
            self.start_windows.setChecked(config.general.start_with_windows)
            self.launch_minimized.setChecked(config.general.launch_minimized)
            self.show_during.setChecked(config.general.show_window_during_processing)
            self.notification_style.setChecked(config.general.use_system_notifications)
            self.notification_duration.setValue(config.general.notification_duration_seconds)
            self.notification_sound.setChecked(config.general.notification_sound)
            self.confirm_clipboard.setChecked(config.general.confirm_clipboard_input)
            self.minimize_tray.setChecked(config.general.minimize_to_tray)
            self.close_tray.setChecked(config.general.close_to_tray)
            index = self.log_level.findData(config.advanced.log_level)
            self.log_level.setCurrentIndex(max(0, index))
            self.retry_count.setValue(config.advanced.retry_count)
            self.debug_mode.setChecked(config.advanced.debug_mode)
            self._update_mode_hint()
            self._update_key_source()
        finally:
            self._populating = False

    # ---------------------------------------------------------- connection test
    def _collect_provider(self) -> ProviderSettings:
        return ProviderSettings.model_validate(
            {
                "provider_name": self.provider_name.text().strip() or "OpenAI-compatible",
                "base_url": self.base_url.text().strip(),
                "api_key": self.api_key.text().strip(),
                "model": self.model.text().strip(),
                "headers": self._parse_headers(),
            }
        )

    def run_connection_test(self) -> None:
        if self._test_worker is not None:
            return
        self.test_status.setStyleSheet(f"color: {MUTED};")
        self.test_status.setText("Testing…")
        self.test_button.setEnabled(False)
        try:
            provider = self._collect_provider()
        except (ValidationError, ValueError) as exc:
            self.test_status.setStyleSheet("color: #f87171;")
            self.test_status.setText(self._format_error(exc))
            self.test_button.setEnabled(True)
            return
        generation = GenerationSettings(
            system_prompt="You are a connectivity check. Reply with exactly OK.",
            temperature=0.0,
            max_tokens=min(32, max(1, self.max_tokens.value())),
            timeout_seconds=min(30.0, max(1.0, self.timeout.value())),
            extraction_strategy="auto",
        )
        request = AIRequest(
            provider=provider,
            generation=generation,
            retry_count=0,
            user_text="Reply with the single word OK.",
        )
        worker = AIRequestWorker(request)
        worker.succeeded.connect(self._on_test_success)
        worker.failed.connect(self._on_test_failure)
        worker.finished.connect(self._on_test_finished)
        self._test_worker = worker
        worker.start()

    def _on_test_success(self, text: str, usage: object = None) -> None:
        self.test_status.setStyleSheet("color: #34d399;")
        preview = extract_code(text, "auto")
        detail = "model replied" if preview.strip() else "connected"
        usage_text = f" ({usage} tokens)" if isinstance(usage, int) else ""
        self.test_status.setText(f"Connection OK — {detail}{usage_text}.")

    def _on_test_failure(self, kind: str, message: str, retryable: bool) -> None:
        self.test_status.setStyleSheet("color: #f87171;")
        self.test_status.setText(message)

    def _on_test_finished(self) -> None:
        worker = self._test_worker
        self._test_worker = None
        self.test_button.setEnabled(True)
        if worker is not None:
            worker.deleteLater()

    def check_models(self) -> None:
        if self._model_worker is not None:
            return
        try:
            provider = self._collect_provider()
        except (ValidationError, ValueError) as exc:
            self.test_status.setStyleSheet("color: #f87171;")
            self.test_status.setText(self._format_error(exc))
            return
        self.test_status.setStyleSheet(f"color: {MUTED};")
        self.test_status.setText("Checking model list…")
        self.model_button.setEnabled(False)
        worker = ModelListWorker(provider, timeout=min(30.0, max(5.0, self.timeout.value())))
        worker.models_ready.connect(self._on_models_ready)
        worker.failed.connect(self._on_models_failed)
        worker.finished.connect(self._on_models_finished)
        self._model_worker = worker
        worker.start()

    def _on_models_ready(self, models: object) -> None:
        model_list = list(models) if isinstance(models, (list, tuple)) else []
        requested = self.model.text().strip()
        if requested and requested in model_list:
            self.test_status.setStyleSheet("color: #34d399;")
            self.test_status.setText(f"Model available. {len(model_list)} models reported.")
        elif (self.base_url.text().strip().lower().find(TOKEN_HARBOR_HOST) >= 0):
            self.test_status.setStyleSheet("color: #f87171;")
            self.test_status.setText(
                f"Free model {TOKEN_HARBOR_MODEL} is not listed by the provider ({len(model_list)} models)."
            )
        else:
            self.test_status.setStyleSheet("color: #f87171;")
            self.test_status.setText(f"Configured model not listed ({len(model_list)} models reported).")

    def _on_models_failed(self, message: str) -> None:
        self.test_status.setStyleSheet("color: #f87171;")
        self.test_status.setText(message)

    def _on_models_finished(self) -> None:
        worker = self._model_worker
        self._model_worker = None
        self.model_button.setEnabled(True)
        if worker is not None:
            worker.deleteLater()

    # -------------------------------------------------------------- lifecycle
    def show_window(self, tab: str | None = None) -> None:
        self._form_error = ""
        self.error_label.hide()
        self._refresh_status()
        if tab:
            mapping = {
                "general": 0,
                "provider": 1,
                "generation": 2,
                "keyboard": 3,
                "privacy": 4,
                "advanced": 5,
            }
            self.nav.setCurrentRow(mapping.get(tab, 0))
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        event.ignore()
        self.hide()

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt API
        if (
            event.type() == QEvent.Type.WindowStateChange
            and self.isMinimized()
            and self._controller.config.general.minimize_to_tray
        ):
            QTimer.singleShot(0, self.hide)
        super().changeEvent(event)

    def shutdown(self) -> None:
        worker = self._test_worker
        self._test_worker = None
        if worker is not None:
            try:
                worker.cancel()
                worker.wait(2500)
            except Exception:
                log.exception("Could not stop the connection test worker")
        model_worker = self._model_worker
        self._model_worker = None
        if model_worker is not None:
            try:
                if not model_worker.wait(2500):
                    model_worker.terminate()
                    model_worker.wait(1000)
            except Exception:
                log.exception("Could not stop the model list worker")
