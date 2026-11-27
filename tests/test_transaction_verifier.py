"""Unit tests for TransactionVerifier covering double-confirm prevention, Test 8, and Test 11."""

from unittest.mock import MagicMock

from audit.transaction_verifier import TransactionVerifier, VerificationStatus
from browser.page_detector import PageState, PageStatus
from config.settings import AuditSettings, SafetySettings
from database.db_manager import DatabaseManager
from database.models import TransactionLogRecord
from detection.transaction_reader import TransactionData


def test_11_duplicate_transaction_protection():
    db = DatabaseManager(":memory:")
    db.log_transaction(
        TransactionLogRecord(
            session_id=None,
            transaction_number="1011399915",
            audit_result="SUCCESS",
            dry_run=False,
        )
    )
    verifier = TransactionVerifier(db, AuditSettings(), SafetySettings())
    res = verifier.begin_transaction("1011399915")
    assert res.ok is False
    assert res.status == VerificationStatus.DUPLICATE_TRANSACTION
    db.close()


def test_double_confirm_blocked_for_same_transaction():
    db = DatabaseManager(":memory:")
    verifier = TransactionVerifier(db, AuditSettings(), SafetySettings())
    assert verifier.begin_transaction("1011399999").ok is True
    assert verifier.can_click_confirm("1011399999").ok is True
    verifier.mark_confirm_clicked("1011399999")
    second = verifier.can_click_confirm("1011399999")
    assert second.ok is False
    assert second.status == VerificationStatus.CONFIRM_ALREADY_SENT
    db.close()


def test_8_same_transaction_after_confirm_alerts_without_reconfirm():
    db = DatabaseManager(":memory:")
    audit_cfg = AuditSettings(transaction_verification_timeout_ms=600)
    verifier = TransactionVerifier(db, audit_cfg, SafetySettings())

    mock_client = MagicMock()
    mock_page_detector = MagicMock()
    mock_page_detector.detect.return_value = PageState(
        status=PageStatus.AUDIT_PAGE_READY, is_stable=True
    )
    mock_reader = MagicMock()
    mock_reader.read.return_value = TransactionData(
        transaction_number="1011399915",
        audited_transactions="112",
    )
    mock_btn_detector = MagicMock()

    outcome = verifier.verify_post_confirm(
        mock_client,
        mock_page_detector,
        mock_reader,
        mock_btn_detector,
        expected_transaction_number="1011399915",
        previous_audited_count="112",
    )
    assert outcome.ok is False
    assert outcome.status == VerificationStatus.UNCERTAIN_SAME_TRANSACTION
    db.close()
