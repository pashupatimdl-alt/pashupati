"""End-to-end Playwright + OpenCV + AuditEngine tests against mock_tollxpert_page.html.

Covers Scenarios 1-12 (skipping cleanly if Chromium binary is unavailable in offline env).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from audit.audit_engine import AuditEngine, EngineState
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

    db = DatabaseManager(settings.db_path)
    client = PlaywrightClient(settings.browser)
    try:
        client.connect_headless_for_test()
    except Exception as exc:
        db.close()
        pytest.skip(f"Headless Playwright browser unavailable in current environment: {exc}")

    client.navigate(MOCK_HTML.resolve().as_uri())
    engine = AuditEngine(settings, SelectorConfig(), db, client)
    yield client, engine, db
    client.disconnect()
    db.close()


def _configure(client: PlaywrightClient, **kwargs) -> None:
    client.page.evaluate("(cfg) => window.configureTestScenario(cfg)", kwargs)


def test_scenario_1_avc_green_automatic_advances(mock_env):
    client, engine, _ = mock_env
    _configure(client, trxnNo="1011399915", nextTrxnNo="1011399916", avcGreen=True, tcGreen=False, fvGreen=False)
    rec = engine.process_single_cycle(mode=AutomationMode.AUTOMATIC)
    assert rec is not None
    assert rec.audit_result == "SUCCESS"
    assert rec.action_selected == "avc_class"
    assert client.page.locator("#lblTrxnNo").inner_text() == "1011399916"


def test_scenario_2_avc_green_cash_popup_clicks_no(mock_env):
    client, engine, _ = mock_env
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
    assert client.page.locator("#lblTrxnNo").inner_text() == "1011399921"


def test_scenario_3_tc_green_selects_tc(mock_env):
    client, engine, _ = mock_env
    _configure(client, trxnNo="1011399930", nextTrxnNo="1011399931", avcGreen=False, tcGreen=True, fvGreen=False)
    rec = engine.process_single_cycle(mode=AutomationMode.AUTOMATIC)
    assert rec is not None
    assert rec.action_selected == "tc_class"
    assert rec.audit_result == "SUCCESS"


def test_scenario_4_fake_violation_popup_clicks_yes(mock_env):
    client, engine, _ = mock_env
    _configure(client, trxnNo="1011399940", nextTrxnNo="1011399941", avcGreen=False, tcGreen=False, fvGreen=True)
    rec = engine.process_single_cycle(mode=AutomationMode.AUTOMATIC)
    assert rec is not None
    assert rec.action_selected == "fake_violation"
    assert rec.popup_type == "POPUP_B_FAKE_VIOLATION"
    assert rec.popup_response == "YES"
    assert rec.audit_result == "SUCCESS"


def test_scenario_5_all_grey_waits_without_clicking(mock_env):
    client, engine, _ = mock_env
    _configure(client, trxnNo="1011399950", avcGreen=False, tcGreen=False, fvGreen=False)
    rec = engine.process_single_cycle(mode=AutomationMode.AUTOMATIC)
    assert rec is None
    assert client.page.locator("#lblTrxnNo").inner_text() == "1011399950"


def test_scenario_6_multiple_green_pauses(mock_env):
    client, engine, _ = mock_env
    _configure(client, trxnNo="1011399960", avcGreen=True, tcGreen=True, fvGreen=False)
    rec = engine.process_single_cycle(mode=AutomationMode.AUTOMATIC)
    assert rec is not None
    assert rec.audit_result == "PAUSED"
    assert engine.state == EngineState.PAUSED


def test_scenario_7_unknown_popup_pauses(mock_env):
    client, engine, _ = mock_env
    _configure(client, trxnNo="1011399970", avcGreen=True, unknownPopupOnAvc=True)
    rec = engine.process_single_cycle(mode=AutomationMode.AUTOMATIC)
    assert rec is not None
    assert rec.popup_type == "POPUP_C_UNKNOWN"
    assert rec.audit_result == "PAUSED"
    assert engine.state == EngineState.PAUSED


def test_scenario_8_same_trxn_after_confirm_pauses(mock_env):
    client, engine, _ = mock_env
    _configure(client, trxnNo="1011399980", avcGreen=True, advanceOnConfirm=False)
    rec = engine.process_single_cycle(mode=AutomationMode.AUTOMATIC)
    assert rec is not None
    assert rec.audit_result == "PAUSED"
    assert engine.state == EngineState.PAUSED


def test_scenario_9_network_disconnected_detected(mock_env):
    client, engine, _ = mock_env
    client._context.set_offline(True)
    online, _ = client.is_network_online()
    # In Playwright offline mode navigator.onLine becomes false
    state = engine.page_detector.detect()
    assert not online or state.status == PageStatus.NETWORK_DISCONNECTED
    client._context.set_offline(False)


def test_scenario_10_session_expired_detected(mock_env):
    client, engine, _ = mock_env
    _configure(client, sessionExpired=True)
    state = engine.page_detector.detect()
    assert state.status == PageStatus.SESSION_EXPIRED


def test_scenario_11_duplicate_transaction_blocked(mock_env):
    client, engine, _ = mock_env
    _configure(client, trxnNo="1011399990", nextTrxnNo="1011399991", avcGreen=True)
    first = engine.process_single_cycle(mode=AutomationMode.AUTOMATIC)
    assert first is not None and first.audit_result == "SUCCESS"
    # Reload same transaction number again
    _configure(client, trxnNo="1011399990", nextTrxnNo="1011399991", avcGreen=True)
    second = engine.process_single_cycle(mode=AutomationMode.AUTOMATIC)
    assert second is None
    assert engine.state == EngineState.PAUSED


def test_scenario_12_zoom_changed_still_detects_controls(mock_env):
    client, engine, _ = mock_env
    _configure(client, trxnNo="1011399995", nextTrxnNo="1011399996", avcGreen=True)
    client.page.evaluate("() => { document.body.style.zoom = '1.35'; }")
    buttons = engine.button_detector.detect_all_buttons(client)
    assert buttons["avc_class"].is_actionable_green
    assert buttons["avc_class"].confidence >= 0.70


def test_dry_run_mode_does_not_click_or_advance(mock_env):
    client, engine, _ = mock_env
    _configure(client, trxnNo="1011399997", nextTrxnNo="1011399998", avcGreen=True)
    rec = engine.process_single_cycle(mode=AutomationMode.DRY_RUN)
    assert rec is not None
    assert rec.dry_run is True
    assert rec.action_selected == "DRY_RUN:SELECT_AVC_CLASS"
    assert client.page.locator("#lblTrxnNo").inner_text() == "1011399997"


def test_assisted_mode_waits_for_approval_then_confirms(mock_env):
    import threading

    client, engine, _ = mock_env
    _configure(client, trxnNo="1011399998", nextTrxnNo="1011399999", avcGreen=True)

    def approve_later():
        import time

        for _ in range(40):
            if engine.state == EngineState.AWAITING_CONFIRM_APPROVAL:
                engine.provide_confirm_approval(True)
                return
            time.sleep(0.05)

    t = threading.Thread(target=approve_later, daemon=True)
    t.start()
    rec = engine.process_single_cycle(mode=AutomationMode.ASSISTED)
    t.join(timeout=3.0)
    assert rec is not None
    assert rec.audit_result == "SUCCESS"
    assert client.page.locator("#lblTrxnNo").inner_text() == "1011399999"

