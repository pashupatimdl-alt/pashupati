"""Configurable priority-based Audit Decision Engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Mapping

from config.settings import AuditSettings, SafetySettings
from detection.button_detector import ButtonState, ButtonStatusResult


class DecisionAction(str, Enum):
    """Possible outcomes of evaluating TollXpert audit button states."""

    SELECT_AVC_CLASS = "SELECT_AVC_CLASS"
    SELECT_TC_CLASS = "SELECT_TC_CLASS"
    SELECT_FAKE_VIOLATION = "SELECT_FAKE_VIOLATION"
    WAIT_NO_GREEN = "WAIT_NO_GREEN"
    PAUSE_MULTIPLE_GREEN = "PAUSE_MULTIPLE_GREEN"
    PAUSE_LOW_CONFIDENCE = "PAUSE_LOW_CONFIDENCE"


ACTION_MAP = {
    "avc_class": DecisionAction.SELECT_AVC_CLASS,
    "tc_class": DecisionAction.SELECT_TC_CLASS,
    "fake_violation": DecisionAction.SELECT_FAKE_VIOLATION,
}


@dataclass
class AuditDecision:
    """Structured decision output with rationale and confidence details."""

    action: DecisionAction
    target_button: str = ""
    reason: str = ""
    green_buttons: list[str] = field(default_factory=list)
    requires_operator_review: bool = False
    simulated_steps: list[str] = field(default_factory=list)


class DecisionEngine:
    """Evaluates AVC Class, TC Class, and Fake Violation states under strict safety rules."""

    def __init__(self, audit_settings: AuditSettings, safety_settings: SafetySettings) -> None:
        self.audit_settings = audit_settings
        self.safety_settings = safety_settings

    def decide(self, buttons: Mapping[str, ButtonStatusResult]) -> AuditDecision:
        """Evaluate buttons strictly in priority order: AVC Class -> TC Class -> Fake Violation."""
        priority_keys = [
            k for k in self.audit_settings.audit_priority if k in ACTION_MAP
        ]
        if not priority_keys:
            priority_keys = ["avc_class", "tc_class", "fake_violation"]

        threshold = float(self.audit_settings.detection_confidence_threshold)

        # Optional safety override if operator explicitly enabled pause_on_multiple_green
        if self.safety_settings.pause_on_multiple_green:
            multi_green = [
                k
                for k in priority_keys
                if (res := buttons.get(k)) is not None
                and res.is_actionable_green
                and res.confidence >= threshold
            ]
            if len(multi_green) > 1:
                return AuditDecision(
                    action=DecisionAction.PAUSE_MULTIPLE_GREEN,
                    green_buttons=multi_green,
                    reason=(
                        f"Multiple action buttons are green simultaneously ({', '.join(multi_green)}). "
                        "Pausing for operator review."
                    ),
                    requires_operator_review=True,
                )

        # Strict sequential priority evaluation (Rule 1 -> Rule 2 -> Rule 3 -> Rule 5)
        for key in priority_keys:
            res = buttons.get(key)
            if res is None:
                continue

            if res.is_actionable_green:
                if res.confidence < threshold:
                    return AuditDecision(
                        action=DecisionAction.PAUSE_LOW_CONFIDENCE,
                        target_button=key,
                        reason=(
                            f"Button '{key}' appears green with confidence {res.confidence:.2f} "
                            f"below threshold {threshold:.2f}. Pausing for safety."
                        ),
                        requires_operator_review=True,
                    )

                action = ACTION_MAP[key]
                return AuditDecision(
                    action=action,
                    target_button=key,
                    green_buttons=[key],
                    reason=f"Selected '{key}' according to strict priority order.",
                    requires_operator_review=False,
                    simulated_steps=self._build_simulated_steps(key),
                )

            if res.state == ButtonState.GREEN and res.confidence < threshold:
                return AuditDecision(
                    action=DecisionAction.PAUSE_LOW_CONFIDENCE,
                    target_button=key,
                    reason=(
                        f"Button '{key}' appears green with confidence {res.confidence:.2f} "
                        f"below threshold {threshold:.2f}. Pausing for safety."
                    ),
                    requires_operator_review=True,
                )

        # Rule 6: None of the three buttons is green
        return AuditDecision(
            action=DecisionAction.WAIT_NO_GREEN,
            reason="Waiting for Green Audit Button",
            requires_operator_review=False,
        )

    @staticmethod
    def _build_simulated_steps(chosen: str) -> list[str]:
        if chosen == "avc_class":
            return [
                "Checking AVC Class -> AVC Class Green Detected",
                "Click AVC Class -> AVC Class Selected",
                "Check for 'Do you want to convert into cash transaction?' and click NO if shown",
                "Click Confirm once -> Confirm Button Clicked",
                "Wait for Next Transaction Loaded",
            ]
        if chosen == "tc_class":
            return [
                "Checking TC Class -> TC Class Green Detected",
                "Click TC Class -> TC Class Selected",
                "Click Confirm once -> Confirm Button Clicked",
                "Wait for Next Transaction Loaded",
            ]
        return [
            "Fake Violation Green Detected",
            "Click Fake Violation",
            "Verify 'Are you sure to make this transaction as fake violation?' and click YES",
            "Wait for Audit Completed and Next Transaction Loaded",
        ]
