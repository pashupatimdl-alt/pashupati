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
        """Compute the next safe audit action from detected button states."""
        priority_keys = [
            k for k in self.audit_settings.audit_priority if k in ACTION_MAP
        ]
        if not priority_keys:
            priority_keys = ["avc_class", "tc_class", "fake_violation"]

        threshold = float(self.audit_settings.detection_confidence_threshold)

        green_candidates: list[str] = []
        low_confidence_green: list[tuple[str, float]] = []

        for key in priority_keys:
            res = buttons.get(key)
            if res is None:
                continue
            # Check if button appears green/enabled or explicitly green color
            if res.is_actionable_green:
                if res.confidence >= threshold:
                    green_candidates.append(key)
                else:
                    low_confidence_green.append((key, res.confidence))
            elif res.state == ButtonState.GREEN and res.confidence < threshold:
                low_confidence_green.append((key, res.confidence))

        if low_confidence_green and not green_candidates:
            btn, conf = low_confidence_green[0]
            return AuditDecision(
                action=DecisionAction.PAUSE_LOW_CONFIDENCE,
                target_button=btn,
                reason=(
                    f"Button '{btn}' appears green with confidence {conf:.2f} "
                    f"below threshold {threshold:.2f}. Pausing for safety."
                ),
                requires_operator_review=True,
            )

        if len(green_candidates) > 1 and self.safety_settings.pause_on_multiple_green:
            return AuditDecision(
                action=DecisionAction.PAUSE_MULTIPLE_GREEN,
                green_buttons=green_candidates,
                reason=(
                    f"Multiple action buttons are green simultaneously ({', '.join(green_candidates)}). "
                    "Pausing for operator review instead of guessing."
                ),
                requires_operator_review=True,
            )

        if len(green_candidates) == 0:
            return AuditDecision(
                action=DecisionAction.WAIT_NO_GREEN,
                reason="No configured audit action button (AVC Class / TC Class / Fake Violation) is green.",
                requires_operator_review=False,
            )

        # Follow configured priority order among eligible green candidates
        chosen = green_candidates[0]
        action = ACTION_MAP[chosen]
        simulated = self._build_simulated_steps(chosen)
        return AuditDecision(
            action=action,
            target_button=chosen,
            green_buttons=green_candidates,
            reason=f"Selected '{chosen}' based on priority rules and green state verification.",
            requires_operator_review=False,
            simulated_steps=simulated,
        )

    @staticmethod
    def _build_simulated_steps(chosen: str) -> list[str]:
        if chosen == "avc_class":
            return [
                "Verify transaction number stability",
                "Click AVC Class",
                "Check for cash conversion popup and click NO if shown",
                "Verify AVC selection applied",
                "Click Confirm once and verify transaction advances",
            ]
        if chosen == "tc_class":
            return [
                "Verify transaction number stability",
                "Click TC Class",
                "Verify TC selection applied",
                "Click Confirm once and verify transaction advances",
            ]
        return [
            "Verify transaction number stability",
            "Click Fake Violation",
            "Verify exact Fake Violation confirmation popup and click YES",
            "Verify selection applied and Confirm if required",
        ]
