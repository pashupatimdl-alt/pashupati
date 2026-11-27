"""End-to-end Playwright + OpenCV + AuditEngine tests against mock_tollxpert_page.html.

Covers required Scenarios A through H, Rule 4 continuous next-transaction loop,
Rule 9 live dashboard status messages, and safety edge cases.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from audit.audit_engine import AuditEngine, AuditEngineCallbacks, EngineState
from browser.page_detector import PageStatus
from browser.playwright_client import PlaywrightClient
from config.selectors import SelectorConfig
from config.settings import AppSettings, AutomationMode
from database.db_manager import DatabaseManager


MOCK_HTML = Path(__file__).parent / "mock_tollxpert_page.html"


@pytest.fixture
def mock_env(tmp_path: Path):
    settings = AppSettings(
        db_path=str(tmp_path / "test_audit.db"),
        screenshots_dir=str(tmp_path / "shots"),
    )
    settings.audit.wait_after_click_ms = 100
    settings.audit.transaction_verification_timeout_ms = 1200
    settings.audit.automation_mode = AutomationMode.AUTOMATIC.value
    settings.audit.automatic_mode_authorized = True

    logs: list[str] = []
    steps: list[str] = []
    callbacks = AuditEngineCallbacks(
        on_log=logs.append,
        on_transaction_updated=lambda tx, btns, dec, step, res: steps.append(step),
    )

    db = DatabaseManager(settings.db_path)
    client = PlaywrightClient(settings.browser)
    try:
        client.connect_headless_for_test()
    except Exception as exc:
        db.close()
        pytest.skip(f"Headless Playwright browser unavailable in current environment: {exc}")

    client.navigate(MOCK_HTML.resolve().as_uri())
    engine = AuditEngine(settings, SelectorConfig(), db, client, callbacks=callbacks)
    yield client, engine, db, logs, steps
    client.disconnect()
    db.close()


def _configure(client: PlaywrightClient, **kwargs) -> None:
    client.page.evaluate("(cfg) => window.configureTestScenario(cfg)", kwargs)


def test_a_avc_green_clicks_avc_then_confirm_then_next(mock_env):
    client, engine, _, logs, _ = mock_env
    _configure(
        client,
        trxnNo="1011399915",
        nextTrxnNo="1011399916",
        avcGreen=True,
        tcGreen=False,
        fvGreen=False,
    )
    rec = engine.process_single_cycle(mode=AutomationMode.AUTOMATIC)
    assert rec is not None
    assert rec.audit_result == "SUCCESS"
    assert rec.action_selected == "avc_class"
    assert client.page.evaluate("() => window.__scenario.confirmClicks") == 1
    assert client.page.locator("#lblTrxnNo").inner_text() == "1011399916"
    joined = "\n".join(logs)
    for expected_msg in (
        "Checking AVC Class",
        "AVC Class Green Detected",
        "AVC Class Selected",
        "Confirm Button Clicked",
        "Waiting for Next Transaction",
        "Audit Completed",
        "Next Transaction Loaded",
    ):
        assert expected_msg in joined


def test_b_avc_green_with_cash_popup_clicks_no_then_confirm(mock_env):
    client, engine, _, logs, _ = mock_env
    _configure(
        client,
        trxnNo="1011399920",
        nextTrxnNo="1011399921",
        avcGreen=True,
        tcGreen=False,
        fvGreen=False,
        cashPopupOnAvc=True,
    )
    rec = engine.process_single_cycle(mode=AutomationMode.AUTOMATIC)
    assert rec is not None
    assert rec.popup_type == "POPUP_A_CASH"
    assert rec.popup_response == "NO"
    assert rec.audit_result == "SUCCESS"
    assert client.page.evaluate("() => window.__scenario.confirmClicks") == 1
    assert client.page.locator("#lblTrxnNo").inner_text() == "1011399921"
    joined = "\n".join(logs)
    assert "Cash Conversion Popup Detected" in joined
    assert "Cash Conversion NO Selected" in joined
    assert "Confirm Button Clicked" in joined


def test_c_avc_grey_tc_green_clicks_tc_then_confirm(mock_env):
    client, engine, _, logs, _ = mock_env
    _configure(
        client,
        trxnNo="1011399930",
        nextTrxnNo="1011399931",
        avcGreen=False,
        tcGreen=True,
        fvGreen=False,
    )
    rec = engine.process_single_cycle(mode=AutomationMode.AUTOMATIC)
    assert rec is not None
    assert rec.action_selected == "tc_class"
    assert rec.audit_result == "SUCCESS"
    assert client.page.evaluate("() => window.__scenario.confirmClicks") == 1
    assert client.page.locator("#lblTrxnNo").inner_text() == "1011399931"
    joined = "\n".join(logs)
    assert "Checking TC Class" in joined
    assert "TC Class Green Detected" in joined
    assert "TC Class Selected" in joined
    assert "Confirm Button Clicked" in joined


def test_d_fake_violation_green_clicks_yes_without_confirm(mock_env):
    client, engine, _, logs, _ = mock_env
    _configure(
        client,
        trxnNo="1011399940",
        nextTrxnNo="1011399941",
        avcGreen=False,
        tcGreen=False,
        fvGreen=True,
    )
    rec = engine.process_single_cycle(mode=AutomationMode.AUTOMATIC)
    assert rec is not None
    assert rec.action_selected == "fake_violation"
    assert rec.popup_type == "POPUP_B_FAKE_VIOLATION"
    assert rec.popup_response == "YES"
    assert rec.audit_result == "SUCCESS"
    # Rule 3: Fake Violation YES is final; do NOT click normal Confirm button
    assert client.page.evaluate("() => window.__scenario.confirmClicks") == 0
    assert client.page.locator("#lblTrxnNo").inner_text() == "1011399941"
    joined = "\n".join(logs)
    assert "Fake Violation Green Detected" in joined
    assert "Fake Violation Popup Detected" in joined
    assert "Fake Violation YES Selected" in joined
    assert "Audit Completed" in joined


def test_e_all_three_grey_waits_without_clicking(mock_env):
    client, engine, _, logs, steps = mock_env
    _configure(
        client,
        trxnNo="1011399950",
        avcGreen=False,
        tcGreen=False,
        fvGreen=False,
    )
    rec = engine.process_single_cycle(mode=AutomationMode.AUTOMATIC)
    assert rec is None
    assert client.page.evaluate("() => window.__scenario.confirmClicks") == 0
    assert client.page.locator("#lblTrxnNo").inner_text() == "1011399950"
    assert any("Waiting for Green Audit Button" in m for m in logs)
    assert "Waiting for Green Audit Button" in steps


def test_f_avc_and_tc_both_green_selects_avc_only(mock_env):
    client, engine, _, logs, _ = mock_env
    _configure(
        client,
        trxnNo="1011399960",
        nextTrxnNo="1011399961",
        avcGreen=True,
        tcGreen=True,
        fvGreen=False,
    )
    rec = engine.process_single_cycle(mode=AutomationMode.AUTOMATIC)
    assert rec is not None
    assert rec.audit_result == "SUCCESS"
    assert rec.action_selected == "avc_class"
    assert client.page.evaluate("() => window.__scenario.selectionApplied") == "avc_class"
    assert client.page.locator("#lblTrxnNo").inner_text() == "1011399961"
    assert all("TC Class Selected" not in m for m in logs)


def test_g_unknown_popup_pauses_and_alerts(mock_env):
    client, engine, _, logs, _ = mock_env
    _configure(
        client,
        trxnNo="1011399970",
        avcGreen=True,
        unknownPopupOnAvc=True,
    )
    rec = engine.process_single_cycle(mode=AutomationMode.AUTOMATIC)
    assert rec is not None
    assert rec.popup_type == "POPUP_C_UNKNOWN"
    assert rec.audit_result == "PAUSED"
    assert engine.state == EngineState.PAUSED
    assert client.page.evaluate("() => window.__scenario.confirmClicks") == 0
    assert any("Audit Paused Due to Error" in m for m in logs)


def test_h_unchanged_transaction_after_confirm_pauses_without_reconfirm(mock_env):
    client, engine, _, logs, _ = mock_env
    _configure(
        client,
        trxnNo="1011399980",
        avcGreen=True,
        advanceOnConfirm=False,
    )
    rec = engine.process_single_cycle(mode=AutomationMode.AUTOMATIC)
    assert rec is not None
    assert rec.audit_result == "PAUSED"
    assert engine.state == EngineState.PAUSED
    # Confirm clicked at most once, never retried blindly
    assert client.page.evaluate("() => window.__scenario.confirmClicks") == 1
    assert any("Audit Paused Due to Error" in m for m in logs)
    # Rule 8: subsequent cycle refuses new action while previous transaction is unverified
    engine.request_resume()
    rec2 = engine.process_single_cycle(mode=AutomationMode.AUTOMATIC)
    assert rec2 is None
    assert engine.state == EngineState.PAUSED
    assert client.page.evaluate("() => window.__scenario.confirmClicks") == 1


def test_network_disconnected_and_session_expired(mock_env):
    client, engine, _, _, _ = mock_env
    client._context.set_offline(True)
    online, _ = client.is_network_online()
    state = engine.page_detector.detect()
    assert not online or state.status == PageStatus.NETWORK_DISCONNECTED
    client._context.set_offline(False)

    _configure(client, sessionExpired=True)
    state = engine.page_detector.detect()
    assert state.status == PageStatus.SESSION_EXPIRED


def test_duplicate_transaction_and_zoom_handling(mock_env):
    client, engine, _, _, _ = mock_env
    _configure(client, trxnNo="1011399990", nextTrxnNo="1011399991", avcGreen=True)
    first = engine.process_single_cycle(mode=AutomationMode.AUTOMATIC)
    assert first is not None and first.audit_result == "SUCCESS"

    _configure(client, trxnNo="1011399990", nextTrxnNo="1011399991", avcGreen=True)
    second = engine.process_single_cycle(mode=AutomationMode.AUTOMATIC)
    assert second is None
    assert engine.state == EngineState.PAUSED

    _configure(client, trxnNo="1011399995", nextTrxnNo="1011399996", avcGreen=True)
    client.page.evaluate("() => { document.body.style.zoom = '1.35'; }")
    buttons = engine.button_detector.detect_all_buttons(client)
    assert buttons["avc_class"].is_actionable_green
    assert buttons["avc_class"].confidence >= 0.70


def test_dry_run_and_assisted_modes(mock_env):
    client, engine, _, _, _ = mock_env
    _configure(client, trxnNo="1011399997", nextTrxnNo="1011399998", avcGreen=True)
    rec = engine.process_single_cycle(mode=AutomationMode.DRY_RUN)
    assert rec is not None
    assert rec.dry_run is True
    assert client.page.locator("#lblTrxnNo").inner_text() == "1011399997"

    _configure(client, trxnNo="1011399998", nextTrxnNo="1011399999", avcGreen=True)

    def approve_later():
        for _ in range(40):
            if engine.state == EngineState.AWAITING_CONFIRM_APPROVAL:
                engine.provide_confirm_approval(True)
                return
            time.sleep(0.05)

    t = threading.Thread(target=approve_later, daemon=True)
    t.start()
    rec2 = engine.process_single_cycle(mode=AutomationMode.ASSISTED)
    t.join(timeout=3.0)
    assert rec2 is not None
    assert rec2.audit_result == "SUCCESS"
    assert client.page.locator("#lblTrxnNo").inner_text() == "1011399999"


def test_rule_4_continuous_loop_waits_for_next_without_clicking_next(mock_env):
    client, engine, _, _, _ = mock_env
    _configure(client, trxnNo="1011400001", nextTrxnNo="1011400002", avcGreen=True)
    # Run 2 iterations: 1st audits 1011400001 -> advances to 1011400002 (all grey -> waits)
    engine.start_loop(max_iterations=2)
    assert client.page.locator("#lblTrxnNo").inner_text() == "1011400002"
    assert engine._total_success == 1

