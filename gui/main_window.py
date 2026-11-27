"""Main Application Window and Background Browser/Audit Worker Thread."""

from __future__ import annotations

import json
import queue
from datetime import datetime
from typing import Any

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDialog,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QTabWidget,
    QVBoxLayout,
)

from audit.audit_engine import AuditEngine, AuditEngineCallbacks, EngineState
from audit.decision_engine import AuditDecision
from browser.playwright_client import PlaywrightClient
from config.selectors import SelectorConfig
from config.settings import APP_NAME, APP_VERSION, AppSettings, AutomationMode
from database.db_manager import DatabaseManager
from detection.button_detector import ButtonStatusResult
from detection.transaction_reader import TransactionData
from .calibration_window import CalibrationWidget
from .dashboard import DashboardWidget
from .logs_window import LogsWidget
from .settings_window import SettingsWidget
from .theme import create_app_icon


class BrowserAuditWorker(QThread):
    """Single-thread Playwright + AuditEngine owner keeping the GUI responsive."""

    log_signal = Signal(str)
    connection_signal = Signal(bool, str)
    plaza_signal = Signal(str)
    state_signal = Signal(str, str)
    transaction_signal = Signal(object, object, object, str, str)
    summary_signal = Signal(object, str)
    approval_signal = Signal(object, object)
    alert_signal = Signal(str, str)
    screenshot_signal = Signal(bytes)
    dom_snapshot_signal = Signal(dict)

    def __init__(self, settings: AppSettings, selectors: SelectorConfig, db: DatabaseManager) -> None:
        super().__init__()
        self.settings = settings
        self.selectors = selectors
        self.db = db
        self._cmd_queue: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue()
        self._running = True
        self.client: PlaywrightClient | None = None
        self.engine: AuditEngine | None = None

    def enqueue(self, command: str, **kwargs: Any) -> None:
        self._cmd_queue.put((command, kwargs))

    def shutdown(self) -> None:
        self._running = False
        if self.engine:
            self.engine.request_stop("Application closing")
        self.enqueue("_quit")
        self.wait(3000)

    def _build_engine(self) -> None:
        assert self.client is not None
        callbacks = AuditEngineCallbacks(
            on_log=self.log_signal.emit,
            on_state_changed=lambda st, msg: self.state_signal.emit(st.value, msg),
            on_transaction_updated=lambda tx, btns, dec, step, res: self.transaction_signal.emit(
                tx, btns, dec, step, res
            ),
            on_summary_updated=lambda counts, cur: self.summary_signal.emit(counts, cur),
            on_approval_requested=lambda tx, dec: self.approval_signal.emit(tx, dec),
            on_alert=lambda title, msg: self.alert_signal.emit(title, msg),
        )
        self.engine = AuditEngine(
            self.settings, self.selectors, self.db, self.client, callbacks=callbacks
        )

    def run(self) -> None:
        self.client = PlaywrightClient(self.settings.browser)
        self.client.set_status_callback(
            lambda m: self.log_signal.emit(f"{datetime.now().strftime('%H:%M:%S')} - {m}")
        )
        self._build_engine()

        while self._running:
            try:
                cmd, payload = self._cmd_queue.get(timeout=0.25)
            except queue.Empty:
                continue

            if cmd == "_quit":
                break

            try:
                self._handle_command(cmd, payload)
            except Exception as exc:
                self.alert_signal.emit("Worker Error", str(exc))
                self.log_signal.emit(f"{datetime.now().strftime('%H:%M:%S')} - Worker error: {exc}")

        if self.client:
            self.client.disconnect()

    def _handle_command(self, cmd: str, payload: dict[str, Any]) -> None:
        assert self.client is not None and self.engine is not None

        if cmd == "update_config":
            self.settings = payload["settings"]
            self.selectors = payload["selectors"]
            self.client.settings = self.settings.browser
            self._build_engine()
            return

        if cmd == "connect_edge":
            url = payload.get("url", "")
            mode = payload.get("mode", "launch_dedicated")
            if url:
                self.settings.browser.tollxpert_url = url
            self.settings.browser.connection_mode = mode
            self.client.settings = self.settings.browser
            ok, msg = self.client.connect(mode=mode)
            self.connection_signal.emit(ok, msg)
            self.log_signal.emit(f"{datetime.now().strftime('%H:%M:%S')} - {msg}")
            if ok and url:
                nav_ok, nav_msg = self.client.navigate(url)
                self.log_signal.emit(f"{datetime.now().strftime('%H:%M:%S')} - {nav_msg}")
                if not nav_ok:
                    self.alert_signal.emit("Navigation Warning", nav_msg)
            return

        if cmd == "open_url":
            url = payload.get("url", "")
            if url:
                self.settings.browser.tollxpert_url = url
            if not self.client.is_connected:
                self.alert_signal.emit("Not Connected", "Connect Microsoft Edge before opening TollXpert.")
                return
            nav_ok, nav_msg = self.client.navigate(url)
            self.log_signal.emit(f"{datetime.now().strftime('%H:%M:%S')} - {nav_msg}")
            if not nav_ok:
                self.alert_signal.emit("Navigation Warning", nav_msg)
            return

        if cmd == "inspect_dom":
            self.client.select_active_audit_page()
            snap = self.client.inspect_dom_snapshot()
            self.dom_snapshot_signal.emit(snap)
            return

        if cmd == "capture_screenshot":
            self.client.select_active_audit_page()
            png = self.client.capture_screenshot_bytes()
            if png:
                self.screenshot_signal.emit(png)
            else:
                self.alert_signal.emit("Screenshot Failed", "Connect Edge and open a page first.")
            return

        if cmd == "test_detection":
            self.client.select_active_audit_page()
            page_state = self.engine.page_detector.detect()
            if page_state.plaza_name:
                self.plaza_signal.emit(page_state.plaza_name)
            self.log_signal.emit(
                f"{datetime.now().strftime('%H:%M:%S')} - Page Detection: {page_state.status.value} ({page_state.message})"
            )
            tx = self.engine.tx_reader.read(
                self.client, use_ocr_fallback=self.settings.audit.enable_ocr_fallback
            )
            btns = self.engine.button_detector.detect_all_buttons(self.client)
            dec = self.engine.decision_engine.decide(btns)
            pop = self.engine.popup_detector.detect_active_popup(self.client)
            self.transaction_signal.emit(
                tx,
                btns,
                dec,
                f"Test Detection ({page_state.status.value})",
                f"Popup: {pop.popup_type.value}" if pop.is_present else "TEST_OK",
            )
            return

        if cmd == "single_dry_run":
            self.client.select_active_audit_page()
            self.engine.process_single_cycle(mode=AutomationMode.DRY_RUN)
            return

        if cmd == "start_audit":
            self.client.select_active_audit_page()
            self.engine.start_loop()
            return


