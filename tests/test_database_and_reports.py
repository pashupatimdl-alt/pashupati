"""Unit tests for SQLite DatabaseManager, credential redaction, and Excel/CSV export."""

from pathlib import Path

from database.db_manager import DatabaseManager
from database.models import AuditSessionRecord, TransactionLogRecord
from reports.excel_export import export_transactions_to_csv, export_transactions_to_excel


def test_database_tables_filtering_and_redaction(tmp_path: Path):
    db = DatabaseManager(tmp_path / "audit.db")
    sid = db.create_session(
        AuditSessionRecord(
            plaza_name="CHBA | PAREI TOLL PLAZA",
            tollxpert_url="http://192.168.1.100",
            automation_mode="assisted",
        )
    )
    db.log_transaction(
        TransactionLogRecord(
            session_id=sid,
            transaction_number="1011399915",
            plaza_name="PAREI TOLL PLAZA",
            vehicle_number="AF00",
            vehicle_class="CAR",
            avc_class_value="Truck 3 Axle",
            avc_status="GREEN",
            tc_status="GREY",
            fake_violation_status="GREY",
            action_selected="avc_class",
            popup_type="POPUP_A_CASH",
            popup_response="NO",
            confirmation_status="CONFIRMED_AND_VERIFIED",
            audit_result="SUCCESS",
            error_description="password=secret_should_be_redacted",
            dry_run=False,
        )
    )
    rows = db.query_transactions(transaction_number="1011399915", plaza_name="PAREI")
    assert len(rows) == 1
    assert rows[0].error_description == "[REDACTED SENSITIVE CONTENT]"
    assert db.is_transaction_already_processed("1011399915") is True

    xlsx = export_transactions_to_excel(rows, tmp_path / "report.xlsx", plaza_name="PAREI")
    csv = export_transactions_to_csv(rows, tmp_path / "report.csv")
    assert xlsx.exists() and xlsx.stat().st_size > 0
    assert csv.exists() and "1011399915" in csv.read_text(encoding="utf-8")
    db.close()
