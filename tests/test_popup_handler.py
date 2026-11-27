"""Unit tests for PopupDetector & PopupHandler covering Scenarios 2, 4, 7, Error, and Session Expiry."""

from unittest.mock import MagicMock

from audit.popup_handler import PopupHandler
from config.selectors import SelectorConfig
from config.settings import PopupSettings
from detection.popup_detector import DetectedPopup, PopupDetector, PopupType


def _make_handler() -> tuple[PopupDetector, PopupHandler]:
    selectors = SelectorConfig()
    settings = PopupSettings()
    detector = PopupDetector(selectors, settings)
    handler = PopupHandler(detector, selectors, settings)
    return detector, handler


def test_classify_cash_popup():
    detector, _ = _make_handler()
    ptype = detector.classify_message("Do you want to convert into cash transaction?")
    assert ptype == PopupType.POPUP_A_CASH


def test_classify_fake_violation_popup():
    detector, _ = _make_handler()
    ptype = detector.classify_message("Are you sure to make this transaction as fake violation?")
    assert ptype == PopupType.POPUP_B_FAKE_VIOLATION


def test_error_mentioning_fake_violation_is_classified_as_error():
    detector, _ = _make_handler()
    ptype = detector.classify_message("Error: fake violation request failed")
    assert ptype == PopupType.POPUP_D_ERROR


def test_classify_unknown_popup():
    detector, _ = _make_handler()
    ptype = detector.classify_message("Maintenance window starting in 10 minutes")
    assert ptype == PopupType.POPUP_C_UNKNOWN


def test_classify_error_and_session_expired():
    detector, _ = _make_handler()
    assert detector.classify_message("Database error: unable to update record") == PopupType.POPUP_D_ERROR
    assert detector.classify_message("Your session has expired. Please login again.") == PopupType.POPUP_E_SESSION_EXPIRED


def test_2_cash_popup_clicks_no_on_native_dialog():
    _, handler = _make_handler()
    mock_client = MagicMock()
    mock_client.respond_native_dialog.return_value = (True, "Dismissed")
    popup = DetectedPopup(
        popup_type=PopupType.POPUP_A_CASH,
        message="Do you want to convert into cash transaction?",
        source="native_dialog",
        available_buttons=["YES", "NO"],
    )
    outcome = handler.handle_detected_popup(mock_client, popup)
    mock_client.respond_native_dialog.assert_called_once_with(accept=False)
    assert outcome.handled is True
    assert outcome.response_clicked == "NO"
    assert outcome.should_pause is False


def test_4_fake_violation_popup_clicks_yes_on_native_dialog():
    _, handler = _make_handler()
    mock_client = MagicMock()
    mock_client.respond_native_dialog.return_value = (True, "Accepted")
    popup = DetectedPopup(
        popup_type=PopupType.POPUP_B_FAKE_VIOLATION,
        message="Do you want to mark this transaction as fake violation?",
        source="native_dialog",
        available_buttons=["YES", "NO"],
    )
    outcome = handler.handle_detected_popup(mock_client, popup)
    mock_client.respond_native_dialog.assert_called_once_with(accept=True)
    assert outcome.handled is True
    assert outcome.response_clicked == "YES"


def test_7_unknown_popup_never_clicks_and_pauses():
    _, handler = _make_handler()
    mock_client = MagicMock()
    popup = DetectedPopup(
        popup_type=PopupType.POPUP_C_UNKNOWN,
        message="Are you sure you want to delete this?",
        source="native_dialog",
        available_buttons=["YES", "NO"],
    )
    outcome = handler.handle_detected_popup(mock_client, popup)
    mock_client.respond_native_dialog.assert_not_called()
    assert outcome.handled is False
    assert outcome.should_pause is True
