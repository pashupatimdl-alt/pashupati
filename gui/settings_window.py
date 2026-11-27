"""Settings configuration window covering Browser, Audit, Popup, Safety, and Selectors."""

from __future__ import annotations

import json
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from config.selectors import SelectorConfig
from config.settings import AppSettings, AutomationMode


class SettingsWidget(QWidget):
    """Editable configuration panel persisted to JSON and SQLite."""

    settings_saved = Signal(object, object)  # AppSettings, SelectorConfig

    def __init__(self, settings: AppSettings, selectors: SelectorConfig) -> None:
        super().__init__()
        self.settings = settings
        self.selectors = selectors
        self._build_ui()
        self.load_from_settings()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        vbox = QVBoxLayout(content)
        vbox.setSpacing(12)

        # Browser Settings
        b_group = QGroupBox("Browser Settings")
        b_form = QFormLayout(b_group)
        self.plaza_edit = QLineEdit()
        self.url_edit = QLineEdit()
        self.edge_path_edit = QLineEdit()
        edge_browse = QPushButton("Browse...")
        edge_browse.clicked.connect(self._browse_edge_exe)
        edge_row = QHBoxLayout()
        edge_row.addWidget(self.edge_path_edit, stretch=1)
        edge_row.addWidget(edge_browse)

        self.profile_dir_edit = QLineEdit()
        self.cdp_endpoint_edit = QLineEdit()
        self.conn_timeout_spin = QSpinBox()
        self.conn_timeout_spin.setRange(2000, 60000)
        self.conn_timeout_spin.setSingleStep(1000)

        b_form.addRow("Plaza Name:", self.plaza_edit)
        b_form.addRow("TollXpert URL:", self.url_edit)
        b_form.addRow("Edge Executable Path:", edge_row)
        b_form.addRow("Dedicated Profile Dir:", self.profile_dir_edit)
        b_form.addRow("CDP Endpoint:", self.cdp_endpoint_edit)
        b_form.addRow("Connection Timeout (ms):", self.conn_timeout_spin)
        vbox.addWidget(b_group)

        # Audit Settings
        a_group = QGroupBox("Audit & Detection Settings")
        a_form = QFormLayout(a_group)
        self.priority_edit = QLineEdit()
        self.priority_edit.setToolTip("Comma-separated order: avc_class, tc_class, fake_violation")
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Dry Run", AutomationMode.DRY_RUN.value)
        self.mode_combo.addItem("Assisted", AutomationMode.ASSISTED.value)
        self.mode_combo.addItem("Automatic", AutomationMode.AUTOMATIC.value)
        self.auto_auth_chk = QCheckBox("Explicitly Authorize Automatic Mode")
        self.retries_spin = QSpinBox()
        self.retries_spin.setRange(0, 10)
        self.wait_click_spin = QSpinBox()
        self.wait_click_spin.setRange(100, 10000)
        self.verify_timeout_spin = QSpinBox()
        self.verify_timeout_spin.setRange(1000, 30000)
        self.confidence_spin = QDoubleSpinBox()
        self.confidence_spin.setRange(0.30, 0.99)
        self.confidence_spin.setSingleStep(0.05)
        self.ocr_chk = QCheckBox("Enable Tesseract OCR Fallback")
        self.tesseract_edit = QLineEdit()

        a_form.addRow("Audit Priority Order:", self.priority_edit)
        a_form.addRow("Default Mode:", self.mode_combo)
        a_form.addRow("Automatic Auth:", self.auto_auth_chk)
        a_form.addRow("Max Retries:", self.retries_spin)
        a_form.addRow("Wait After Click (ms):", self.wait_click_spin)
        a_form.addRow("Verification Timeout (ms):", self.verify_timeout_spin)
        a_form.addRow("Confidence Threshold:", self.confidence_spin)
        a_form.addRow("OCR Fallback:", self.ocr_chk)
        a_form.addRow("Tesseract Path (optional):", self.tesseract_edit)
        vbox.addWidget(a_group)

        # Popup Settings
        p_group = QGroupBox("Popup Settings")
        p_form = QFormLayout(p_group)
        self.cash_text_edit = QLineEdit()
        self.cash_resp_combo = QComboBox()
        self.cash_resp_combo.addItems(["NO", "YES"])
        self.fv_patterns_edit = QLineEdit()
        self.fv_resp_combo = QComboBox()
        self.fv_resp_combo.addItems(["YES", "NO"])
        self.fv_requires_confirm_chk = QCheckBox("Require Confirm Click After Fake Violation YES (Default: OFF)")
        self.unknown_action_combo = QComboBox()
        self.unknown_action_combo.addItems(["PAUSE"])

        p_form.addRow("Cash Popup Expected Text:", self.cash_text_edit)
        p_form.addRow("Cash Popup Response:", self.cash_resp_combo)
        p_form.addRow("Fake Violation Patterns (comma):", self.fv_patterns_edit)
        p_form.addRow("Fake Violation Response:", self.fv_resp_combo)
        p_form.addRow(self.fv_requires_confirm_chk)
        p_form.addRow("Unknown Popup Action:", self.unknown_action_combo)
        vbox.addWidget(p_group)

        # Safety Settings
        s_group = QGroupBox("Safety Settings")
        s_form = QFormLayout(s_group)
        self.consec_fail_spin = QSpinBox()
        self.consec_fail_spin.setRange(1, 20)
        self.dup_chk = QCheckBox("Pause on Duplicate Transaction")
        self.unexp_chk = QCheckBox("Pause on Unexpected Screen")
        self.multi_green_chk = QCheckBox("Pause when Multiple Action Buttons are Green")
        self.assisted_confirm_chk = QCheckBox("Require Operator Confirm Approval in Assisted Mode")
        self.debug_shot_chk = QCheckBox("Save Debug Screenshots on Errors/Pauses")

        s_form.addRow("Stop After Consecutive Failures:", self.consec_fail_spin)
        s_form.addRow(self.dup_chk)
        s_form.addRow(self.unexp_chk)
        s_form.addRow(self.multi_green_chk)
        s_form.addRow(self.assisted_confirm_chk)
        s_form.addRow(self.debug_shot_chk)
        vbox.addWidget(s_group)

        # Custom Selector Override JSON
        sel_group = QGroupBox("DOM Selectors Configuration (Advanced JSON)")
        sel_vbox = QVBoxLayout(sel_group)
        sel_hint = QLabel(
            "Customize CSS/XPath selectors after inspecting live TollXpert DOM (selectors_override.json)."
        )
        self.selectors_editor = QPlainTextEdit()
        self.selectors_editor.setMinimumHeight(180)
        sel_vbox.addWidget(sel_hint)
        sel_vbox.addWidget(self.selectors_editor)
        vbox.addWidget(sel_group)

        scroll.setWidget(content)
        root.addWidget(scroll, stretch=1)

        # Save Row
        btn_row = QHBoxLayout()
        save_btn = QPushButton("Save Settings")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.clicked.connect(self._save_clicked)
        reload_btn = QPushButton("Reload Defaults")
        reload_btn.clicked.connect(self._reset_defaults)
        btn_row.addStretch(1)
        btn_row.addWidget(reload_btn)
        btn_row.addWidget(save_btn)
        root.addLayout(btn_row)

    def _browse_edge_exe(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Select Microsoft Edge Executable")
        if path:
            self.edge_path_edit.setText(path)

    def load_from_settings(self) -> None:
        self.plaza_edit.setText(self.settings.plaza_name)
        self.url_edit.setText(self.settings.browser.tollxpert_url)
        self.edge_path_edit.setText(self.settings.browser.browser_executable_path)
        self.profile_dir_edit.setText(self.settings.browser.browser_profile_dir)
        self.cdp_endpoint_edit.setText(self.settings.browser.cdp_endpoint)
        self.conn_timeout_spin.setValue(self.settings.browser.connection_timeout_ms)

        self.priority_edit.setText(", ".join(self.settings.audit.audit_priority))
        idx = self.mode_combo.findData(self.settings.audit.automation_mode)
        if idx >= 0:
            self.mode_combo.setCurrentIndex(idx)
        self.auto_auth_chk.setChecked(self.settings.audit.automatic_mode_authorized)
        self.retries_spin.setValue(self.settings.audit.max_retries)
        self.wait_click_spin.setValue(self.settings.audit.wait_after_click_ms)
        self.verify_timeout_spin.setValue(self.settings.audit.transaction_verification_timeout_ms)
        self.confidence_spin.setValue(self.settings.audit.detection_confidence_threshold)
        self.ocr_chk.setChecked(self.settings.audit.enable_ocr_fallback)
        self.tesseract_edit.setText(self.settings.audit.tesseract_cmd)

        self.cash_text_edit.setText(self.settings.popup.cash_popup_text)
        self.cash_resp_combo.setCurrentText(self.settings.popup.cash_popup_response)
        self.fv_patterns_edit.setText(", ".join(self.settings.popup.fake_violation_popup_patterns))
        self.fv_resp_combo.setCurrentText(self.settings.popup.fake_violation_response)
        self.fv_requires_confirm_chk.setChecked(self.settings.popup.fake_violation_requires_confirm)
        self.unknown_action_combo.setCurrentText(self.settings.popup.unknown_popup_action)

        self.consec_fail_spin.setValue(self.settings.safety.stop_after_consecutive_failures)
        self.dup_chk.setChecked(self.settings.safety.pause_on_duplicate_transaction)
        self.unexp_chk.setChecked(self.settings.safety.pause_on_unexpected_screen)
        self.multi_green_chk.setChecked(self.settings.safety.pause_on_multiple_green)
        self.assisted_confirm_chk.setChecked(self.settings.safety.require_confirm_approval_in_assisted)
        self.debug_shot_chk.setChecked(self.settings.safety.save_debug_screenshots)

        from dataclasses import asdict
        self.selectors_editor.setPlainText(json.dumps(asdict(self.selectors), indent=2))

    def _save_clicked(self) -> None:
        try:
            raw_sel = json.loads(self.selectors_editor.toPlainText())
            new_selectors = SelectorConfig(**{
                k: v for k, v in raw_sel.items() if k in SelectorConfig.__dataclass_fields__
            })
        except Exception as exc:
            QMessageBox.warning(self, "Invalid Selector JSON", f"Please fix selector JSON: {exc}")
            return

        self.settings.plaza_name = self.plaza_edit.text().strip() or "Toll Plaza"
        self.settings.browser.tollxpert_url = self.url_edit.text().strip()
        self.settings.browser.browser_executable_path = self.edge_path_edit.text().strip()
        self.settings.browser.browser_profile_dir = self.profile_dir_edit.text().strip()
        self.settings.browser.cdp_endpoint = self.cdp_endpoint_edit.text().strip()
        self.settings.browser.connection_timeout_ms = self.conn_timeout_spin.value()

        priorities = [p.strip() for p in self.priority_edit.text().split(",") if p.strip()]
        self.settings.audit.audit_priority = priorities or ["avc_class", "tc_class", "fake_violation"]
        self.settings.audit.automation_mode = self.mode_combo.currentData()
        self.settings.audit.automatic_mode_authorized = self.auto_auth_chk.isChecked()
        self.settings.audit.max_retries = self.retries_spin.value()
        self.settings.audit.wait_after_click_ms = self.wait_click_spin.value()
        self.settings.audit.transaction_verification_timeout_ms = self.verify_timeout_spin.value()
        self.settings.audit.detection_confidence_threshold = self.confidence_spin.value()
        self.settings.audit.enable_ocr_fallback = self.ocr_chk.isChecked()
        self.settings.audit.tesseract_cmd = self.tesseract_edit.text().strip()

        self.settings.popup.cash_popup_text = self.cash_text_edit.text().strip()
        self.settings.popup.cash_popup_response = self.cash_resp_combo.currentText()
        self.settings.popup.fake_violation_popup_patterns = [
            p.strip() for p in self.fv_patterns_edit.text().split(",") if p.strip()
        ]
        self.settings.popup.fake_violation_response = self.fv_resp_combo.currentText()
        self.settings.popup.fake_violation_requires_confirm = self.fv_requires_confirm_chk.isChecked()
        self.settings.popup.unknown_popup_action = self.unknown_action_combo.currentText()

        self.settings.safety.stop_after_consecutive_failures = self.consec_fail_spin.value()
        self.settings.safety.pause_on_duplicate_transaction = self.dup_chk.isChecked()
        self.settings.safety.pause_on_unexpected_screen = self.unexp_chk.isChecked()
        self.settings.safety.pause_on_multiple_green = self.multi_green_chk.isChecked()
        self.settings.safety.require_confirm_approval_in_assisted = self.assisted_confirm_chk.isChecked()
        self.settings.safety.save_debug_screenshots = self.debug_shot_chk.isChecked()

        self.settings.save()
        new_selectors.save(self.settings.selectors_override_path)
        self.selectors = new_selectors
        self.settings_saved.emit(self.settings, self.selectors)
        QMessageBox.information(self, "Settings Saved", "Configuration saved successfully.")

    def _reset_defaults(self) -> None:
        self.settings = AppSettings()
        self.selectors = SelectorConfig()
        self.load_from_settings()
