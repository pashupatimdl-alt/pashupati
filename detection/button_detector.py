"""Unified button state detector combining Playwright DOM state and OpenCV HSV color verification."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Mapping

import numpy as np

from browser.playwright_client import PlaywrightClient
from config.selectors import SelectorConfig
from config.settings import AuditSettings
from .color_detector import ColorDetector, DetectedColor


class ButtonState(str, Enum):
    """Comprehensive button state recognized across DOM and CV."""

    GREEN = "GREEN"
    GREY = "GREY"
    ORANGE = "ORANGE"
    RED = "RED"
    DISABLED = "DISABLED"
    SELECTED = "SELECTED"
    UNAVAILABLE = "UNAVAILABLE"


@dataclass
class ButtonStatusResult:
    """Detection outcome for a single audit control button."""

    name: str
    state: ButtonState
    detected_color: DetectedColor
    is_enabled: bool
    is_selected: bool
    is_visible: bool
    confidence: float
    source: str
    selector_used: str = ""
    bbox: tuple[int, int, int, int] | None = None
    notes: str = ""

    @property
    def is_actionable_green(self) -> bool:
        return (
            self.state == ButtonState.GREEN
            and self.is_enabled
            and self.is_visible
            and self.detected_color == DetectedColor.GREEN
        )


class ButtonDetector:
    """Detects TollXpert audit button states via DOM + CSS + OpenCV HSV verification."""

    TARGET_BUTTONS = (
        "avc_class",
        "tc_class",
        "fake_violation",
        "confirm",
        "previous",
        "next",
        "conv_ex_dr_mf",
    )

    def __init__(
        self,
        selectors: SelectorConfig,
        audit_settings: AuditSettings,
        color_detector: ColorDetector | None = None,
    ) -> None:
        self.selectors = selectors
        self.audit_settings = audit_settings
        self.color_detector = color_detector or ColorDetector(audit_settings.hsv_ranges)

    def detect_all_buttons(
        self,
        client: PlaywrightClient | None,
        screenshot_bgr: np.ndarray | None = None,
    ) -> dict[str, ButtonStatusResult]:
        """Inspect all configured audit control buttons."""
        results: dict[str, ButtonStatusResult] = {}

        if screenshot_bgr is None and client and client.is_connected:
            png = client.capture_screenshot_bytes()
            if png:
                screenshot_bgr = self.color_detector.decode_png(png)

        for name in self.TARGET_BUTTONS:
            results[name] = self.detect_button(name, client=client, screenshot_bgr=screenshot_bgr)
        return results

    def detect_button(
        self,
        button_name: str,
        *,
        client: PlaywrightClient | None = None,
        screenshot_bgr: np.ndarray | None = None,
    ) -> ButtonStatusResult:
        """Detect state of one button, preferring HTML state + CSS and verifying with OpenCV."""
        dom_info = self._inspect_dom_button(button_name, client) if (client and client.is_connected) else None
        calibrated_region = self.audit_settings.calibrated_regions.get(button_name)

        cv_classification = None
        cv_bbox: tuple[int, int, int, int] | None = None

        if screenshot_bgr is not None:
            if dom_info and dom_info.get("bbox"):
                bx, by, bw, bh = dom_info["bbox"]
                ih, iw = screenshot_bgr.shape[:2]
                # Map CSS viewport coordinates to screenshot image coordinates (handles DPI/zoom)
                vw, vh = dom_info.get("viewport", (iw, ih))
                scale_x = iw / max(1, vw)
                scale_y = ih / max(1, vh)
                sx = max(0, min(iw - 1, int(bx * scale_x)))
                sy = max(0, min(ih - 1, int(by * scale_y)))
                sw = max(1, min(iw - sx, int(bw * scale_x)))
                sh = max(1, min(ih - sy, int(bh * scale_y)))
                if sw >= 4 and sh >= 4:
                    crop = screenshot_bgr[sy : sy + sh, sx : sx + sw]
                    cv_classification = self.color_detector.classify_bgr_region(crop)
                    cv_bbox = (sx, sy, sw, sh)
            elif calibrated_region:
                crop, cv_bbox = self.color_detector.crop_normalized_region(
                    screenshot_bgr, calibrated_region
                )
                if crop is not None:
                    cv_classification = self.color_detector.classify_bgr_region(crop)

        # Combine DOM + CV findings
        if dom_info:
            return self._merge_dom_and_cv(button_name, dom_info, cv_classification, cv_bbox)

        if cv_classification is not None:
            state = self._color_to_button_state(cv_classification.color)
            is_enabled = state == ButtonState.GREEN or state == ButtonState.ORANGE
            return ButtonStatusResult(
                name=button_name,
                state=state,
                detected_color=cv_classification.color,
                is_enabled=is_enabled,
                is_selected=False,
                is_visible=True,
                confidence=cv_classification.confidence,
                source="cv_calibrated",
                bbox=cv_bbox,
                notes="Detected from calibrated screenshot region (DOM locator unavailable).",
            )

        return ButtonStatusResult(
            name=button_name,
            state=ButtonState.UNAVAILABLE,
            detected_color=DetectedColor.UNKNOWN,
            is_enabled=False,
            is_selected=False,
            is_visible=False,
            confidence=0.0,
            source="none",
            notes="Button not found in DOM and no calibrated CV region available.",
        )

    def _inspect_dom_button(
        self, button_name: str, client: PlaywrightClient
    ) -> dict[str, Any] | None:
        page = client.page
        if page is None:
            return None
        candidates = self.selectors.audit_buttons.get(button_name, [])
        for sel in candidates:
            try:
                loc = page.locator(sel)
                if loc.count() == 0:
                    continue
                el = loc.first
                info = el.evaluate(
                    """(node) => {
                        const rect = node.getBoundingClientRect();
                        const style = window.getComputedStyle(node);
                        const classes = (node.className || '').toString().toLowerCase();
                        const ariaDisabled = node.getAttribute('aria-disabled') === 'true';
                        const ariaPressed = node.getAttribute('aria-pressed') === 'true';
                        const dataSelected = node.getAttribute('data-selected') === 'true';
                        const dataState = (node.getAttribute('data-state') || '').toLowerCase();
                        return {
                            visible: rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none',
                            disabled: !!node.disabled || ariaDisabled || classes.includes('disabled') || classes.includes('btn-disabled') || parseFloat(style.opacity || '1') < 0.45,
                            selected: ariaPressed || dataSelected || classes.includes('selected') || classes.includes('active-selection') || dataState === 'selected',
                            classes: classes,
                            dataState: dataState,
                            backgroundColor: style.backgroundColor || '',
                            borderColor: style.borderColor || '',
                            bbox: [Math.round(rect.x), Math.round(rect.y), Math.round(rect.width), Math.round(rect.height)],
                            viewport: [window.innerWidth || 1366, window.innerHeight || 768]
                        };
                    }"""
                )
                info["selector"] = sel
                return info
            except Exception:
                continue
        return None

    def _merge_dom_and_cv(
        self,
        button_name: str,
        dom_info: dict[str, Any],
        cv_classification: Any,
        cv_bbox: tuple[int, int, int, int] | None,
    ) -> ButtonStatusResult:
        visible = bool(dom_info.get("visible", False))
        disabled = bool(dom_info.get("disabled", False))
        selected = bool(dom_info.get("selected", False))
        classes = dom_info.get("classes", "")
        data_state = dom_info.get("dataState", "")
        bg_css = dom_info.get("backgroundColor", "")

        if not visible:
            return ButtonStatusResult(
                name=button_name,
                state=ButtonState.UNAVAILABLE,
                detected_color=DetectedColor.UNKNOWN,
                is_enabled=False,
                is_selected=selected,
                is_visible=False,
                confidence=0.95,
                source="dom",
                selector_used=dom_info.get("selector", ""),
                notes="DOM element exists but is hidden.",
            )

        css_class = self.color_detector.classify_css_color(bg_css)

        # Resolve color using CSS + CV + class hints
        detected_color = css_class.color
        color_conf = css_class.confidence
        source = "dom"

        if cv_classification is not None:
            source = "dom+cv"
            if css_class.color == cv_classification.color and css_class.color != DetectedColor.UNKNOWN:
                color_conf = min(1.0, (css_class.confidence + cv_classification.confidence) / 2.0 + 0.05)
            elif css_class.color == DetectedColor.UNKNOWN:
                detected_color = cv_classification.color
                color_conf = cv_classification.confidence
            elif cv_classification.color != DetectedColor.UNKNOWN and cv_classification.confidence > 0.75:
                # Disagreement between CSS background (e.g. gradient/image) and actual rendered pixels:
                # Prefer actual rendered OpenCV pixel classification if high confidence, but lower overall confidence if suspicious
                if "gradient" in str(bg_css).lower() or css_class.color == DetectedColor.GREY:
                    detected_color = cv_classification.color
                    color_conf = cv_classification.confidence
                else:
                    color_conf = min(css_class.confidence, 0.55)

        if "btn-green" in classes or data_state == "green":
            if detected_color == DetectedColor.UNKNOWN:
                detected_color = DetectedColor.GREEN
                color_conf = max(color_conf, 0.85)
        elif "btn-grey" in classes or "btn-gray" in classes or data_state == "grey":
            if detected_color == DetectedColor.UNKNOWN:
                detected_color = DetectedColor.GREY
                color_conf = max(color_conf, 0.85)
        elif "btn-orange" in classes or data_state == "orange":
            if detected_color == DetectedColor.UNKNOWN:
                detected_color = DetectedColor.ORANGE
                color_conf = max(color_conf, 0.85)
        elif "btn-red" in classes or data_state == "red":
            if detected_color == DetectedColor.UNKNOWN:
                detected_color = DetectedColor.RED
                color_conf = max(color_conf, 0.85)

        if selected:
            state = ButtonState.SELECTED
        elif disabled:
            state = ButtonState.DISABLED
        else:
            state = self._color_to_button_state(detected_color)

        return ButtonStatusResult(
            name=button_name,
            state=state,
            detected_color=detected_color,
            is_enabled=not disabled,
            is_selected=selected,
            is_visible=True,
            confidence=round(color_conf, 4),
            source=source,
            selector_used=dom_info.get("selector", ""),
            bbox=cv_bbox or tuple(dom_info.get("bbox", (0, 0, 0, 0))),
            notes=f"bg={bg_css}",
        )

    @staticmethod
    def _color_to_button_state(color: DetectedColor) -> ButtonState:
        mapping = {
            DetectedColor.GREEN: ButtonState.GREEN,
            DetectedColor.GREY: ButtonState.GREY,
            DetectedColor.ORANGE: ButtonState.ORANGE,
            DetectedColor.RED: ButtonState.RED,
            DetectedColor.UNKNOWN: ButtonState.UNAVAILABLE,
        }
        return mapping.get(color, ButtonState.UNAVAILABLE)
