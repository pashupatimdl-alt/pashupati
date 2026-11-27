"""Safe popup handling engine for TollXpert modals and native dialogs."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from browser.playwright_client import PlaywrightClient
from config.selectors import SelectorConfig
from config.settings import PopupSettings
from detection.popup_detector import DetectedPopup, PopupDetector, PopupType


@dataclass
class PopupActionOutcome:
    """Result of evaluating and responding to a TollXpert popup."""

    handled: bool
    should_pause: bool
    should_stop_transaction: bool
    session_expired: bool
    popup_type: PopupType
    popup_message: str = ""
    response_clicked: str = ""
    notes: str = ""


class PopupHandler:
    """Applies strict safety rules to recognized and unknown TollXpert popups."""

    def __init__(
        self,
        detector: PopupDetector,
        selectors: SelectorConfig,
        popup_settings: PopupSettings,
    ) -> None:
        self.detector = detector
        self.selectors = selectors
        self.popup_settings = popup_settings

    def handle_if_present(
        self,
        client: PlaywrightClient,
        *,
        use_ocr_fallback: bool = True,
        close_timeout_ms: int = 4000,
    ) -> PopupActionOutcome | None:
        """Detect and safely handle any active popup; returns None if no popup is visible."""
        detected = self.detector.detect_active_popup(
            client, use_ocr_fallback=use_ocr_fallback
        )
        if not detected.is_present:
            return None
        return self.handle_detected_popup(
            client, detected, close_timeout_ms=close_timeout_ms
        )

    def handle_detected_popup(
        self,
        client: PlaywrightClient,
        popup: DetectedPopup,
        *,
        close_timeout_ms: int = 4000,
    ) -> PopupActionOutcome:
        """Process a verified DetectedPopup according to configured safety policy."""
        ptype = popup.popup_type

        if ptype == PopupType.POPUP_A_CASH:
            desired = self.popup_settings.cash_popup_response.strip().upper() or "NO"
            ok, detail = self._click_popup_response(client, popup, desired, close_timeout_ms)
            return PopupActionOutcome(
                handled=ok,
                should_pause=not ok,
                should_stop_transaction=not ok,
                session_expired=False,
                popup_type=ptype,
                popup_message=popup.message,
                response_clicked=desired if ok else "",
                notes=detail,
            )

        if ptype == PopupType.POPUP_B_FAKE_VIOLATION:
            desired = self.popup_settings.fake_violation_response.strip().upper() or "YES"
            ok, detail = self._click_popup_response(client, popup, desired, close_timeout_ms)
            return PopupActionOutcome(
                handled=ok,
                should_pause=not ok,
                should_stop_transaction=not ok,
                session_expired=False,
                popup_type=ptype,
                popup_message=popup.message,
                response_clicked=desired if ok else "",
                notes=detail,
            )

        if ptype == PopupType.POPUP_E_SESSION_EXPIRED:
            return PopupActionOutcome(
                handled=False,
                should_pause=True,
                should_stop_transaction=True,
                session_expired=True,
                popup_type=ptype,
                popup_message=popup.message,
                notes="Session expired popup detected. Operator must log in manually.",
            )

        if ptype == PopupType.POPUP_D_ERROR:
            return PopupActionOutcome(
                handled=False,
                should_pause=True,
                should_stop_transaction=True,
                session_expired=False,
                popup_type=ptype,
                popup_message=popup.message,
                notes=f"Error popup detected: {popup.message}",
            )

        # POPUP_C_UNKNOWN -> never guess YES/NO
        return PopupActionOutcome(
            handled=False,
            should_pause=True,
            should_stop_transaction=True,
            session_expired=False,
            popup_type=PopupType.POPUP_C_UNKNOWN,
            popup_message=popup.message,
            notes=f"Unknown popup detected; pausing automation safely: '{popup.message}'",
        )

    def _click_popup_response(
        self,
        client: PlaywrightClient,
        popup: DetectedPopup,
        desired: str,
        close_timeout_ms: int,
    ) -> tuple[bool, str]:
        if popup.source == "native_dialog":
            accept = desired in ("YES", "OK")
            return client.respond_native_dialog(accept=accept)

        if not client.is_connected:
            return False, "Browser disconnected before clicking popup response."

        page = client.page
        if desired == "NO":
            btn_selectors = self.selectors.popup_no_selectors
        elif desired == "YES":
            btn_selectors = self.selectors.popup_yes_selectors
        else:
            btn_selectors = self.selectors.popup_ok_selectors

        container_loc: Any = (
            page.locator(popup.container_selector).first
            if popup.container_selector
            else page
        )

        clicked = False
        for sel in btn_selectors:
            try:
                btn = container_loc.locator(sel)
                if btn.count() > 0 and btn.first.is_visible() and btn.first.is_enabled():
                    btn.first.click()
                    clicked = True
                    break
            except Exception:
                continue

        if not clicked:
            return False, f"Could not find visible '{desired}' button inside verified popup."

        # Wait for popup to close cleanly
        deadline = time.monotonic() + (close_timeout_ms / 1000.0)
        while time.monotonic() < deadline:
            still_open = self.detector.detect_active_popup(client, use_ocr_fallback=False)
            if not still_open.is_present:
                return True, f"Clicked {desired} and verified popup closed."
            time.sleep(0.15)

        return False, f"Clicked {desired}, but popup remained open after {close_timeout_ms}ms."
