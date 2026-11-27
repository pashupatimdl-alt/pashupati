"""Main Dashboard widget displaying connection, summary cards, controls, live monitor, and log."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
from datetime import datetime

from audit.decision_engine import AuditDecision
from config.settings import AppSettings, APP_NAME, APP_VERSION, AutomationMode
from detection.button_detector import ButtonStatusResult
from detection.transaction_reader import TransactionData
from .theme import COLORS, create_app_icon, status_pill_style


class SummaryCard(QFrame):
    """Metric card for the Audit Summary grid."""

    def __init__(self, title: str, accent_color: str = COLORS["primary_lime"]) -> None:
        super().__init__()
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(4)

        self.title_lbl = QLabel(title)
        self.title_lbl.setStyleSheet(f"color: {COLORS['text_grey']}; font-size: 11px; font-weight: 600;")
        self.value_lbl = QLabel("0")
        self.value_lbl.setStyleSheet(f"color: {accent_color}; font-size: 22px; font-weight: 800;")

        layout.addWidget(self.title_lbl)
        layout.addWidget(self.value_lbl)

    def set_value(self, value: str | int) -> None:
        self.value_lbl.setText(str(value))


class DashboardWidget(QWidget):
    """Primary operator dashboard matching all Section 9 requirements."""

    connect_edge_requested = Signal(str, str)  # url, connection_mode
    open_url_requested = Signal(str)
    inspect_dom_requested = Signal()
    start_audit_requested = Signal(str, bool)  # automation_mode, auto_authorized
    pause_audit_requested = Signal()
    resume_audit_requested = Signal()
    stop_audit_requested = Signal()
    dry_run_requested = Signal()
    test_detection_requested = Signal()
    approve_confirm_requested = Signal(bool)  # True=Approve, False=Reject

    def __init__(self, settings: AppSettings) -> None:
        super().__init__()
        self.settings = settings
        self._build_ui()
        self._start_clock()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)
        outer.setSpacing(10)

        # ------------------------------------------------------------------
        # TOP BAR
        # ------------------------------------------------------------------
        top_card = QFrame()
        top_card.setObjectName("Card")
        top_layout = QHBoxLayout(top_card)
        top_layout.setContentsMargins(14, 10, 14, 10)

        logo_lbl = QLabel()
        logo_lbl.setPixmap(create_app_icon(40).pixmap(40, 40))

        title_box = QVBoxLayout()
        title_box.setSpacing(1)
        app_title = QLabel(APP_NAME)
        app_title.setStyleSheet("font-size: 18px; font-weight: 800;")
        ver_lbl = QLabel(f"Version {APP_VERSION}  |  Target: TollXpert 3.0.0.2")
        ver_lbl.setStyleSheet(f"color: {COLORS['text_grey']}; font-size: 11px;")
        title_box.addWidget(app_title)
        title_box.addWidget(ver_lbl)

        self.plaza_lbl = QLabel(f"Plaza: {self.settings.plaza_name}")
        self.plaza_lbl.setStyleSheet(f"color: {COLORS['secondary_blue']}; font-weight: 700; font-size: 14px;")

        self.browser_badge = QLabel("DISCONNECTED")
        self.browser_badge.setStyleSheet(status_pill_style("DISCONNECTED"))

        self.clock_lbl = QLabel("")
        self.clock_lbl.setStyleSheet(f"color: {COLORS['text_grey']}; font-weight: 600;")

        top_layout.addWidget(logo_lbl)
        top_layout.addLayout(title_box)
        top_layout.addStretch(1)
        top_layout.addWidget(self.plaza_lbl)
        top_layout.addSpacing(16)
        top_layout.addWidget(QLabel("Edge:"))
        top_layout.addWidget(self.browser_badge)
        top_layout.addSpacing(16)
        top_layout.addWidget(self.clock_lbl)
        outer.addWidget(top_card)

        # ------------------------------------------------------------------
        # CONNECTION SECTION
        # ------------------------------------------------------------------
        conn_group = QGroupBox("Browser Connection (Microsoft Edge)")
        conn_layout = QHBoxLayout(conn_group)
        conn_layout.setSpacing(10)

        self.url_input = QLineEdit(self.settings.browser.tollxpert_url)
        self.url_input.setPlaceholderText("Enter TollXpert IP URL (e.g. http://192.168.1.100)")

        self.conn_mode_combo = QComboBox()
        self.conn_mode_combo.addItem("Dedicated Edge Session", "launch_dedicated")
        self.conn_mode_combo.addItem("Attach Existing Edge (CDP)", "attach_cdp")
        idx = self.conn_mode_combo.findData(self.settings.browser.connection_mode)
        if idx >= 0:
            self.conn_mode_combo.setCurrentIndex(idx)

        self.connect_btn = QPushButton("CONNECT EDGE")
        self.connect_btn.setObjectName("PrimaryBtn")
        self.connect_btn.clicked.connect(
            lambda: self.connect_edge_requested.emit(
                self.url_input.text().strip(),
                self.conn_mode_combo.currentData(),
            )
        )

        self.open_url_btn = QPushButton("Open TollXpert")
        self.open_url_btn.setObjectName("SecondaryBtn")
        self.open_url_btn.clicked.connect(
            lambda: self.open_url_requested.emit(self.url_input.text().strip())
        )

        self.inspect_dom_btn = QPushButton("Inspect DOM")
        self.inspect_dom_btn.clicked.connect(self.inspect_dom_requested.emit)

        self.conn_status_lbl = QLabel("Not connected")
        self.conn_status_lbl.setStyleSheet(f"color: {COLORS['text_grey']};")

        conn_layout.addWidget(QLabel("TollXpert URL:"))
        conn_layout.addWidget(self.url_input, stretch=3)
        conn_layout.addWidget(self.conn_mode_combo, stretch=1)
        conn_layout.addWidget(self.connect_btn)
        conn_layout.addWidget(self.open_url_btn)
        conn_layout.addWidget(self.inspect_dom_btn)
        conn_layout.addWidget(self.conn_status_lbl, stretch=2)
        outer.addWidget(conn_group)

        # ------------------------------------------------------------------
        # AUDIT SUMMARY CARDS
        # ------------------------------------------------------------------
        summary_layout = QHBoxLayout()
        summary_layout.setSpacing(10)
        self.card_total = SummaryCard("Total Transactions", COLORS["text_white"])
        self.card_audited = SummaryCard("Audited Transactions", COLORS["secondary_blue"])
        self.card_success = SummaryCard("Successful", COLORS["primary_lime"])
        self.card_failed = SummaryCard("Failed", COLORS["error_red"])
        self.card_pending = SummaryCard("Pending / Paused", COLORS["warning_orange"])
        self.card_current = SummaryCard("Current Transaction", COLORS["primary_lime"])

        for c in (
            self.card_total,
            self.card_audited,
            self.card_success,
            self.card_failed,
            self.card_pending,
            self.card_current,
        ):
            summary_layout.addWidget(c)
        outer.addLayout(summary_layout)

        # ------------------------------------------------------------------
        # AUDIT CONTROLS & MODE SELECTOR
        # ------------------------------------------------------------------
        ctrl_group = QGroupBox("Audit Controls & Execution Mode")
        ctrl_vbox = QVBoxLayout(ctrl_group)

        row1 = QHBoxLayout()
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Mode A: DRY RUN (Simulate Only)", AutomationMode.DRY_RUN.value)
        self.mode_combo.addItem("Mode B: ASSISTED AUDIT (Approve Confirm)", AutomationMode.ASSISTED.value)
        self.mode_combo.addItem("Mode C: AUTOMATIC AUDIT", AutomationMode.AUTOMATIC.value)
        m_idx = self.mode_combo.findData(self.settings.audit.automation_mode)
        if m_idx >= 0:
            self.mode_combo.setCurrentIndex(m_idx)

        self.auto_auth_chk = QCheckBox("I explicitly authorize Automatic Mode execution")
        self.auto_auth_chk.setChecked(self.settings.audit.automatic_mode_authorized)

        self.start_btn = QPushButton("START AUDIT")
        self.start_btn.setObjectName("PrimaryBtn")
        self.start_btn.clicked.connect(
            lambda: self.start_audit_requested.emit(
                self.mode_combo.currentData(),
                self.auto_auth_chk.isChecked(),
            )
        )

        self.pause_btn = QPushButton("PAUSE")
        self.pause_btn.setObjectName("WarningBtn")
        self.pause_btn.clicked.connect(self.pause_audit_requested.emit)

        self.resume_btn = QPushButton("RESUME")
        self.resume_btn.setObjectName("SecondaryBtn")
        self.resume_btn.clicked.connect(self.resume_audit_requested.emit)

        self.stop_btn = QPushButton("STOP")
        self.stop_btn.setObjectName("DangerBtn")
        self.stop_btn.clicked.connect(self.stop_audit_requested.emit)

        self.dry_run_btn = QPushButton("DRY RUN")
        self.dry_run_btn.clicked.connect(self.dry_run_requested.emit)

        self.test_detect_btn = QPushButton("TEST DETECTION")
        self.test_detect_btn.clicked.connect(self.test_detection_requested.emit)

        row1.addWidget(QLabel("Mode:"))
        row1.addWidget(self.mode_combo)
        row1.addWidget(self.auto_auth_chk)
        row1.addStretch(1)
        row1.addWidget(self.start_btn)
        row1.addWidget(self.pause_btn)
        row1.addWidget(self.resume_btn)
        row1.addWidget(self.stop_btn)
        row1.addWidget(self.dry_run_btn)
        row1.addWidget(self.test_detect_btn)
        ctrl_vbox.addLayout(row1)

        # Assisted Mode Confirm Approval Bar
        self.approval_frame = QFrame()
        self.approval_frame.setStyleSheet(
            f"background-color: #292114; border: 1px solid {COLORS['warning_orange']}; border-radius: 8px;"
        )
        app_layout = QHBoxLayout(self.approval_frame)
        app_layout.setContentsMargins(10, 6, 10, 6)
        self.approval_lbl = QLabel("Assisted Mode Approval: Waiting for operator confirmation...")
        self.approval_lbl.setStyleSheet(f"color: {COLORS['warning_orange']}; font-weight: 700;")
        self.approve_btn = QPushButton("APPROVE CONFIRM")
        self.approve_btn.setObjectName("PrimaryBtn")
        self.approve_btn.clicked.connect(lambda: self.approve_confirm_requested.emit(True))
        self.reject_btn = QPushButton("REJECT / PAUSE")
        self.reject_btn.setObjectName("DangerBtn")
        self.reject_btn.clicked.connect(lambda: self.approve_confirm_requested.emit(False))
        app_layout.addWidget(self.approval_lbl, stretch=1)
        app_layout.addWidget(self.approve_btn)
        app_layout.addWidget(self.reject_btn)
        self.approval_frame.setVisible(False)
        ctrl_vbox.addWidget(self.approval_frame)

        outer.addWidget(ctrl_group)

        # ------------------------------------------------------------------
        # LOWER SPLIT: LIVE AUDIT MONITOR + LIVE ACTIVITY LOG
        # ------------------------------------------------------------------
        bottom_layout = QHBoxLayout()
        bottom_layout.setSpacing(10)

        # Live Audit Monitor
        mon_group = QGroupBox("Live Audit Monitor")
        mon_grid = QGridLayout(mon_group)
        mon_grid.setSpacing(8)

        self.mon_fields: dict[str, QLabel] = {}
        fields = [
            ("trxn_no", "Current Transaction Number"),
            ("vehicle_no", "Vehicle Number"),
            ("vehicle_class", "Vehicle Class (TC)"),
            ("amount", "Amount"),
            ("lane_shift", "Lane / Shift"),
            ("payment_mode", "Payment / Mode"),
            ("avc_info", "AVC Class / Axles"),
            ("wim_info", "WIM Weight / Status"),
            ("avc_status", "AVC Class Button"),
            ("tc_status", "TC Class Button"),
            ("fv_status", "Fake Violation Button"),
            ("detected_action", "Detected Action"),
            ("current_step", "Current Processing Step"),
            ("last_result", "Last Action Result"),
        ]

        for row, (key, label_text) in enumerate(fields):
            lbl = QLabel(f"{label_text}:")
            lbl.setStyleSheet(f"color: {COLORS['text_grey']}; font-weight: 600;")
            val = QLabel("-")
            val.setWordWrap(True)
            val.setStyleSheet("font-weight: 700;")
            self.mon_fields[key] = val
            mon_grid.addWidget(lbl, row, 0)
            mon_grid.addWidget(val, row, 1)

        mon_grid.setColumnStretch(1, 1)

        # Live Activity Log
        log_group = QGroupBox("Live Activity Log")
        log_vbox = QVBoxLayout(log_group)
        self.log_console = QPlainTextEdit()
        self.log_console.setReadOnly(True)
        self.log_console.setMaximumBlockCount(1500)
        mono = QFont("Consolas" if hasattr(QFont, "Monospace") else "Courier New", 11)
        mono.setStyleHint(QFont.StyleHint.Monospace)
        self.log_console.setFont(mono)
        self.log_console.setStyleSheet(
            f"background-color: #0D1117; color: #D1D5DB; border: 1px solid {COLORS['border']};"
        )
        clear_log_btn = QPushButton("Clear Log View")
        clear_log_btn.clicked.connect(self.log_console.clear)
        log_vbox.addWidget(self.log_console, stretch=1)
        log_vbox.addWidget(clear_log_btn, alignment=Qt.AlignmentFlag.AlignRight)

        bottom_layout.addWidget(mon_group, stretch=1)
        bottom_layout.addWidget(log_group, stretch=1)
        outer.addLayout(bottom_layout, stretch=1)

    def _start_clock(self) -> None:
        self._update_clock()
        timer = QTimer(self)
        timer.timeout.connect(self._update_clock)
        timer.start(1000)

    def _update_clock(self) -> None:
        self.clock_lbl.setText(datetime.now().strftime("%Y-%m-%d  %H:%M:%S"))

    # ------------------------------------------------------------------
    # Public UI Update Slots
    # ------------------------------------------------------------------
    def append_log(self, line: str) -> None:
        self.log_console.appendPlainText(line)

    def set_connection_status(self, connected: bool, status_text: str) -> None:
        badge_text = "CONNECTED" if connected else "DISCONNECTED"
        self.browser_badge.setText(badge_text)
        self.browser_badge.setStyleSheet(status_pill_style(badge_text))
        self.conn_status_lbl.setText(status_text)

    def set_plaza_name(self, plaza_name: str) -> None:
        if plaza_name:
            self.plaza_lbl.setText(f"Plaza: {plaza_name}")

    def update_summary_cards(self, counts: dict[str, int], current_trxn: str, page_totals: tuple[str, str] = ("", "")) -> None:
        page_total, page_audited = page_totals
        self.card_total.set_value(page_total or counts.get("total", 0))
        self.card_audited.set_value(page_audited or counts.get("success", 0))
        self.card_success.set_value(counts.get("success", 0))
        self.card_failed.set_value(counts.get("failed", 0))
        self.card_pending.set_value(counts.get("pending", 0))
        self.card_current.set_value(current_trxn or "-")

    def update_live_monitor(
        self,
        tx: TransactionData,
        buttons: dict[str, ButtonStatusResult],
        decision: AuditDecision | None,
        step: str,
        result: str,
    ) -> None:
        self.mon_fields["trxn_no"].setText(tx.transaction_number or "-")
        self.mon_fields["vehicle_no"].setText(tx.vehicle_number or "-")
        self.mon_fields["vehicle_class"].setText(tx.vehicle_class or "-")
        self.mon_fields["amount"].setText(tx.amount or "-")
        self.mon_fields["lane_shift"].setText(f"Lane {tx.lane_number or '-'} / Shift {tx.shift or '-'}")
        self.mon_fields["payment_mode"].setText(f"{tx.payment_method or '-'} / {tx.transaction_mode or '-'}")
        self.mon_fields["avc_info"].setText(f"{tx.avc_class or '-'} (Axles: {tx.axle_count or '-'})")
        self.mon_fields["wim_info"].setText(f"{tx.total_weight or '-'} ({tx.paid_status or '-'})")

        for btn_key, field_key in (
            ("avc_class", "avc_status"),
            ("tc_class", "tc_status"),
            ("fake_violation", "fv_status"),
        ):
            res = buttons.get(btn_key)
            if res:
                txt = f"{res.state.value} ({res.confidence:.0%})"
                self.mon_fields[field_key].setText(txt)
                self.mon_fields[field_key].setStyleSheet(status_pill_style(res.state.value))

        self.mon_fields["detected_action"].setText(decision.action.value if decision else "-")
        self.mon_fields["current_step"].setText(step or "-")
        self.mon_fields["last_result"].setText(result or "-")
        self.mon_fields["last_result"].setStyleSheet(status_pill_style(result))

        self.update_summary_cards(
            {
                "total": int(self.card_total.value_lbl.text()) if self.card_total.value_lbl.text().isdigit() else 0,
                "success": int(self.card_success.value_lbl.text()) if self.card_success.value_lbl.text().isdigit() else 0,
                "failed": int(self.card_failed.value_lbl.text()) if self.card_failed.value_lbl.text().isdigit() else 0,
                "pending": int(self.card_pending.value_lbl.text()) if self.card_pending.value_lbl.text().isdigit() else 0,
            },
            tx.transaction_number,
            (tx.total_transactions, tx.audited_transactions),
        )

    def show_approval_banner(self, visible: bool, message: str = "") -> None:
        self.approval_frame.setVisible(visible)
        if message:
            self.approval_lbl.setText(message)
