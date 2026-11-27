"""Unit tests for DecisionEngine covering Rules 1, 2, 3, 5, 6 and Tests A, C, D, E, F."""

from audit.decision_engine import DecisionAction, DecisionEngine
from config.settings import AuditSettings, SafetySettings
from detection.button_detector import ButtonState, ButtonStatusResult
from detection.color_detector import DetectedColor


def _btn(name: str, state: ButtonState, confidence: float = 0.92) -> ButtonStatusResult:
    color = {
        ButtonState.GREEN: DetectedColor.GREEN,
        ButtonState.GREY: DetectedColor.GREY,
        ButtonState.ORANGE: DetectedColor.ORANGE,
        ButtonState.RED: DetectedColor.RED,
        ButtonState.DISABLED: DetectedColor.GREY,
        ButtonState.SELECTED: DetectedColor.GREEN,
        ButtonState.UNAVAILABLE: DetectedColor.UNKNOWN,
    }[state]
    return ButtonStatusResult(
        name=name,
        state=state,
        detected_color=color,
        is_enabled=(state == ButtonState.GREEN),
        is_selected=(state == ButtonState.SELECTED),
        is_visible=(state != ButtonState.UNAVAILABLE),
        confidence=confidence,
        source="mock",
    )


def test_a_avc_green_selects_avc():
    engine = DecisionEngine(AuditSettings(), SafetySettings())
    buttons = {
        "avc_class": _btn("avc_class", ButtonState.GREEN),
        "tc_class": _btn("tc_class", ButtonState.GREY),
        "fake_violation": _btn("fake_violation", ButtonState.GREY),
    }
    decision = engine.decide(buttons)
    assert decision.action == DecisionAction.SELECT_AVC_CLASS
    assert decision.target_button == "avc_class"
    assert not decision.requires_operator_review


def test_c_avc_grey_tc_green_selects_tc():
    engine = DecisionEngine(AuditSettings(), SafetySettings())
    buttons = {
        "avc_class": _btn("avc_class", ButtonState.GREY),
        "tc_class": _btn("tc_class", ButtonState.GREEN),
        "fake_violation": _btn("fake_violation", ButtonState.GREY),
    }
    decision = engine.decide(buttons)
    assert decision.action == DecisionAction.SELECT_TC_CLASS
    assert decision.target_button == "tc_class"


def test_d_avc_and_tc_grey_fake_violation_green_selects_fake_violation():
    engine = DecisionEngine(AuditSettings(), SafetySettings())
    buttons = {
        "avc_class": _btn("avc_class", ButtonState.GREY),
        "tc_class": _btn("tc_class", ButtonState.GREY),
        "fake_violation": _btn("fake_violation", ButtonState.GREEN),
    }
    decision = engine.decide(buttons)
    assert decision.action == DecisionAction.SELECT_FAKE_VIOLATION
    assert decision.target_button == "fake_violation"


def test_e_all_three_grey_waits_without_clicking():
    engine = DecisionEngine(AuditSettings(), SafetySettings())
    buttons = {
        "avc_class": _btn("avc_class", ButtonState.GREY),
        "tc_class": _btn("tc_class", ButtonState.GREY),
        "fake_violation": _btn("fake_violation", ButtonState.GREY),
    }
    decision = engine.decide(buttons)
    assert decision.action == DecisionAction.WAIT_NO_GREEN
    assert decision.target_button == ""
    assert decision.reason == "Waiting for Green Audit Button"


def test_f_avc_and_tc_both_green_gives_avc_strict_priority():
    engine = DecisionEngine(AuditSettings(), SafetySettings())
    buttons = {
        "avc_class": _btn("avc_class", ButtonState.GREEN),
        "tc_class": _btn("tc_class", ButtonState.GREEN),
        "fake_violation": _btn("fake_violation", ButtonState.GREEN),
    }
    decision = engine.decide(buttons)
    assert decision.action == DecisionAction.SELECT_AVC_CLASS
    assert decision.target_button == "avc_class"
    assert not decision.requires_operator_review


def test_optional_pause_on_multiple_green_when_explicitly_enabled():
    engine = DecisionEngine(AuditSettings(), SafetySettings(pause_on_multiple_green=True))
    buttons = {
        "avc_class": _btn("avc_class", ButtonState.GREEN),
        "tc_class": _btn("tc_class", ButtonState.GREEN),
        "fake_violation": _btn("fake_violation", ButtonState.GREY),
    }
    decision = engine.decide(buttons)
    assert decision.action == DecisionAction.PAUSE_MULTIPLE_GREEN
    assert decision.requires_operator_review


def test_low_confidence_green_pauses_safely():
    audit_cfg = AuditSettings(detection_confidence_threshold=0.75)
    engine = DecisionEngine(audit_cfg, SafetySettings())
    buttons = {
        "avc_class": _btn("avc_class", ButtonState.GREEN, confidence=0.52),
        "tc_class": _btn("tc_class", ButtonState.GREY),
        "fake_violation": _btn("fake_violation", ButtonState.GREY),
    }
    decision = engine.decide(buttons)
    assert decision.action == DecisionAction.PAUSE_LOW_CONFIDENCE
    assert decision.requires_operator_review
