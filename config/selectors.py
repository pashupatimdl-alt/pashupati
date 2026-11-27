"""Configurable DOM selectors and label mappings for TollXpert v3.0.0.2.

Note: Never assume fixed selectors on a live deployment without DOM inspection.
Each field provides an ordered list of candidate CSS/XPath selectors plus text
label fallbacks so the DOM inspector and reader can adapt cleanly across builds,
and operators can override any selector in selectors_override.json.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class SelectorConfig:
    """Configurable selector catalog for TollXpert Audit Transaction screen."""

    # Page identification markers
    audit_page_url_patterns: list[str] = field(
        default_factory=lambda: ["audit", "transaction", "mock_tollxpert"]
    )
    audit_page_heading_selectors: list[str] = field(
        default_factory=lambda: [
            "text=Audit Transaction",
            ".page-title",
            "h1, h2, h3, .panel-title, .header-title",
        ]
    )
    plaza_header_selectors: list[str] = field(
        default_factory=lambda: [
            "#plazaName",
            ".plaza-name",
            ".top-bar .plaza",
            "header",
        ]
    )
    login_page_indicators: list[str] = field(
        default_factory=lambda: [
            "input[type='password']",
            "button:has-text('Login')",
            "button:has-text('Sign In')",
            "input[value*='Login' i]",
            "text=Session Expired",
            "text=Please login",
        ]
    )

    # Summary counters
    summary_counters: dict[str, list[str]] = field(
        default_factory=lambda: {
            "total_transactions": [
                "#totalTransactions",
                "[data-field='total_transactions']",
                "xpath=//*[contains(text(),'Total Transactions')]/following-sibling::*[1]",
            ],
            "audited_transactions": [
                "#auditedTransactions",
                "[data-field='audited_transactions']",
                "xpath=//*[contains(text(),'Audited Transactions')]/following-sibling::*[1]",
            ],
        }
    )

    # Transaction Details fields
    transaction_fields: dict[str, list[str]] = field(
        default_factory=lambda: {
            "transaction_number": [
                "#lblTrxnNo",
                "#trxnNo",
                "[data-field='trxn_no']",
                "xpath=//*[normalize-space(text())='Trxn No' or contains(text(),'Trxn No')]/following-sibling::*[1]",
            ],
            "transaction_datetime": [
                "#lblDateTime",
                "#trxnDateTime",
                "[data-field='date_time']",
                "xpath=//*[contains(text(),'Date & Time')]/following-sibling::*[1]",
            ],
            "vehicle_number": [
                "#lblVehicleNo",
                "#vehicleNo",
                "[data-field='vehicle_no']",
                "xpath=//*[contains(text(),'Vehicle No')]/following-sibling::*[1]",
            ],
            "vehicle_class": [
                "#lblTCClass",
                "#tcClass",
                "[data-field='tc_class']",
                "xpath=//*[contains(text(),'TC Class')]/following-sibling::*[1]",
            ],
            "amount": [
                "#lblAmount",
                "#trxnAmount",
                "[data-field='amount']",
                "xpath=//*[normalize-space(text())='Amount' or contains(text(),'Amount')]/following-sibling::*[1]",
            ],
            "lane_number": [
                "#lblLaneNo",
                "#laneNo",
                "[data-field='lane_no']",
                "xpath=//*[contains(text(),'Lane No')]/following-sibling::*[1]",
            ],
            "shift": [
                "#lblShift",
                "#shift",
                "[data-field='shift']",
                "xpath=//*[normalize-space(text())='Shift' or contains(text(),'Shift')]/following-sibling::*[1]",
            ],
            "payment_method": [
                "#lblPaymentMethod",
                "#paymentMethod",
                "[data-field='payment_method']",
                "xpath=//*[contains(text(),'Payment Method')]/following-sibling::*[1]",
            ],
            "transaction_mode": [
                "#lblTrxnMode",
                "#trxnMode",
                "[data-field='trxn_mode']",
                "xpath=//*[contains(text(),'Trxn Mode')]/following-sibling::*[1]",
            ],
        }
    )

    # AVC Details fields
    avc_fields: dict[str, list[str]] = field(
        default_factory=lambda: {
            "avc_transaction_number": [
                "#lblAVCTrxnNo",
                "#avcTrxnNo",
                "[data-field='avc_trxn_no']",
                "xpath=//*[contains(text(),'AVC Trxn No')]/following-sibling::*[1]",
            ],
            "avc_class": [
                "#lblAVCClass",
                "#avcClass",
                "[data-field='avc_class']",
                "xpath=//*[contains(text(),'AVC Class')]/following-sibling::*[1]",
            ],
            "axle_count": [
                "#lblAxleCount",
                "#axleCount",
                "[data-field='axle_count']",
                "xpath=//*[contains(text(),'Axle Count')]/following-sibling::*[1]",
            ],
            "discrepancy": [
                "#chkDiscrepancy",
                "#avcDiscrepancy",
                "[data-field='discrepancy']",
                "xpath=//*[contains(text(),'Discrepancy')]/following-sibling::*[1]",
            ],
        }
    )

    # WIM Details fields
    wim_fields: dict[str, list[str]] = field(
        default_factory=lambda: {
            "overloaded_status": [
                "#chkOverloaded",
                "#wimOverloaded",
                "[data-field='overloaded']",
                "xpath=//*[contains(text(),'Overloaded')]/following-sibling::*[1]",
            ],
            "total_weight": [
                "#lblTotalWeight",
                "#wimTotalWeight",
                "[data-field='total_weight']",
                "xpath=//*[contains(text(),'Total-Weight') or contains(text(),'Total Weight')]/following-sibling::*[1]",
            ],
            "axle_weight": [
                "#lblAxleWeight",
                "#wimAxleWeight",
                "[data-field='axle_weight']",
                "xpath=//*[contains(text(),'Axle-Weight') or contains(text(),'Axle Weight')]/following-sibling::*[1]",
            ],
            "penalty_type": [
                "#lblPenaltyType",
                "#wimPenaltyType",
                "[data-field='penalty_type']",
                "xpath=//*[contains(text(),'Penalty Type')]/following-sibling::*[1]",
            ],
            "wim_amount": [
                "#lblWIMAmount",
                "#wimAmount",
                "[data-field='wim_amount']",
            ],
            "paid_status": [
                "#lblPaidStatus",
                "#wimPaidStatus",
                "[data-field='paid_status']",
                "xpath=//*[contains(text(),'Paid Status')]/following-sibling::*[1]",
            ],
        }
    )

    # Audit Control buttons
    audit_buttons: dict[str, list[str]] = field(
        default_factory=lambda: {
            "avc_class": [
                "#btnAVCClass",
                "[data-action='avc_class']",
                "button:has-text('AVC Class')",
                "input[type='button'][value*='AVC Class' i]",
                "a:has-text('AVC Class')",
            ],
            "tc_class": [
                "#btnTCClass",
                "[data-action='tc_class']",
                "button:has-text('TC Class')",
                "input[type='button'][value*='TC Class' i]",
                "a:has-text('TC Class')",
            ],
            "fake_violation": [
                "#btnFakeViolation",
                "[data-action='fake_violation']",
                "button:has-text('Fake Violation')",
                "input[type='button'][value*='Fake Violation' i]",
                "a:has-text('Fake Violation')",
            ],
            "confirm": [
                "#btnConfirm",
                "[data-action='confirm']",
                "button:has-text('Confirm')",
                "input[type='button'][value*='Confirm' i]",
                "a:has-text('Confirm')",
            ],
            "previous": [
                "#btnPrev",
                "[data-action='previous']",
                "button:has-text('Prev')",
                "input[type='button'][value*='Prev' i]",
                "a:has-text('Prev')",
            ],
            "next": [
                "#btnNext",
                "[data-action='next']",
                "button:has-text('Next')",
                "input[type='button'][value*='Next' i]",
                "a:has-text('Next')",
            ],
            "conv_ex_dr_mf": [
                "#btnConvEx",
                "[data-action='conv_ex_dr_mf']",
                "button:has-text('Conv. EX/DR/MF')",
            ],
        }
    )

    # Modal / Popup selectors
    popup_containers: list[str] = field(
        default_factory=lambda: [
            ".modal.show",
            ".modal.in",
            ".ui-dialog:visible",
            ".swal2-popup",
            "[role='dialog']:visible",
            "[role='alertdialog']:visible",
            "#popupOverlay.active",
            ".popup-dialog.open",
        ]
    )
    popup_message_selectors: list[str] = field(
        default_factory=lambda: [
            ".modal-body",
            ".ui-dialog-content",
            ".swal2-html-container",
            ".popup-message",
            "[data-popup-message]",
        ]
    )
    popup_yes_selectors: list[str] = field(
        default_factory=lambda: [
            "button:has-text('YES')",
            "button:has-text('Yes')",
            "input[value='YES' i]",
            ".swal2-confirm",
            "[data-popup-action='yes']",
        ]
    )
    popup_no_selectors: list[str] = field(
        default_factory=lambda: [
            "button:has-text('NO')",
            "button:has-text('No')",
            "input[value='NO' i]",
            ".swal2-cancel",
            "[data-popup-action='no']",
        ]
    )
    popup_ok_selectors: list[str] = field(
        default_factory=lambda: [
            "button:has-text('OK')",
            "button:has-text('Ok')",
            "button:has-text('Close')",
            "[data-popup-action='ok']",
        ]
    )

    def save(self, path: str | Path) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        return target

    @classmethod
    def load(cls, path: str | Path | None = None) -> "SelectorConfig":
        if not path:
            return cls()
        target = Path(path)
        if not target.exists():
            return cls()
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return cls(**{
                    k: v for k, v in raw.items() if k in cls.__dataclass_fields__
                })
        except (OSError, json.JSONDecodeError, TypeError):
            pass
        return cls()


DEFAULT_SELECTORS = SelectorConfig()
