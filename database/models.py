"""Data models for SQLite audit logging and reporting."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sanitize_log_text(text: str | None) -> str:
    """Redact accidental sensitive tokens or credentials from log strings."""
    if not text:
        return ""
    lowered = text.lower()
    for sensitive in ("password=", "passwd=", "cookie:", "set-cookie:", "authorization:", "token="):
        if sensitive in lowered:
            return "[REDACTED SENSITIVE CONTENT]"
    return text


@dataclass
class AuditSessionRecord:
    """Represents a single bot audit run session."""

    plaza_name: str
    tollxpert_url: str
    automation_mode: str
    started_at: str = field(default_factory=utc_now_iso)
    ended_at: str = ""
    status: str = "RUNNING"
    total_processed: int = 0
    total_success: int = 0
    total_failed: int = 0
    notes: str = ""
    id: int | None = None


@dataclass
class TransactionLogRecord:
    """Represents one audited or inspected TollXpert transaction."""

    session_id: int | None
    transaction_number: str
    plaza_name: str = ""
    vehicle_number: str = ""
    transaction_date: str = ""
    vehicle_class: str = ""
    amount: str = ""
    lane_number: str = ""
    shift: str = ""
    payment_method: str = ""
    transaction_mode: str = ""
    avc_class_value: str = ""
    avc_status: str = ""
    tc_status: str = ""
    fake_violation_status: str = ""
    action_selected: str = ""
    popup_type: str = ""
    popup_response: str = ""
    confirmation_status: str = ""
    audit_result: str = "PENDING"
    start_timestamp: str = field(default_factory=utc_now_iso)
    completion_timestamp: str = ""
    processing_duration_ms: float = 0.0
    error_description: str = ""
    dry_run: bool = False
    id: int | None = None

    def to_export_dict(self) -> dict[str, Any]:
        """Convert record into human-friendly dictionary for Excel/CSV export."""
        return {
            "ID": self.id,
            "Session ID": self.session_id,
            "Plaza Name": self.plaza_name,
            "Transaction Number": self.transaction_number,
            "Vehicle Number": self.vehicle_number,
            "Transaction Date": self.transaction_date,
            "Vehicle Class": self.vehicle_class,
            "AVC Class": self.avc_class_value,
            "Amount": self.amount,
            "Lane": self.lane_number,
            "Shift": self.shift,
            "Payment Method": self.payment_method,
            "Transaction Mode": self.transaction_mode,
            "AVC Status": self.avc_status,
            "TC Status": self.tc_status,
            "Fake Violation Status": self.fake_violation_status,
            "Action Selected": self.action_selected,
            "Popup Type": self.popup_type,
            "Popup Response": self.popup_response,
            "Confirmation Status": self.confirmation_status,
            "Audit Result": self.audit_result,
            "Dry Run": "Yes" if self.dry_run else "No",
            "Start Timestamp": self.start_timestamp,
            "Completion Timestamp": self.completion_timestamp,
            "Processing Duration (ms)": round(self.processing_duration_ms, 2),
            "Error Description": sanitize_log_text(self.error_description),
        }


@dataclass
class ActionLogRecord:
    """Granular step-level action log entry."""

    session_id: int | None
    transaction_number: str
    step_name: str
    action_detail: str
    status: str = "INFO"
    timestamp: str = field(default_factory=utc_now_iso)
    id: int | None = None


@dataclass
class ErrorLogRecord:
    """Error log entry with optional debug screenshot path."""

    session_id: int | None
    transaction_number: str
    error_type: str
    error_message: str
    screenshot_path: str = ""
    timestamp: str = field(default_factory=utc_now_iso)
    id: int | None = None
