"""Dedicated Popup Detection Engine for TollXpert modals and native browser dialogs."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import numpy as np

from browser.playwright_client import PlaywrightClient
from config.selectors import SelectorConfig
from config.settings import PopupSettings
from .color_detector import ColorDetector
from .ocr_engine import OcrEngine


class PopupType(str, Enum):
    """Supported TollXpert popup classifications."""

    NONE = "NONE"
    POPUP_A_CASH = "POPUP_A_CASH"
    POPUP_B_FAKE_VIOLATION = "POPUP_B_FAKE_VIOLATION"
    POPUP_C_UNKNOWN = "POPUP_C_UNKNOWN"
    POPUP_D_ERROR = "POPUP_D_ERROR"
    POPUP_E_SESSION_EXPIRED = "POPUP_E_SESSION_EXPIRED"


@dataclass
class DetectedPopup:
    """Structured result of popup inspection."""

    popup_type: PopupType
    message: str = ""
    source: str = ""  # "dom" | "native_dialog" | "ocr"
    available_buttons: list[str] = field(default_factory=list)
    container_selector: str = ""

    @property
    def is_present(self) -> bool:
        return self.popup_type != PopupType.NONE


class PopupDetector:
    """Identifies active TollXpert popups using DOM text first, then native dialog, then OCR."""

    ERROR_KEYWORDS = (
        "error",
        "failed",
        "unable to",
        "invalid",
        "exception",
        "cannot process",
        "database error",
        "server error",
    )
    SESSION_KEYWORDS = (
        "session expired",
        "session has expired",
        "session timed out",
        "login again",
        "log in again",
        "unauthorized",
    )

    def __init__(
        self,
        selectors: SelectorConfig,
        popup_settings: PopupSettings,
        ocr_engine: OcrEngine | None = None,
    ) -> None:
        self.selectors = selectors
        self.popup_settings = popup_settings
        self.ocr_engine = ocr_engine

    def classify_message(self, message: str) -> PopupType:
        """Classify popup text into one of the five TollXpert popup categories."""
        normalized = " ".join((message or "").lower().split())
        if not normalized:
            return PopupType.POPUP_C_UNKNOWN

        # POPUP E: Session expired
        for kw in self.SESSION_KEYWORDS:
            if kw in normalized:
                return PopupType.POPUP_E_SESSION_EXPIRED

        # POPUP A: Cash conversion prompt
        expected_cash = " ".join(self.popup_settings.cash_popup_text.lower().split())
        if expected_cash in normalized or (
            "convert" in normalized and "cash transaction" in normalized
        ):
            return PopupType.POPUP_A_CASH

        # POPUP D: Error alert (checked before confirmation patterns so error text is never auto-accepted)
        for kw in self.ERROR_KEYWORDS:
            if kw in normalized:
                return PopupType.POPUP_D_ERROR

        # POPUP B: Fake Violation confirmation
        for pat in self.popup_settings.fake_violation_popup_patterns:
            clean_pat = " ".join(pat.lower().split())
            if clean_pat and clean_pat in normalized:
                return PopupType.POPUP_B_FAKE_VIOLATION

        # POPUP C: Anything unrecognized
        return PopupType.POPUP_C_UNKNOWN

    def detect_active_popup(
        self,
        client: PlaywrightClient,
        *,
        use_ocr_fallback: bool = True,
    ) -> DetectedPopup:
        """Inspect browser for active native dialog, DOM modal, or OCR popup."""
        if not client.is_connected:
            return DetectedPopup(popup_type=PopupType.NONE)

        # 1. Check pending native JS alert/confirm/prompt
        native_dlg = client.get_pending_native_dialog()
        if native_dlg is not None:
            ptype = self.classify_message(native_dlg.message)
            buttons = ["YES", "NO"] if native_dlg.dialog_type in ("confirm", "prompt") else ["OK"]
            return DetectedPopup(
                popup_type=ptype,
                message=native_dlg.message,
                source="native_dialog",
                available_buttons=buttons,
            )

        # 2. Check visible DOM modal containers
        page = client.page
        for container_sel in self.selectors.popup_containers:
            try:
                loc = page.locator(container_sel)
                if loc.count() == 0 or not loc.first.is_visible():
                    continue
                container = loc.first
                msg_text = self._read_dom_modal_message(container)
                buttons = self._read_dom_modal_buttons(container)
                if not msg_text and use_ocr_fallback and self.ocr_engine and self.ocr_engine.is_available:
                    png = container.screenshot(type="png")
                    msg_text = self.ocr_engine.extract_text_from_png(png)
                ptype = self.classify_message(msg_text)
                return DetectedPopup(
                    popup_type=ptype,
                    message=msg_text,
                    source="dom",
                    available_buttons=buttons,
                    container_selector=container_sel,
                )
            except Exception:
                continue

        # 3. Optional OCR fallback on center region if modal uses non-standard markup
        if use_ocr_fallback and self.ocr_engine and self.ocr_engine.is_available:
            png = client.capture_screenshot_bytes()
            if png:
                bgr = ColorDetector.decode_png(png)
                h, w = bgr.shape[:2]
                center_crop = bgr[int(h * 0.25) : int(h * 0.75), int(w * 0.25) : int(w * 0.75)]
                ocr_text = self.ocr_engine.extract_text(center_crop)
                if ocr_text:
                    low = ocr_text.lower()
                    if (
                        "convert into cash" in low
                        or "fake violation" in low
                        or "session expired" in low
                    ):
                        return DetectedPopup(
                            popup_type=self.classify_message(ocr_text),
                            message=ocr_text,
                            source="ocr",
                            available_buttons=[],
                        )

        return DetectedPopup(popup_type=PopupType.NONE)

    def _read_dom_modal_message(self, container: Any) -> str:
        for msg_sel in self.selectors.popup_message_selectors:
            try:
                sub = container.locator(msg_sel)
                if sub.count() > 0:
                    txt = (sub.first.inner_text() or "").strip()
                    if txt:
                        return txt
            except Exception:
                continue
        try:
            return (container.inner_text() or "").strip()
        except Exception:
            return ""

    @staticmethod
    def _read_dom_modal_buttons(container: Any) -> list[str]:
        try:
            btns = container.locator("button, input[type='button'], input[type='submit'], a.btn")
            count = btns.count()
            labels: list[str] = []
            for idx in range(min(count, 10)):
                el = btns.nth(idx)
                if el.is_visible():
                    txt = (el.inner_text() or el.get_attribute("value") or "").strip()
                    if txt:
                        labels.append(txt)
            return labels
        except Exception:
            return []