class MainWindow(QMainWindow):
    """Main desktop application window hosting Dashboard, Calibration, Logs, and Settings."""

    def __init__(self, settings: AppSettings, selectors: SelectorConfig, db: DatabaseManager) -> None:
        super().__init__()
        self.settings = settings
        self.selectors = selectors
        self.db = db

        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")
        self.setWindowIcon(create_app_icon(64))
        self.resize(1380, 880)

        self.tabs = QTabWidget()
        self.dashboard = DashboardWidget(settings)
        self.calibration = CalibrationWidget(settings)
        self.logs_tab = LogsWidget(db)
        self.settings_tab = SettingsWidget(settings, selectors)

        self.tabs.addTab(self.dashboard, "Dashboard")
        self.tabs.addTab(self.calibration, "Button Calibration")
        self.tabs.addTab(self.logs_tab, "Audit Logs & Reports")
        self.tabs.addTab(self.settings_tab, "Settings")
        self.setCentralWidget(self.tabs)

        self.worker = BrowserAuditWorker(settings, selectors, db)
        self._connect_signals()
        self.worker.start()

        # Emergency Stop shortcut (Ctrl+Shift+X)
        shortcut = QShortcut(QKeySequence(settings.safety.emergency_stop_hotkey), self)
        shortcut.activated.connect(self._emergency_stop)

    def _connect_signals(self) -> None:
        # Dashboard -> Worker
        self.dashboard.connect_edge_requested.connect(self._on_connect_edge)
        self.dashboard.open_url_requested.connect(self._on_open_url)
        self.dashboard.inspect_dom_requested.connect(
            lambda: self.worker.enqueue("inspect_dom")
        )
        self.dashboard.start_audit_requested.connect(self._on_start_audit)
        self.dashboard.pause_audit_requested.connect(self._on_pause)
        self.dashboard.resume_audit_requested.connect(self._on_resume)
        self.dashboard.stop_audit_requested.connect(self._on_stop)
        self.dashboard.dry_run_requested.connect(
            lambda: self.worker.enqueue("single_dry_run")
        )
        self.dashboard.test_detection_requested.connect(
            lambda: self.worker.enqueue("test_detection")
        )
        self.dashboard.approve_confirm_requested.connect(self._on_approval_decision)

        # Calibration & Settings
        self.calibration.capture_screenshot_requested.connect(
            lambda: self.worker.enqueue("capture_screenshot")
        )
        self.calibration.calibration_saved.connect(self._on_calibration_saved)
        self.settings_tab.settings_saved.connect(self._on_settings_saved)

        # Worker -> UI
        self.worker.log_signal.connect(self.dashboard.append_log)
        self.worker.connection_signal.connect(self.dashboard.set_connection_status)
        self.worker.plaza_signal.connect(self.dashboard.set_plaza_name)
        self.worker.state_signal.connect(self._on_engine_state_changed)
        self.worker.transaction_signal.connect(self._on_transaction_updated)
        self.worker.summary_signal.connect(
            lambda counts, cur: self.dashboard.update_summary_cards(counts, cur)
        )
        self.worker.approval_signal.connect(self._on_approval_requested)
        self.worker.alert_signal.connect(self._show_alert)
        self.worker.screenshot_signal.connect(self.calibration.load_screenshot_bytes)
        self.worker.dom_snapshot_signal.connect(self._show_dom_snapshot)

        # Refresh logs when switching to Audit Logs tab
        self.tabs.currentChanged.connect(self._on_tab_changed)

    def _on_tab_changed(self, index: int) -> None:
        if self.tabs.widget(index) is self.logs_tab:
            self.logs_tab.refresh_logs()

    def _on_connect_edge(self, url: str, mode: str) -> None:
        self.settings.browser.tollxpert_url = url
        self.settings.browser.connection_mode = mode
        self.settings.save()
        self.worker.enqueue("connect_edge", url=url, mode=mode)

    def _on_open_url(self, url: str) -> None:
        self.settings.browser.tollxpert_url = url
        self.settings.save()
        self.worker.enqueue("open_url", url=url)

    def _on_start_audit(self, mode_val: str, auto_auth: bool) -> None:
        if mode_val == AutomationMode.AUTOMATIC.value and not auto_auth:
            QMessageBox.warning(
                self,
                "Authorization Required",
                "Automatic Mode requires checking the explicit authorization box before activation.",
            )
            return
        self.settings.audit.automation_mode = mode_val
        self.settings.audit.automatic_mode_authorized = auto_auth
        self.settings.save()
        self.worker.enqueue("update_config", settings=self.settings, selectors=self.selectors)
        self.worker.enqueue("start_audit")

    def _on_pause(self) -> None:
        if self.worker.engine:
            self.worker.engine.request_pause("Paused by operator")

    def _on_resume(self) -> None:
        if self.worker.engine:
            self.worker.engine.request_resume()

    def _on_stop(self) -> None:
        self.dashboard.show_approval_banner(False)
        if self.worker.engine:
            self.worker.engine.request_stop("Stopped by operator")

    def _emergency_stop(self) -> None:
        self._on_stop()
        self.dashboard.append_log(
            f"{datetime.now().strftime('%H:%M:%S')} - EMERGENCY STOP TRIGGERED ({self.settings.safety.emergency_stop_hotkey})"
        )

    def _on_approval_requested(self, tx: TransactionData, decision: AuditDecision) -> None:
        self.dashboard.show_approval_banner(
            True,
            f"Assisted Approval: Click Confirm for Trxn {tx.transaction_number} ({decision.target_button})?",
        )

    def _on_approval_decision(self, approved: bool) -> None:
        self.dashboard.show_approval_banner(False)
        if self.worker.engine:
            self.worker.engine.provide_confirm_approval(approved)

    def _on_engine_state_changed(self, state_str: str, message: str) -> None:
        if state_str != EngineState.AWAITING_CONFIRM_APPROVAL.value:
            self.dashboard.show_approval_banner(False)
        if message:
            self.statusBar().showMessage(f"[{state_str}] {message}", 8000)

    def _on_transaction_updated(
        self,
        tx: TransactionData,
        buttons: dict[str, ButtonStatusResult],
        decision: AuditDecision | None,
        step: str,
        res: str,
    ) -> None:
        self.dashboard.update_live_monitor(tx, buttons, decision, step, res)
        if tx.plaza_name:
            self.dashboard.set_plaza_name(tx.plaza_name)

    def _on_calibration_saved(self, regions: dict) -> None:
        self.settings.audit.calibrated_regions = regions
        self.worker.enqueue("update_config", settings=self.settings, selectors=self.selectors)

    def _on_settings_saved(self, settings: AppSettings, selectors: SelectorConfig) -> None:
        self.settings = settings
        self.selectors = selectors
        self.dashboard.set_plaza_name(settings.plaza_name)
        self.dashboard.url_input.setText(settings.browser.tollxpert_url)
        self.worker.enqueue("update_config", settings=settings, selectors=selectors)

    def _show_alert(self, title: str, message: str) -> None:
        QMessageBox.warning(self, title, message)

    def _show_dom_snapshot(self, snapshot: dict) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Live TollXpert DOM Inspector")
        dlg.resize(760, 520)
        vbox = QVBoxLayout(dlg)
        txt = QPlainTextEdit()
        txt.setReadOnly(True)
        txt.setPlainText(json.dumps(snapshot, indent=2))
        vbox.addWidget(txt)
        dlg.exec()

    def closeEvent(self, event) -> None:
        self.worker.shutdown()
        self.db.close()
        super().closeEvent(event)
