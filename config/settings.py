"""Application settings models, defaults, and persistence."""

from __future__ import annotations

import json
import os
import platform
import sys
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any


APP_NAME = "TollXpert Smart Audit Bot"
APP_VERSION = "1.0.0"
TARGET_TOLLXPERT_VERSION = "3.0.0.2"


class AutomationMode(str, Enum):
    """Supported automation execution modes."""

    DRY_RUN = "dry_run"
    ASSISTED = "assisted"
    AUTOMATIC = "automatic"


def default_data_dir() -> Path:
    """Return a writable local application data directory."""
    base = Path(os.environ.get("TOLLXPERT_BOT_DATA_DIR", ""))
    if str(base) and str(base) != ".":
        return base
    if getattr(sys, "frozen", False):
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            return Path(local_app) / "TollXpertSmartAuditBot"
        return Path.home() / ".tollxpert_smart_audit"
    return Path.cwd() / "data"


def detect_default_edge_path() -> str:
    """Detect Microsoft Edge executable path without modifying user config."""
    system = platform.system()
    candidates: list[str] = []
    if system == "Windows":
        candidates = [
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
        ]
    elif system == "Darwin":
        candidates = [
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        ]
    else:
        candidates = [
            "/usr/bin/microsoft-edge",
            "/usr/bin/microsoft-edge-stable",
            "/opt/microsoft/msedge/msedge",
        ]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return ""


def default_hsv_ranges() -> dict[str, list[list[int]]]:
    """Default HSV [lower, upper] thresholds for TollXpert button colors."""
    return {
        "green": [[35, 50, 45], [90, 255, 255]],
        "orange": [[8, 90, 90], [28, 255, 255]],
        "red_low": [[0, 90, 70], [8, 255, 255]],
        "red_high": [[170, 90, 70], [180, 255, 255]],
        "grey": [[0, 0, 35], [180, 55, 165]],
    }


@dataclass
class BrowserSettings:
    """Browser and Edge connection settings."""

    tollxpert_url: str = ""
    browser_executable_path: str = field(default_factory=detect_default_edge_path)
    browser_profile_dir: str = field(
        default_factory=lambda: str(default_data_dir() / "edge_profile")
    )
    connection_mode: str = "launch_dedicated"  # "launch_dedicated" | "attach_cdp"
    cdp_endpoint: str = "http://127.0.0.1:9222"
    cdp_port: int = 9222
    connection_timeout_ms: int = 15000
    page_load_timeout_ms: int = 20000


@dataclass
class AuditSettings:
    """Audit decision, timing, and visual detection settings."""

    audit_priority: list[str] = field(
        default_factory=lambda: ["avc_class", "tc_class", "fake_violation"]
    )
    automation_mode: str = AutomationMode.DRY_RUN.value
    automatic_mode_authorized: bool = False
    max_retries: int = 2
    wait_after_click_ms: int = 750
    transaction_verification_timeout_ms: int = 8000
    detection_confidence_threshold: float = 0.70
    poll_interval_ms: int = 500
    enable_ocr_fallback: bool = True
    tesseract_cmd: str = ""
    hsv_ranges: dict[str, list[list[int]]] = field(default_factory=default_hsv_ranges)
    calibrated_regions: dict[str, dict[str, float]] = field(default_factory=dict)


@dataclass
class PopupSettings:
    """Popup matching and configured action settings."""

    cash_popup_text: str = "Do you want to convert into cash transaction?"
    cash_popup_response: str = "NO"
    fake_violation_popup_patterns: list[str] = field(
        default_factory=lambda: [
            "are you sure to make this transaction as fake violation?",
            "do you want to mark this transaction as fake violation?",
            "are you sure you want to mark fake violation?",
            "confirm fake violation",
        ]
    )
    fake_violation_response: str = "YES"
    fake_violation_requires_confirm: bool = False
    unknown_popup_action: str = "PAUSE"


@dataclass
class SafetySettings:
    """Safety guardrails and operator stop triggers."""

    stop_after_consecutive_failures: int = 3
    pause_on_duplicate_transaction: bool = True
    pause_on_unexpected_screen: bool = True
    pause_on_multiple_green: bool = False
    require_confirm_approval_in_assisted: bool = True
    save_debug_screenshots: bool = True
    emergency_stop_hotkey: str = "Ctrl+Shift+X"


@dataclass
class AppSettings:
    """Top-level configuration container for the application."""

    plaza_name: str = "Toll Plaza"
    db_path: str = field(default_factory=lambda: str(default_data_dir() / "tollxpert_audit.db"))
    screenshots_dir: str = field(
        default_factory=lambda: str(default_data_dir() / "screenshots")
    )
    selectors_override_path: str = field(
        default_factory=lambda: str(default_data_dir() / "selectors_override.json")
    )
    browser: BrowserSettings = field(default_factory=BrowserSettings)
    audit: AuditSettings = field(default_factory=AuditSettings)
    popup: PopupSettings = field(default_factory=PopupSettings)
    safety: SafetySettings = field(default_factory=SafetySettings)

    def to_dict(self) -> dict[str, Any]:
        """Serialize settings to a JSON-compatible dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AppSettings":
        """Reconstruct AppSettings from a dictionary, filling missing defaults."""
        browser_data = data.get("browser", {})
        audit_data = data.get("audit", {})
        popup_data = data.get("popup", {})
        safety_data = data.get("safety", {})

        browser = BrowserSettings(**{
            k: v for k, v in browser_data.items() if k in BrowserSettings.__dataclass_fields__
        })
        audit = AuditSettings(**{
            k: v for k, v in audit_data.items() if k in AuditSettings.__dataclass_fields__
        })
        popup = PopupSettings(**{
            k: v for k, v in popup_data.items() if k in PopupSettings.__dataclass_fields__
        })
        safety = SafetySettings(**{
            k: v for k, v in safety_data.items() if k in SafetySettings.__dataclass_fields__
        })

        defaults = cls()
        return cls(
            plaza_name=data.get("plaza_name", defaults.plaza_name),
            db_path=data.get("db_path", defaults.db_path),
            screenshots_dir=data.get("screenshots_dir", defaults.screenshots_dir),
            selectors_override_path=data.get(
                "selectors_override_path", defaults.selectors_override_path
            ),
            browser=browser,
            audit=audit,
            popup=popup,
            safety=safety,
        )

    def save(self, path: str | Path | None = None) -> Path:
        """Persist settings to JSON file."""
        target = Path(path) if path else default_data_dir() / "settings.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")
        return target

    @classmethod
    def load(cls, path: str | Path | None = None) -> "AppSettings":
        """Load settings from JSON file or return defaults if absent."""
        target = Path(path) if path else default_data_dir() / "settings.json"
        if not target.exists():
            return cls()
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return cls.from_dict(raw)
        except (OSError, json.JSONDecodeError):
            pass
        return cls()
