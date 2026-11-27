"""Transaction context lock, post-action verification, and duplicate idempotency guard."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from browser.page_detector import PageDetector, PageStatus
from browser.playwright_client import PlaywrightClient
from config.settings import AuditSettings, SafetySettings
from database.db_manager import DatabaseManager
from detection.button_detector import ButtonDetector, ButtonState, ButtonStatusResult
from detection.transaction_reader import TransactionData, TransactionReader


class VerificationStatus(str, Enum):
    """Outcomes for pre-action and post-Confirm verification checks."""

    OK = "OK"
    VERIFIED_ADVANCED = "VERIFIED_ADVANCED"
    DUPLICATE_TRANSACTION = "DUPLICATE_TRANSACTION"
    TRANSACTION_CHANGED_UNEXPECTEDLY = "TRANSACTION_CHANGED_UNEXPECTEDLY"
    SELECTION_NOT_APPLIED = "SELECTION_NOT_APPLIED"
    CONFIRM_ALREADY_SENT = "CONFIRM_ALREADY_SENT"
    UNCERTAIN_SAME_TRANSACTION = "UNCERTAIN_SAME_TRANSACTION"
    PAGE_UNSTABLE = "PAGE_UNSTABLE"
    ERROR_DETECTED = "ERROR_DETECTED"


@dataclass
class VerificationOutcome:
    """Result of a verification step."""

    status: VerificationStatus
    ok: bool
    message: str
    transaction_number: str = ""
    new_transaction_number: str = ""


@dataclass
class ProcessingContext:
    """Mutable per-transaction lock preventing repeated clicks and double Confirms."""

    transaction_number: str
    started_at_monotonic: float = field(default_factory=time.monotonic)
    action_selected: str = ""
    selection_clicked: bool = False
    confirm_clicked: bool = False
    popup_type: str = ""
    popup_response: str = ""


class TransactionVerifier:
    """Guards every audit step with transaction identity verification and idempotency."""

    def __init__(
        self,
        db: DatabaseManager,
        audit_settings: AuditSettings,
        safety_settings: SafetySettings,
    ) -> None:
        self.db = db
        self.audit_settings = audit_settings
        self.safety_settings = safety_settings
        self._confirmed_in_memory: set[str] = set()
        self._active_context: Optional[ProcessingContext] = None

    @property
    def active_context(self) -> Optional[ProcessingContext]:
        return self._active_context

    def begin_transaction(self, transaction_number: str) -> VerificationOutcome:
        """Start processing context after verifying transaction ID and duplicate protection."""
        trxn = (transaction_number or "").strip()
        if not trxn:
            return VerificationOutcome(
                status=VerificationStatus.PAGE_UNSTABLE,
                ok=False,
                message="Transaction number is empty; cannot lock transaction context.",
            )

        if self.safety_settings.pause_on_duplicate_transaction:
            if trxn in self._confirmed_in_memory or self.db.is_transaction_already_processed(trxn):
                return VerificationOutcome(
                    status=VerificationStatus.DUPLICATE_TRANSACTION,
                    ok=False,
                    transaction_number=trxn,
                    message=(
                        f"Duplicate protection triggered: Transaction {trxn} was already "
                        "audited and verified. Pausing safely."
                    ),
                )

        self._active_context = ProcessingContext(transaction_number=trxn)
        return VerificationOutcome(
            status=VerificationStatus.OK,
            ok=True,
            transaction_number=trxn,
            message=f"Locked processing context for transaction {trxn}.",
        )

    def verify_before_action(
        self,
        current_trxn: str,
        page_status: PageStatus,
        target_button: ButtonStatusResult | None = None,
    ) -> VerificationOutcome:
        """Verify page stability, matching transaction ID, and button readiness before clicking."""
        if page_status != PageStatus.AUDIT_PAGE_READY:
            return VerificationOutcome(
                status=VerificationStatus.PAGE_UNSTABLE,
                ok=False,
                transaction_number=current_trxn,
                message=f"Page is not ready ({page_status.value}).",
            )

        if not self._active_context:
            return VerificationOutcome(
                status=VerificationStatus.PAGE_UNSTABLE,
                ok=False,
                transaction_number=current_trxn,
                message="No active transaction context locked.",
            )

        if current_trxn.strip() != self._active_context.transaction_number:
            return VerificationOutcome(
                status=VerificationStatus.TRANSACTION_CHANGED_UNEXPECTEDLY,
                ok=False,
                transaction_number=self._active_context.transaction_number,
                new_transaction_number=current_trxn,
                message=(
                    f"Transaction changed unexpectedly from {self._active_context.transaction_number} "
                    f"to {current_trxn} before action."
                ),
            )

        if target_button is not None:
            if not target_button.is_actionable_green:
                return VerificationOutcome(
                    status=VerificationStatus.SELECTION_NOT_APPLIED,
                    ok=False,
                    transaction_number=current_trxn,
                    message=f"Target button '{target_button.name}' is no longer actionable green ({target_button.state.value}).",
                )
            if target_button.confidence < self.audit_settings.detection_confidence_threshold:
                return VerificationOutcome(
                    status=VerificationStatus.SELECTION_NOT_APPLIED,
                    ok=False,
                    transaction_number=current_trxn,
                    message=f"Button '{target_button.name}' confidence {target_button.confidence:.2f} below threshold.",
                )

        return VerificationOutcome(
            status=VerificationStatus.OK,
            ok=True,
            transaction_number=current_trxn,
            message="Pre-action checks passed.",
        )

    def can_click_action(self, action_name: str) -> bool:
        """Ensure the same audit action button is not clicked repeatedly for one transaction."""
        if not self._active_context:
            return False
        return not self._active_context.selection_clicked

    def record_action_clicked(self, action_name: str) -> None:
        if self._active_context:
            self._active_context.action_selected = action_name
            self._active_context.selection_clicked = True

    def can_click_confirm(self, transaction_number: str) -> VerificationOutcome:
        """Guarantee Confirm is never clicked twice for the same transaction."""
        trxn = transaction_number.strip()
        if not self._active_context or self._active_context.transaction_number != trxn:
            return VerificationOutcome(
                status=VerificationStatus.TRANSACTION_CHANGED_UNEXPECTEDLY,
                ok=False,
                transaction_number=trxn,
                message="Transaction context mismatch before Confirm.",
            )
        if self._active_context.confirm_clicked or trxn in self._confirmed_in_memory:
            return VerificationOutcome(
                status=VerificationStatus.CONFIRM_ALREADY_SENT,
                ok=False,
                transaction_number=trxn,
                message=f"Confirm already sent for transaction {trxn}. Refusing duplicate Confirm click.",
            )
        return VerificationOutcome(
            status=VerificationStatus.OK,
            ok=True,
            transaction_number=trxn,
            message="Confirm click permitted.",
        )

    def mark_confirm_clicked(self, transaction_number: str) -> None:
        if self._active_context and self._active_context.transaction_number == transaction_number:
            self._active_context.confirm_clicked = True
        self._confirmed_in_memory.add(transaction_number)

    def verify_selection_applied(
        self,
        action_name: str,
        buttons_after: dict[str, ButtonStatusResult],
        *,
        allow_confirm_green: bool = True,
    ) -> VerificationOutcome:
        """Verify that clicking AVC/TC/Fake Violation actually updated button/selection state."""
        trxn = self._active_context.transaction_number if self._active_context else ""
        btn = buttons_after.get(action_name)
        confirm_btn = buttons_after.get("confirm")

        selected_ok = bool(btn and (btn.is_selected or btn.state == ButtonState.SELECTED))
        confirm_ready = bool(
            allow_confirm_green
            and confirm_btn
            and confirm_btn.is_visible
            and confirm_btn.is_enabled
        )

        if selected_ok or confirm_ready:
            return VerificationOutcome(
                status=VerificationStatus.OK,
                ok=True,
                transaction_number=trxn,
                message=f"Verified '{action_name}' selection applied.",
            )

        return VerificationOutcome(
            status=VerificationStatus.SELECTION_NOT_APPLIED,
            ok=False,
            transaction_number=trxn,
            message=f"Could not verify that '{action_name}' selection was applied.",
        )

    def verify_post_confirm(
        self,
        client: PlaywrightClient,
        page_detector: PageDetector,
        tx_reader: TransactionReader,
        button_detector: ButtonDetector,
        *,
        expected_transaction_number: str,
        previous_audited_count: str = "",
    ) -> VerificationOutcome:
        """Poll after Confirm until the transaction advances or uncertainty/error is detected."""
        timeout_sec = max(1.0, self.audit_settings.transaction_verification_timeout_ms / 1000.0)
        deadline = time.monotonic() + timeout_sec

        while time.monotonic() < deadline:
            page_state = page_detector.detect()
            if page_state.status in (
                PageStatus.NETWORK_DISCONNECTED,
                PageStatus.SESSION_EXPIRED,
                PageStatus.NAVIGATION_FAILED,
            ):
                return VerificationOutcome(
                    status=VerificationStatus.PAGE_UNSTABLE,
                    ok=False,
                    transaction_number=expected_transaction_number,
                    message=page_state.message,
                )

            data: TransactionData = tx_reader.read(
                client, use_ocr_fallback=self.audit_settings.enable_ocr_fallback
            )
            current_no = data.transaction_number.strip()
            if current_no and current_no != expected_transaction_number:
                return VerificationOutcome(
                    status=VerificationStatus.VERIFIED_ADVANCED,
                    ok=True,
                    transaction_number=expected_transaction_number,
                    new_transaction_number=current_no,
                    message=f"Transaction advanced from {expected_transaction_number} to {current_no}.",
                )

            # Check if audited counter incremented and confirm button disabled
            if (
                previous_audited_count
                and data.audited_transactions
                and data.audited_transactions != previous_audited_count
            ):
                buttons = button_detector.detect_all_buttons(client)
                confirm_btn = buttons.get("confirm")
                if confirm_btn and (not confirm_btn.is_enabled or confirm_btn.state == ButtonState.GREY):
                    return VerificationOutcome(
                        status=VerificationStatus.VERIFIED_ADVANCED,
                        ok=True,
                        transaction_number=expected_transaction_number,
                        new_transaction_number=current_no,
                        message=(
                            f"Audited counter advanced ({previous_audited_count} -> "
                            f"{data.audited_transactions}) and Confirm disabled."
                        ),
                    )

            time.sleep(0.25)

        # Same transaction number remained after timeout
        return VerificationOutcome(
            status=VerificationStatus.UNCERTAIN_SAME_TRANSACTION,
            ok=False,
            transaction_number=expected_transaction_number,
            new_transaction_number=expected_transaction_number,
            message=(
                f"Transaction {expected_transaction_number} did not advance after Confirm. "
                "Refusing to re-click Confirm automatically; pausing for operator verification."
            ),
        )
