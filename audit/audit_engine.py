"""Main Audit Engine orchestrating browser inspection, decision, popups, verification, and modes."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Callable, Optional

from browser.page_detector import PageDetector, PageState, PageStatus
from browser.playwright_client import PlaywrightClient
from config.selectors import SelectorConfig
from config.settings import AppSettings, AutomationMode
from database.db_manager import DatabaseManager
from database.models import (
    ActionLogRecord,
    AuditSessionRecord,
    ErrorLogRecord,
    TransactionLogRecord,
    utc_now_iso,
)
from detection.button_detector import ButtonDetector, ButtonStatusResult
from detection.color_detector import ColorDetector
from detection.ocr_engine import OcrEngine
from detection.popup_detector import PopupDetector, PopupType
from detection.transaction_reader import TransactionData, TransactionReader
from .decision_engine import AuditDecision, DecisionAction, DecisionEngine
from .popup_handler import PopupHandler
from .transaction_verifier import TransactionVerifier, VerificationStatus


class EngineState(str, Enum):
    """Runtime lifecycle states of the Audit Engine."""

    IDLE = "IDLE"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    AWAITING_CONFIRM_APPROVAL = "AWAITING_CONFIRM_APPROVAL"
    STOPPED = "STOPPED"
    ERROR = "ERROR"


@dataclass
class AuditEngineCallbacks:
    """Thread-safe callbacks consumed by GUI worker signals or headless test harnesses."""

    on_log: Callable[[str], None] = lambda msg: None
    on_state_changed: Callable[[EngineState, str], None] = lambda st, msg: None
    on_transaction_updated: Callable[[TransactionData, dict[str, ButtonStatusResult], AuditDecision | None, str, str], None] = (
        lambda tx, btns, dec, step, res: None
    )
    on_summary_updated: Callable[[dict[str, int], str], None] = lambda counts, cur: None
    on_approval_requested: Callable[[TransactionData, AuditDecision], None] = lambda tx, dec: None
    on_alert: Callable[[str, str], None] = lambda title, msg: None


class AuditEngine:
    """Coordinates Dry Run, Assisted, and Automatic TollXpert auditing."""

    def __init__(
        self,
        settings: AppSettings,
        selectors: SelectorConfig,
        db: DatabaseManager,
        client: PlaywrightClient,
        callbacks: AuditEngineCallbacks | None = None,
    ) -> None:
        self.settings = settings
        self.selectors = selectors
        self.db = db
        self.client = client
        self.callbacks = callbacks or AuditEngineCallbacks()

        self.color_detector = ColorDetector(settings.audit.hsv_ranges)
        self.ocr_engine = OcrEngine(settings.audit.tesseract_cmd)
        self.page_detector = PageDetector(client, selectors)
        self.button_detector = ButtonDetector(selectors, settings.audit, self.color_detector)
        self.popup_detector = PopupDetector(selectors, settings.popup, self.ocr_engine)
        self.tx_reader = TransactionReader(selectors, self.ocr_engine)

        self.decision_engine = DecisionEngine(settings.audit, settings.safety)
        self.popup_handler = PopupHandler(self.popup_detector, selectors, settings.popup)
        self.verifier = TransactionVerifier(db, settings.audit, settings.safety)

        self.state = EngineState.IDLE
        self.session_id: int | None = None
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._approval_event = threading.Event()
        self._approval_granted = False
        self._consecutive_failures = 0
        self._total_processed = 0
        self._total_success = 0
        self._total_failed = 0
        self._dry_run_seen: set[str] = set()
        self._unverified_transaction: str | None = None

    def _log(self, msg: str, *, transaction_number: str = "", step_name: str = "ENGINE", status: str = "INFO") -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.callbacks.on_log(f"{ts} - {msg}")
        if self.session_id is not None:
            self.db.log_action(
                ActionLogRecord(
                    session_id=self.session_id,
                    transaction_number=transaction_number,
                    step_name=step_name,
                    action_detail=msg,
                    status=status,
                )
            )

    def _set_state(self, new_state: EngineState, reason: str = "") -> None:
        self.state = new_state
        self.callbacks.on_state_changed(new_state, reason)

    def _capture_debug_screenshot(self, prefix: str) -> str:
        if not self.settings.safety.save_debug_screenshots:
            return ""
        ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        target = Path(self.settings.screenshots_dir) / f"{prefix}_{ts}.png"
        saved = self.client.save_screenshot(target)
        return str(saved) if saved else ""

    # ------------------------------------------------------------------
    # Operator Controls
    # ------------------------------------------------------------------
    def request_pause(self, reason: str = "Paused by operator") -> None:
        self._pause_event.set()
        self._set_state(EngineState.PAUSED, reason)
        self._log(reason, step_name="CONTROL")

    def request_resume(self) -> None:
        self._pause_event.clear()
        if self.state == EngineState.PAUSED:
            self._set_state(EngineState.RUNNING, "Resumed by operator")
            self._log("Audit resumed by operator", step_name="CONTROL")

    def request_stop(self, reason: str = "Stopped by operator") -> None:
        self._stop_event.set()
        self._pause_event.clear()
        self._approval_granted = False
        self._approval_event.set()
        self._set_state(EngineState.STOPPED, reason)
        self._log(reason, step_name="CONTROL")

    def provide_confirm_approval(self, approved: bool) -> None:
        """Called by GUI when operator approves or rejects Confirm in Assisted Mode."""
        self._approval_granted = approved
        self._approval_event.set()

    def start_loop(self, *, max_iterations: int | None = None) -> None:
        """Main synchronous audit loop (run inside background worker thread)."""
        mode = AutomationMode(self.settings.audit.automation_mode)
        if mode == AutomationMode.AUTOMATIC and not self.settings.audit.automatic_mode_authorized:
            msg = "Automatic Mode requires explicit operator authorization in Settings/GUI before starting."
            self._set_state(EngineState.ERROR, msg)
            self.callbacks.on_alert("Authorization Required", msg)
            return

        self._stop_event.clear()
        self._pause_event.clear()
        self._approval_event.clear()
        self._consecutive_failures = 0
        self._total_processed = 0
        self._total_success = 0
        self._total_failed = 0
        self._dry_run_seen.clear()

        page_state = self.page_detector.detect()
        plaza = page_state.plaza_name or self.settings.plaza_name

        self.session_id = self.db.create_session(
            AuditSessionRecord(
                plaza_name=plaza,
                tollxpert_url=self.settings.browser.tollxpert_url,
                automation_mode=mode.value,
            )
        )
        self._set_state(EngineState.RUNNING, f"Audit started in {mode.value.upper()} mode")
        self._log(f"Audit started ({mode.value.upper()} mode)", step_name="SESSION")

        iterations = 0
        try:
            while not self._stop_event.is_set():
                if max_iterations is not None and iterations >= max_iterations:
                    break
                iterations += 1

                if self._pause_event.is_set():
                    time.sleep(0.25)
                    continue

                self.process_single_cycle(mode=mode)

                if self._consecutive_failures >= self.settings.safety.stop_after_consecutive_failures:
                    msg = (
                        f"Stopping automatically after {self._consecutive_failures} "
                        "consecutive failures."
                    )
                    self._log(msg, status="ERROR")
                    self.callbacks.on_alert("Safety Stop Triggered", msg)
                    self._stop_event.set()
                    break

                time.sleep(max(0.1, self.settings.audit.poll_interval_ms / 1000.0))
        finally:
            final_status = "STOPPED" if self._stop_event.is_set() else "COMPLETED"
            if self.session_id is not None:
                self.db.update_session(
                    self.session_id,
                    status=final_status,
                    ended_at=utc_now_iso(),
                    total_processed=self._total_processed,
                    total_success=self._total_success,
                    total_failed=self._total_failed,
                )
            if self.state not in (EngineState.ERROR, EngineState.PAUSED):
                self._set_state(EngineState.STOPPED, "Audit session ended")

    # ------------------------------------------------------------------
    # Single Audit Cycle (also directly testable!)
    # ------------------------------------------------------------------
    def process_single_cycle(self, *, mode: AutomationMode | None = None) -> TransactionLogRecord | None:
        """Execute one full inspection + decision + action + verification cycle."""
        active_mode = mode or AutomationMode(self.settings.audit.automation_mode)
        start_mono = time.monotonic()
        start_ts = utc_now_iso()

        # 1. Check page & connection state
        page_state: PageState = self.page_detector.detect()
        if page_state.status != PageStatus.AUDIT_PAGE_READY:
            return self._handle_non_ready_page(page_state)

        # 2. Check for any pre-existing popup before reading/acting
        pre_popup = self.popup_detector.detect_active_popup(
            self.client, use_ocr_fallback=self.settings.audit.enable_ocr_fallback
        )
        if pre_popup.is_present:
            self._log(f"Audit Paused Due to Error: {pre_popup.message}", status="WARNING")
            self.request_pause(f"Popup requires attention: {pre_popup.message}")
            self.callbacks.on_alert("Popup Detected", pre_popup.message)
            return None

        # 3. Extract transaction info & button states
        tx_data = self.tx_reader.read(
            self.client, use_ocr_fallback=self.settings.audit.enable_ocr_fallback
        )
        if not tx_data.is_valid:
            self._log("Waiting for Next Transaction", step_name="READ")
            return None

        if self._unverified_transaction and self._unverified_transaction == tx_data.transaction_number:
            msg = (
                f"Audit Paused Due to Error: Previous transaction {self._unverified_transaction} "
                "is not verified complete."
            )
            self._log(msg, transaction_number=tx_data.transaction_number, step_name="VERIFY", status="WARNING")
            self.request_pause(msg)
            self.callbacks.on_alert("Verification Pending", msg)
            return None
        if self._unverified_transaction and self._unverified_transaction != tx_data.transaction_number:
            self._unverified_transaction = None

        if page_state.plaza_name:
            tx_data.plaza_name = page_state.plaza_name
        plaza_name = tx_data.plaza_name or self.settings.plaza_name

        buttons = self.button_detector.detect_all_buttons(self.client)
        self._log("Checking AVC Class", transaction_number=tx_data.transaction_number, step_name="DETECT")
        decision = self.decision_engine.decide(buttons)

        avc_status = buttons["avc_class"].state.value
        tc_status = buttons["tc_class"].state.value
        fv_status = buttons["fake_violation"].state.value

        if decision.action == DecisionAction.SELECT_AVC_CLASS:
            self._log("AVC Class Green Detected", transaction_number=tx_data.transaction_number, step_name="DETECT")
        elif decision.action == DecisionAction.SELECT_TC_CLASS:
            self._log("Checking TC Class", transaction_number=tx_data.transaction_number, step_name="DETECT")
            self._log("TC Class Green Detected", transaction_number=tx_data.transaction_number, step_name="DETECT")
        elif decision.action == DecisionAction.SELECT_FAKE_VIOLATION:
            self._log("Checking TC Class", transaction_number=tx_data.transaction_number, step_name="DETECT")
            self._log("Fake Violation Green Detected", transaction_number=tx_data.transaction_number, step_name="DETECT")
        elif decision.action == DecisionAction.WAIT_NO_GREEN:
            self._log("Checking TC Class", transaction_number=tx_data.transaction_number, step_name="DETECT")

        self.callbacks.on_transaction_updated(
            tx_data, buttons, decision, "Checking Audit Buttons", "PENDING"
        )

        # 4. Dry Run Mode
        if active_mode == AutomationMode.DRY_RUN:
            return self._execute_dry_run_cycle(
                tx_data, buttons, decision, plaza_name, start_ts, start_mono
            )

        # 5. Handle wait / pause decisions before touching the browser
        if decision.action == DecisionAction.WAIT_NO_GREEN:
            self._log(
                "Waiting for Green Audit Button",
                transaction_number=tx_data.transaction_number,
                step_name="DECISION",
            )
            self.callbacks.on_transaction_updated(
                tx_data, buttons, decision, "Waiting for Green Audit Button", "WAIT"
            )
            return None

        if decision.action in (
            DecisionAction.PAUSE_MULTIPLE_GREEN,
            DecisionAction.PAUSE_LOW_CONFIDENCE,
        ):
            shot = self._capture_debug_screenshot(f"pause_{tx_data.transaction_number}")
            self._log(
                f"Audit Paused Due to Error: {decision.reason}",
                transaction_number=tx_data.transaction_number,
                step_name="DECISION",
                status="WARNING",
            )
            self.request_pause(decision.reason)
            self.callbacks.on_alert("Operator Review Required", decision.reason)
            rec = self._build_tx_record(
                tx_data, plaza_name, avc_status, tc_status, fv_status,
                action_selected="PAUSED",
                audit_result="PAUSED",
                error_description=decision.reason,
                start_ts=start_ts,
                duration_ms=(time.monotonic() - start_mono) * 1000.0,
                dry_run=False,
            )
            self.db.log_transaction(rec)
            if shot:
                self.db.log_error(
                    ErrorLogRecord(
                        session_id=self.session_id,
                        transaction_number=tx_data.transaction_number,
                        error_type=decision.action.value,
                        error_message=decision.reason,
                        screenshot_path=shot,
                    )
                )
            return rec

        # 6. Lock transaction & check duplicate protection (Rule 8)
        lock_res = self.verifier.begin_transaction(tx_data.transaction_number)
        if not lock_res.ok:
            self._log(
                f"Audit Paused Due to Error: {lock_res.message}",
                transaction_number=tx_data.transaction_number,
                step_name="VERIFY",
                status="WARNING",
            )
            self.request_pause(lock_res.message)
            self.callbacks.on_alert("Duplicate Transaction Protection", lock_res.message)
            return None

        # 7. Pre-action stability & button check
        target_btn = buttons[decision.target_button]
        pre_check = self.verifier.verify_before_action(
            tx_data.transaction_number, page_state.status, target_btn
        )
        if not pre_check.ok:
            self._log(
                f"Audit Paused Due to Error: {pre_check.message}",
                transaction_number=tx_data.transaction_number,
                step_name="VERIFY",
                status="WARNING",
            )
            self.request_pause(pre_check.message)
            return None

        if not self.verifier.can_click_action(decision.target_button):
            self._log("Action already clicked for current transaction.", transaction_number=tx_data.transaction_number)
            return None

        # 8. Click selected audit class button
        if not self._click_audit_button(decision.target_button):
            return self._record_failure(
                tx_data, plaza_name, avc_status, tc_status, fv_status,
                decision.target_button, "Audit Paused Due to Error: Failed to click audit action button",
                start_ts, start_mono,
            )

        self.verifier.record_action_clicked(decision.target_button)
        selected_msg = {
            "avc_class": "AVC Class Selected",
            "tc_class": "TC Class Selected",
            "fake_violation": "Fake Violation Clicked",
        }[decision.target_button]
        self._log(selected_msg, transaction_number=tx_data.transaction_number, step_name="ACTION")
        self.callbacks.on_transaction_updated(
            tx_data, buttons, decision, selected_msg, "PENDING"
        )
        time.sleep(self.settings.audit.wait_after_click_ms / 1000.0)

        # 9. Check and handle any popup triggered by the selection
        popup_type_str = ""
        popup_resp_str = ""
        popup_outcome = self.popup_handler.handle_if_present(
            self.client, use_ocr_fallback=self.settings.audit.enable_ocr_fallback
        )
        if popup_outcome is not None:
            popup_type_str = popup_outcome.popup_type.value
            popup_resp_str = popup_outcome.response_clicked

            if popup_outcome.popup_type == PopupType.POPUP_A_CASH:
                self._log("Cash Conversion Popup Detected", transaction_number=tx_data.transaction_number, step_name="POPUP")
                if popup_outcome.handled:
                    self._log(
                        f"Cash Conversion {popup_resp_str} Selected",
                        transaction_number=tx_data.transaction_number,
                        step_name="POPUP",
                    )
            elif popup_outcome.popup_type == PopupType.POPUP_B_FAKE_VIOLATION:
                self._log("Fake Violation Popup Detected", transaction_number=tx_data.transaction_number, step_name="POPUP")
                if popup_outcome.handled:
                    self._log(
                        f"Fake Violation {popup_resp_str} Selected",
                        transaction_number=tx_data.transaction_number,
                        step_name="POPUP",
                    )
            else:
                self._log(
                    f"Audit Paused Due to Error: {popup_outcome.notes}",
                    transaction_number=tx_data.transaction_number,
                    step_name="POPUP",
                    status="WARNING",
                )

            if popup_outcome.session_expired or popup_outcome.should_pause or popup_outcome.should_stop_transaction:
                shot = self._capture_debug_screenshot(f"popup_{tx_data.transaction_number}")
                self.request_pause(popup_outcome.notes)
                self.callbacks.on_alert("Popup Attention Required", popup_outcome.notes)
                rec = self._build_tx_record(
                    tx_data, plaza_name, avc_status, tc_status, fv_status,
                    action_selected=decision.target_button,
                    popup_type=popup_type_str,
                    popup_response=popup_resp_str,
                    audit_result="PAUSED",
                    error_description=popup_outcome.notes,
                    start_ts=start_ts,
                    duration_ms=(time.monotonic() - start_mono) * 1000.0,
                    dry_run=False,
                )
                self.db.log_transaction(rec)
                if shot:
                    self.db.log_error(
                        ErrorLogRecord(
                            session_id=self.session_id,
                            transaction_number=tx_data.transaction_number,
                            error_type=popup_type_str,
                            error_message=popup_outcome.notes,
                            screenshot_path=shot,
                        )
                    )
                return rec
        elif decision.target_button == "fake_violation":
            err_msg = "Audit Paused Due to Error: Expected Fake Violation confirmation popup did not appear."
            shot = self._capture_debug_screenshot(f"fv_nopopup_{tx_data.transaction_number}")
            self._log(err_msg, transaction_number=tx_data.transaction_number, step_name="POPUP", status="WARNING")
            self.request_pause(err_msg)
            self.callbacks.on_alert("Fake Violation Popup Missing", err_msg)
            return self._record_failure(
                tx_data, plaza_name, avc_status, tc_status, fv_status,
                decision.target_button, err_msg, start_ts, start_mono,
            )

        # 10. Determine whether Confirm is required (Rules 1, 2, 3)
        # Rule 1 & Rule 2: AVC Class and TC Class ALWAYS follow with Confirm.
        # Rule 3: Fake Violation YES is final; do NOT click Confirm unless explicitly configured.
        buttons_after = self.button_detector.detect_all_buttons(self.client)
        if decision.target_button in ("avc_class", "tc_class"):
            confirm_required = True
            # Wait briefly if Confirm takes a moment to enable after popup closes
            confirm_btn_after = buttons_after.get("confirm")
            if not (confirm_btn_after and confirm_btn_after.is_visible and confirm_btn_after.is_enabled):
                time.sleep(0.25)
                buttons_after = self.button_detector.detect_all_buttons(self.client)
                confirm_btn_after = buttons_after.get("confirm")
            if not (confirm_btn_after and confirm_btn_after.is_visible and confirm_btn_after.is_enabled):
                return self._record_failure(
                    tx_data, plaza_name, avc_status, tc_status, fv_status,
                    decision.target_button,
                    f"Audit Paused Due to Error: Confirm button not enabled after {decision.target_button}.",
                    start_ts, start_mono,
                    popup_type=popup_type_str, popup_response=popup_resp_str,
                )
        else:
            confirm_required = bool(self.settings.popup.fake_violation_requires_confirm)

        # 11. Assisted Mode Approval Gate before Confirm
        if confirm_required and active_mode == AutomationMode.ASSISTED and self.settings.safety.require_confirm_approval_in_assisted:
            self._log(
                "Awaiting Confirm Approval (Assisted Mode)",
                transaction_number=tx_data.transaction_number,
                step_name="ASSISTED_GATE",
            )
            self._approval_event.clear()
            self._approval_granted = False
            self._set_state(
                EngineState.AWAITING_CONFIRM_APPROVAL,
                f"Approve Confirm for Transaction {tx_data.transaction_number} ({decision.target_button})?",
            )
            self.callbacks.on_transaction_updated(
                tx_data, buttons_after, decision, "Awaiting Confirm Approval", "PENDING"
            )
            self.callbacks.on_approval_requested(tx_data, decision)

            while not self._approval_event.is_set() and not self._stop_event.is_set():
                time.sleep(0.15)

            if self._stop_event.is_set() or not self._approval_granted:
                self._log("Confirm rejected or paused by operator.", transaction_number=tx_data.transaction_number)
                self.request_pause("Confirm not approved by operator.")
                return None

            self._set_state(EngineState.RUNNING, "Operator approved Confirm")

        # 12. Click Confirm once (guarded) when required
        if confirm_required:
            can_confirm = self.verifier.can_click_confirm(tx_data.transaction_number)
            if not can_confirm.ok:
                self._log(
                    f"Audit Paused Due to Error: {can_confirm.message}",
                    transaction_number=tx_data.transaction_number,
                    status="WARNING",
                )
                self.request_pause(can_confirm.message)
                return None

            pre_confirm_tx = self.tx_reader.read(self.client, use_ocr_fallback=False)
            if pre_confirm_tx.transaction_number and pre_confirm_tx.transaction_number != tx_data.transaction_number:
                msg = (
                    f"Audit Paused Due to Error: Transaction changed from {tx_data.transaction_number} "
                    f"to {pre_confirm_tx.transaction_number} before Confirm."
                )
                self.request_pause(msg)
                return None

            self.verifier.mark_confirm_clicked(tx_data.transaction_number)
            if not self._click_audit_button("confirm"):
                return self._record_failure(
                    tx_data, plaza_name, avc_status, tc_status, fv_status,
                    decision.target_button, "Audit Paused Due to Error: Failed to click Confirm button",
                    start_ts, start_mono,
                    popup_type=popup_type_str, popup_response=popup_resp_str,
                )
            self._log(
                "Confirm Button Clicked",
                transaction_number=tx_data.transaction_number,
                step_name="CONFIRM",
            )
            self.callbacks.on_transaction_updated(
                tx_data, buttons_after, decision, "Confirm Button Clicked", "PENDING"
            )

            time.sleep(0.25)
            post_confirm_popup = self.popup_handler.handle_if_present(
                self.client, use_ocr_fallback=self.settings.audit.enable_ocr_fallback
            )
            if post_confirm_popup is not None and not post_confirm_popup.handled:
                self._log(
                    f"Audit Paused Due to Error: {post_confirm_popup.notes}",
                    transaction_number=tx_data.transaction_number,
                    step_name="POPUP",
                    status="ERROR",
                )
                self.request_pause(post_confirm_popup.notes)
                self.callbacks.on_alert("Post-Confirm Popup", post_confirm_popup.notes)
                return self._record_failure(
                    tx_data, plaza_name, avc_status, tc_status, fv_status,
                    decision.target_button, post_confirm_popup.notes,
                    start_ts, start_mono,
                    popup_type=post_confirm_popup.popup_type.value,
                )

        # 13. Post-Audit verification (Rules 3, 4, 7, 8, 9) - wait for automatic next transaction
        self._log(
            "Waiting for Next Transaction",
            transaction_number=tx_data.transaction_number,
            step_name="VERIFY",
        )
        self.callbacks.on_transaction_updated(
            tx_data, buttons_after, decision, "Waiting for Next Transaction", "PENDING"
        )
        ver = self.verifier.verify_post_confirm(
            self.client,
            self.page_detector,
            self.tx_reader,
            self.button_detector,
            expected_transaction_number=tx_data.transaction_number,
            previous_audited_count=tx_data.audited_transactions,
        )
        if not ver.ok:
            self._unverified_transaction = tx_data.transaction_number
            shot = self._capture_debug_screenshot(f"verify_fail_{tx_data.transaction_number}")
            self._log(
                f"Audit Paused Due to Error: {ver.message}",
                transaction_number=tx_data.transaction_number,
                step_name="VERIFY",
                status="WARNING",
            )
            self.request_pause(ver.message)
            self.callbacks.on_alert("Verification Uncertain", ver.message)
            rec = self._build_tx_record(
                tx_data, plaza_name, avc_status, tc_status, fv_status,
                action_selected=decision.target_button,
                popup_type=popup_type_str,
                popup_response=popup_resp_str,
                confirmation_status=ver.status.value,
                audit_result="PAUSED",
                error_description=ver.message,
                start_ts=start_ts,
                duration_ms=(time.monotonic() - start_mono) * 1000.0,
                dry_run=False,
            )
            self.db.log_transaction(rec)
            if shot:
                self.db.log_error(
                    ErrorLogRecord(
                        session_id=self.session_id,
                        transaction_number=tx_data.transaction_number,
                        error_type=ver.status.value,
                        error_message=ver.message,
                        screenshot_path=shot,
                    )
                )
            return rec

        self._unverified_transaction = None
        self._log("Audit Completed", transaction_number=tx_data.transaction_number, step_name="VERIFY")
        self._log(
            f"Next Transaction Loaded ({ver.new_transaction_number})",
            transaction_number=tx_data.transaction_number,
            step_name="VERIFY",
        )
        conf_status = "CONFIRMED_AND_VERIFIED" if confirm_required else "FAKE_VIOLATION_YES_VERIFIED"
        return self._record_success(
            tx_data, plaza_name, avc_status, tc_status, fv_status,
            decision.target_button, popup_type_str, popup_resp_str,
            conf_status, start_ts, start_mono, buttons_after, decision,
        )

    def _execute_dry_run_cycle(
        self,
        tx_data: TransactionData,
        buttons: dict[str, ButtonStatusResult],
        decision: AuditDecision,
        plaza_name: str,
        start_ts: str,
        start_mono: float,
    ) -> TransactionLogRecord | None:
        if tx_data.transaction_number in self._dry_run_seen:
            return None
        self._dry_run_seen.add(tx_data.transaction_number)

        msg = (
            f"[DRY RUN] Transaction {tx_data.transaction_number}: "
            f"Decision={decision.action.value} ({decision.reason})"
        )
        self._log(msg, transaction_number=tx_data.transaction_number, step_name="DRY_RUN")
        rec = self._build_tx_record(
            tx_data,
            plaza_name,
            buttons["avc_class"].state.value,
            buttons["tc_class"].state.value,
            buttons["fake_violation"].state.value,
            action_selected=f"DRY_RUN:{decision.action.value}",
            confirmation_status="SIMULATED",
            audit_result="SUCCESS" if not decision.requires_operator_review else "PAUSED",
            error_description="" if not decision.requires_operator_review else decision.reason,
            start_ts=start_ts,
            duration_ms=(time.monotonic() - start_mono) * 1000.0,
            dry_run=True,
        )
        self.db.log_transaction(rec)
        self._total_processed += 1
        if rec.audit_result == "SUCCESS":
            self._total_success += 1
        self.callbacks.on_transaction_updated(
            tx_data, buttons, decision, "Dry Run Simulation Complete", rec.audit_result
        )
        self.callbacks.on_summary_updated(
            self.db.get_summary_counts(self.session_id), tx_data.transaction_number
        )
        return rec

    def _handle_non_ready_page(self, page_state: PageState) -> None:
        if page_state.status == PageStatus.PAGE_LOADING:
            self._log("Page loading...", step_name="PAGE")
            return None

        if page_state.status == PageStatus.NETWORK_DISCONNECTED:
            self._log(page_state.message, step_name="NETWORK", status="ERROR")
            self.request_pause(page_state.message)
            self.callbacks.on_alert("Network Disconnected", page_state.message)
            return None

        if page_state.status in (PageStatus.SESSION_EXPIRED, PageStatus.LOGIN_REQUIRED):
            self._log(page_state.message, step_name="AUTH", status="WARNING")
            self.request_pause(page_state.message)
            self.callbacks.on_alert("Manual Login Required", page_state.message)
            return None

        if page_state.status in (PageStatus.UNEXPECTED_SCREEN, PageStatus.NAVIGATION_FAILED, PageStatus.DISCONNECTED):
            if self.settings.safety.pause_on_unexpected_screen:
                self._log(page_state.message, step_name="PAGE", status="WARNING")
                self.request_pause(page_state.message)
                self.callbacks.on_alert("Unexpected Screen", page_state.message)
            return None
        return None

    def _click_audit_button(self, button_name: str) -> bool:
        if not self.client.is_connected:
            return False
        page = self.client.page
        for sel in self.selectors.audit_buttons.get(button_name, []):
            try:
                loc = page.locator(sel)
                if loc.count() > 0 and loc.first.is_visible() and loc.first.is_enabled():
                    loc.first.click()
                    return True
            except Exception:
                continue
        return False

    def _record_success(
        self,
        tx_data: TransactionData,
        plaza_name: str,
        avc_status: str,
        tc_status: str,
        fv_status: str,
        action_selected: str,
        popup_type: str,
        popup_response: str,
        confirmation_status: str,
        start_ts: str,
        start_mono: float,
        buttons: dict[str, ButtonStatusResult],
        decision: AuditDecision,
    ) -> TransactionLogRecord:
        self._consecutive_failures = 0
        self._total_processed += 1
        self._total_success += 1
        rec = self._build_tx_record(
            tx_data, plaza_name, avc_status, tc_status, fv_status,
            action_selected=action_selected,
            popup_type=popup_type,
            popup_response=popup_response,
            confirmation_status=confirmation_status,
            audit_result="SUCCESS",
            start_ts=start_ts,
            duration_ms=(time.monotonic() - start_mono) * 1000.0,
            dry_run=False,
        )
        self.db.log_transaction(rec)
        self.callbacks.on_transaction_updated(tx_data, buttons, decision, "Verified Success", "SUCCESS")
        self.callbacks.on_summary_updated(
            self.db.get_summary_counts(self.session_id), tx_data.transaction_number
        )
        return rec

    def _record_failure(
        self,
        tx_data: TransactionData,
        plaza_name: str,
        avc_status: str,
        tc_status: str,
        fv_status: str,
        action_selected: str,
        error_msg: str,
        start_ts: str,
        start_mono: float,
        *,
        popup_type: str = "",
        popup_response: str = "",
    ) -> TransactionLogRecord:
        self._consecutive_failures += 1
        self._total_processed += 1
        self._total_failed += 1
        shot = self._capture_debug_screenshot(f"err_{tx_data.transaction_number}")
        self._log(error_msg, transaction_number=tx_data.transaction_number, step_name="ERROR", status="ERROR")
        rec = self._build_tx_record(
            tx_data, plaza_name, avc_status, tc_status, fv_status,
            action_selected=action_selected,
            popup_type=popup_type,
            popup_response=popup_response,
            confirmation_status="FAILED",
            audit_result="FAILED",
            error_description=error_msg,
            start_ts=start_ts,
            duration_ms=(time.monotonic() - start_mono) * 1000.0,
            dry_run=False,
        )
        self.db.log_transaction(rec)
        self.db.log_error(
            ErrorLogRecord(
                session_id=self.session_id,
                transaction_number=tx_data.transaction_number,
                error_type="AUDIT_FAILURE",
                error_message=error_msg,
                screenshot_path=shot,
            )
        )
        self.callbacks.on_summary_updated(
            self.db.get_summary_counts(self.session_id), tx_data.transaction_number
        )
        return rec

    def _build_tx_record(
        self,
        tx_data: TransactionData,
        plaza_name: str,
        avc_status: str,
        tc_status: str,
        fv_status: str,
        *,
        action_selected: str = "",
        popup_type: str = "",
        popup_response: str = "",
        confirmation_status: str = "",
        audit_result: str = "PENDING",
        error_description: str = "",
        start_ts: str = "",
        duration_ms: float = 0.0,
        dry_run: bool = False,
    ) -> TransactionLogRecord:
        return TransactionLogRecord(
            session_id=self.session_id,
            transaction_number=tx_data.transaction_number,
            plaza_name=plaza_name,
            vehicle_number=tx_data.vehicle_number,
            transaction_date=tx_data.transaction_datetime,
            vehicle_class=tx_data.vehicle_class,
            amount=tx_data.amount,
            lane_number=tx_data.lane_number,
            shift=tx_data.shift,
            payment_method=tx_data.payment_method,
            transaction_mode=tx_data.transaction_mode,
            avc_class_value=tx_data.avc_class,
            avc_status=avc_status,
            tc_status=tc_status,
            fake_violation_status=fv_status,
            action_selected=action_selected,
            popup_type=popup_type,
            popup_response=popup_response,
            confirmation_status=confirmation_status,
            audit_result=audit_result,
            start_timestamp=start_ts or utc_now_iso(),
            completion_timestamp=utc_now_iso(),
            processing_duration_ms=duration_ms,
            error_description=error_description,
            dry_run=dry_run,
        )
