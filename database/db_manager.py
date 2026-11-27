"""SQLite database manager with thread-safe connection management."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from .models import (
    ActionLogRecord,
    AuditSessionRecord,
    ErrorLogRecord,
    TransactionLogRecord,
    sanitize_log_text,
    utc_now_iso,
)


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS audit_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plaza_name TEXT NOT NULL,
    tollxpert_url TEXT NOT NULL,
    automation_mode TEXT NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'RUNNING',
    total_processed INTEGER NOT NULL DEFAULT 0,
    total_success INTEGER NOT NULL DEFAULT 0,
    total_failed INTEGER NOT NULL DEFAULT 0,
    notes TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS transaction_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER,
    transaction_number TEXT NOT NULL,
    plaza_name TEXT DEFAULT '',
    vehicle_number TEXT DEFAULT '',
    transaction_date TEXT DEFAULT '',
    vehicle_class TEXT DEFAULT '',
    amount TEXT DEFAULT '',
    lane_number TEXT DEFAULT '',
    shift TEXT DEFAULT '',
    payment_method TEXT DEFAULT '',
    transaction_mode TEXT DEFAULT '',
    avc_class_value TEXT DEFAULT '',
    avc_status TEXT DEFAULT '',
    tc_status TEXT DEFAULT '',
    fake_violation_status TEXT DEFAULT '',
    action_selected TEXT DEFAULT '',
    popup_type TEXT DEFAULT '',
    popup_response TEXT DEFAULT '',
    confirmation_status TEXT DEFAULT '',
    audit_result TEXT NOT NULL DEFAULT 'PENDING',
    start_timestamp TEXT NOT NULL,
    completion_timestamp TEXT DEFAULT '',
    processing_duration_ms REAL NOT NULL DEFAULT 0.0,
    error_description TEXT DEFAULT '',
    dry_run INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (session_id) REFERENCES audit_sessions(id)
);

CREATE INDEX IF NOT EXISTS idx_trxn_number ON transaction_logs(transaction_number);
CREATE INDEX IF NOT EXISTS idx_trxn_result ON transaction_logs(audit_result);
CREATE INDEX IF NOT EXISTS idx_trxn_plaza ON transaction_logs(plaza_name);
CREATE INDEX IF NOT EXISTS idx_trxn_start ON transaction_logs(start_timestamp);

CREATE TABLE IF NOT EXISTS action_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER,
    transaction_number TEXT DEFAULT '',
    step_name TEXT NOT NULL,
    action_detail TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'INFO',
    timestamp TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES audit_sessions(id)
);

CREATE TABLE IF NOT EXISTS error_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER,
    transaction_number TEXT DEFAULT '',
    error_type TEXT NOT NULL,
    error_message TEXT NOT NULL,
    screenshot_path TEXT DEFAULT '',
    timestamp TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES audit_sessions(id)
);

CREATE TABLE IF NOT EXISTS application_settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


class DatabaseManager:
    """Manages SQLite persistence for audit sessions, logs, and settings."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        if str(self.db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._initialize()

    def _initialize(self) -> None:
        with self._lock:
            self._conn.executescript(SCHEMA_SQL)
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ------------------------------------------------------------------
    # Audit Sessions
    # ------------------------------------------------------------------
    def create_session(self, session: AuditSessionRecord) -> int:
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO audit_sessions (
                    plaza_name, tollxpert_url, automation_mode, started_at,
                    ended_at, status, total_processed, total_success, total_failed, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session.plaza_name,
                    session.tollxpert_url,
                    session.automation_mode,
                    session.started_at,
                    session.ended_at,
                    session.status,
                    session.total_processed,
                    session.total_success,
                    session.total_failed,
                    sanitize_log_text(session.notes),
                ),
            )
            self._conn.commit()
            session.id = int(cur.lastrowid)
            return session.id

    def update_session(
        self,
        session_id: int,
        *,
        status: str | None = None,
        ended_at: str | None = None,
        total_processed: int | None = None,
        total_success: int | None = None,
        total_failed: int | None = None,
        notes: str | None = None,
    ) -> None:
        updates: list[str] = []
        params: list[Any] = []
        if status is not None:
            updates.append("status = ?")
            params.append(status)
        if ended_at is not None:
            updates.append("ended_at = ?")
            params.append(ended_at)
        if total_processed is not None:
            updates.append("total_processed = ?")
            params.append(total_processed)
        if total_success is not None:
            updates.append("total_success = ?")
            params.append(total_success)
        if total_failed is not None:
            updates.append("total_failed = ?")
            params.append(total_failed)
        if notes is not None:
            updates.append("notes = ?")
            params.append(sanitize_log_text(notes))
        if not updates:
            return
        params.append(session_id)
        with self._lock:
            self._conn.execute(
                f"UPDATE audit_sessions SET {', '.join(updates)} WHERE id = ?",
                params,
            )
            self._conn.commit()

    def get_sessions(self, limit: int = 100) -> list[AuditSessionRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM audit_sessions ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            AuditSessionRecord(
                id=r["id"],
                plaza_name=r["plaza_name"],
                tollxpert_url=r["tollxpert_url"],
                automation_mode=r["automation_mode"],
                started_at=r["started_at"],
                ended_at=r["ended_at"],
                status=r["status"],
                total_processed=r["total_processed"],
                total_success=r["total_success"],
                total_failed=r["total_failed"],
                notes=r["notes"],
            )
            for r in rows
        ]

    # ------------------------------------------------------------------
    # Transaction Logs
    # ------------------------------------------------------------------
    def log_transaction(self, record: TransactionLogRecord) -> int:
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO transaction_logs (
                    session_id, transaction_number, plaza_name, vehicle_number,
                    transaction_date, vehicle_class, amount, lane_number, shift,
                    payment_method, transaction_mode, avc_class_value,
                    avc_status, tc_status, fake_violation_status,
                    action_selected, popup_type, popup_response,
                    confirmation_status, audit_result, start_timestamp,
                    completion_timestamp, processing_duration_ms,
                    error_description, dry_run
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.session_id,
                    record.transaction_number,
                    record.plaza_name,
                    record.vehicle_number,
                    record.transaction_date,
                    record.vehicle_class,
                    record.amount,
                    record.lane_number,
                    record.shift,
                    record.payment_method,
                    record.transaction_mode,
                    record.avc_class_value,
                    record.avc_status,
                    record.tc_status,
                    record.fake_violation_status,
                    record.action_selected,
                    record.popup_type,
                    record.popup_response,
                    record.confirmation_status,
                    record.audit_result,
                    record.start_timestamp,
                    record.completion_timestamp,
                    record.processing_duration_ms,
                    sanitize_log_text(record.error_description),
                    1 if record.dry_run else 0,
                ),
            )
            self._conn.commit()
            record.id = int(cur.lastrowid)
            return record.id

    def is_transaction_already_processed(self, transaction_number: str) -> bool:
        """Return True if a live (non-dry-run) SUCCESS record already exists."""
        if not transaction_number:
            return False
        with self._lock:
            row = self._conn.execute(
                """
                SELECT 1 FROM transaction_logs
                WHERE transaction_number = ?
                  AND audit_result = 'SUCCESS'
                  AND dry_run = 0
                LIMIT 1
                """,
                (transaction_number,),
            ).fetchone()
        return row is not None

    def query_transactions(
        self,
        *,
        transaction_number: str = "",
        plaza_name: str = "",
        date_from: str = "",
        date_to: str = "",
        audit_result: str = "",
        limit: int = 500,
    ) -> list[TransactionLogRecord]:
        """Search and filter transaction audit history."""
        clauses: list[str] = []
        params: list[Any] = []

        if transaction_number.strip():
            clauses.append("transaction_number LIKE ?")
            params.append(f"%{transaction_number.strip()}%")
        if plaza_name.strip() and plaza_name.strip().lower() != "all":
            clauses.append("plaza_name LIKE ?")
            params.append(f"%{plaza_name.strip()}%")
        if date_from.strip():
            clauses.append("substr(start_timestamp, 1, 10) >= ?")
            params.append(date_from.strip())
        if date_to.strip():
            clauses.append("substr(start_timestamp, 1, 10) <= ?")
            params.append(date_to.strip())
        if audit_result.strip() and audit_result.strip().upper() != "ALL":
            clauses.append("audit_result = ?")
            params.append(audit_result.strip().upper())

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM transaction_logs {where_sql} ORDER BY id DESC LIMIT ?"
        params.append(limit)

        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()

        return [self._row_to_transaction(r) for r in rows]

    def get_distinct_plazas(self) -> list[str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT DISTINCT plaza_name FROM transaction_logs WHERE plaza_name != '' ORDER BY plaza_name"
            ).fetchall()
        return [r["plaza_name"] for r in rows]

    def get_summary_counts(self, session_id: int | None = None) -> dict[str, int]:
        with self._lock:
            if session_id is not None:
                row = self._conn.execute(
                    """
                    SELECT
                        COUNT(*) AS total,
                        SUM(CASE WHEN audit_result = 'SUCCESS' THEN 1 ELSE 0 END) AS success,
                        SUM(CASE WHEN audit_result IN ('FAILED', 'ERROR') THEN 1 ELSE 0 END) AS failed,
                        SUM(CASE WHEN audit_result IN ('PENDING', 'PAUSED', 'SKIPPED') THEN 1 ELSE 0 END) AS pending
                    FROM transaction_logs WHERE session_id = ?
                    """,
                    (session_id,),
                ).fetchone()
            else:
                row = self._conn.execute(
                    """
                    SELECT
                        COUNT(*) AS total,
                        SUM(CASE WHEN audit_result = 'SUCCESS' THEN 1 ELSE 0 END) AS success,
                        SUM(CASE WHEN audit_result IN ('FAILED', 'ERROR') THEN 1 ELSE 0 END) AS failed,
                        SUM(CASE WHEN audit_result IN ('PENDING', 'PAUSED', 'SKIPPED') THEN 1 ELSE 0 END) AS pending
                    FROM transaction_logs
                    """
                ).fetchone()
        return {
            "total": int(row["total"] or 0),
            "success": int(row["success"] or 0),
            "failed": int(row["failed"] or 0),
            "pending": int(row["pending"] or 0),
        }

    @staticmethod
    def _row_to_transaction(r: sqlite3.Row) -> TransactionLogRecord:
        return TransactionLogRecord(
            id=r["id"],
            session_id=r["session_id"],
            transaction_number=r["transaction_number"],
            plaza_name=r["plaza_name"],
            vehicle_number=r["vehicle_number"],
            transaction_date=r["transaction_date"],
            vehicle_class=r["vehicle_class"],
            amount=r["amount"],
            lane_number=r["lane_number"],
            shift=r["shift"],
            payment_method=r["payment_method"],
            transaction_mode=r["transaction_mode"],
            avc_class_value=r["avc_class_value"],
            avc_status=r["avc_status"],
            tc_status=r["tc_status"],
            fake_violation_status=r["fake_violation_status"],
            action_selected=r["action_selected"],
            popup_type=r["popup_type"],
            popup_response=r["popup_response"],
            confirmation_status=r["confirmation_status"],
            audit_result=r["audit_result"],
            start_timestamp=r["start_timestamp"],
            completion_timestamp=r["completion_timestamp"],
            processing_duration_ms=float(r["processing_duration_ms"] or 0.0),
            error_description=r["error_description"],
            dry_run=bool(r["dry_run"]),
        )

    # ------------------------------------------------------------------
    # Action & Error Logs
    # ------------------------------------------------------------------
    def log_action(self, record: ActionLogRecord) -> int:
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO action_logs (
                    session_id, transaction_number, step_name, action_detail, status, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    record.session_id,
                    record.transaction_number,
                    record.step_name,
                    sanitize_log_text(record.action_detail),
                    record.status,
                    record.timestamp,
                ),
            )
            self._conn.commit()
            record.id = int(cur.lastrowid)
            return record.id

    def log_error(self, record: ErrorLogRecord) -> int:
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO error_logs (
                    session_id, transaction_number, error_type, error_message, screenshot_path, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    record.session_id,
                    record.transaction_number,
                    record.error_type,
                    sanitize_log_text(record.error_message),
                    record.screenshot_path,
                    record.timestamp,
                ),
            )
            self._conn.commit()
            record.id = int(cur.lastrowid)
            return record.id

    def get_recent_errors(self, limit: int = 100) -> list[ErrorLogRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM error_logs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            ErrorLogRecord(
                id=r["id"],
                session_id=r["session_id"],
                transaction_number=r["transaction_number"],
                error_type=r["error_type"],
                error_message=r["error_message"],
                screenshot_path=r["screenshot_path"],
                timestamp=r["timestamp"],
            )
            for r in rows
        ]

    # ------------------------------------------------------------------
    # Application Settings Persistence in SQLite
    # ------------------------------------------------------------------
    def save_setting(self, key: str, value: Any) -> None:
        """Persist non-secret configuration JSON in application_settings table."""
        payload = json.dumps(value)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO application_settings (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at
                """,
                (key, payload, utc_now_iso()),
            )
            self._conn.commit()

    def load_setting(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self._conn.execute(
                "SELECT value_json FROM application_settings WHERE key = ?", (key,)
            ).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row["value_json"])
        except json.JSONDecodeError:
            return default
