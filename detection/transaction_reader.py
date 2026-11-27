"""Extracts Transaction Details, AVC Details, and WIM Details from TollXpert Audit screen."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from browser.playwright_client import PlaywrightClient
from config.selectors import SelectorConfig
from .color_detector import ColorDetector
from .ocr_engine import OcrEngine


@dataclass
class TransactionData:
    """Complete structured snapshot of the currently loaded TollXpert transaction."""

    # Transaction Details
    transaction_number: str = ""
    transaction_datetime: str = ""
    vehicle_number: str = ""
    vehicle_class: str = ""
    amount: str = ""
    lane_number: str = ""
    shift: str = ""
    payment_method: str = ""
    transaction_mode: str = ""

    # AVC Details
    avc_transaction_number: str = ""
    avc_class: str = ""
    axle_count: str = ""
    discrepancy: str = ""

    # WIM Details
    overloaded_status: str = ""
    total_weight: str = ""
    axle_weight: str = ""
    penalty_type: str = ""
    wim_amount: str = ""
    paid_status: str = ""

    # Page Summary Counters
    total_transactions: str = ""
    audited_transactions: str = ""
    plaza_name: str = ""
    extraction_source: str = "dom"
    raw_fields: dict[str, str] = field(default_factory=dict)

    @property
    def is_valid(self) -> bool:
        return bool(self.transaction_number.strip())


class TransactionReader:
    """Reads all Audit Transaction fields using DOM selectors with label/OCR fallback."""

    def __init__(
        self,
        selectors: SelectorConfig,
        ocr_engine: OcrEngine | None = None,
    ) -> None:
        self.selectors = selectors
        self.ocr_engine = ocr_engine

    def read(
        self,
        client: PlaywrightClient,
        *,
        use_ocr_fallback: bool = True,
    ) -> TransactionData:
        """Read current transaction details from the active TollXpert browser page."""
        data = TransactionData()
        if not client.is_connected:
            return data

        page = client.page

        # 1. Primary configured DOM selectors
        for attr, sel_list in self.selectors.transaction_fields.items():
            setattr(data, attr, self._read_first_selector(page, sel_list))

        for attr, sel_list in self.selectors.avc_fields.items():
            setattr(data, attr, self._read_first_selector(page, sel_list))

        for attr, sel_list in self.selectors.wim_fields.items():
            setattr(data, attr, self._read_first_selector(page, sel_list))

        for attr, sel_list in self.selectors.summary_counters.items():
            setattr(data, attr, self._read_first_selector(page, sel_list))

        # 2. Label-value table/grid fallback in DOM if any key fields are missing
        if not data.transaction_number:
            label_map = self._scan_label_value_pairs(page)
            data.raw_fields = label_map
            data.transaction_number = data.transaction_number or self._lookup(
                label_map, ("trxn no", "transaction no", "transaction number")
            )
            data.transaction_datetime = data.transaction_datetime or self._lookup(
                label_map, ("date & time", "transaction date")
            )
            data.vehicle_number = data.vehicle_number or self._lookup(
                label_map, ("vehicle no", "vehicle number")
            )
            data.vehicle_class = data.vehicle_class or self._lookup(
                label_map, ("tc class", "vehicle class")
            )
            data.amount = data.amount or self._lookup(label_map, ("amount",))
            data.lane_number = data.lane_number or self._lookup(label_map, ("lane no", "lane"))
            data.shift = data.shift or self._lookup(label_map, ("shift",))
            data.payment_method = data.payment_method or self._lookup(
                label_map, ("payment method",)
            )
            data.transaction_mode = data.transaction_mode or self._lookup(
                label_map, ("trxn mode", "transaction mode")
            )
            data.avc_transaction_number = data.avc_transaction_number or self._lookup(
                label_map, ("avc trxn no", "avc transaction")
            )
            data.avc_class = data.avc_class or self._lookup(label_map, ("avc class",))
            data.axle_count = data.axle_count or self._lookup(label_map, ("axle count",))
            data.total_weight = data.total_weight or self._lookup(
                label_map, ("total-weight", "total weight")
            )
            data.paid_status = data.paid_status or self._lookup(label_map, ("paid status",))

        # 3. OCR fallback if DOM failed to yield a transaction number
        if not data.transaction_number and use_ocr_fallback and self.ocr_engine and self.ocr_engine.is_available:
            png = client.capture_screenshot_bytes()
            if png:
                bgr = ColorDetector.decode_png(png)
                ocr_text = self.ocr_engine.extract_text(bgr)
                if ocr_text:
                    data.extraction_source = "ocr"
                    self._parse_ocr_text(ocr_text, data)

        return data

    @staticmethod
    def _read_first_selector(page: Any, selectors: list[str]) -> str:
        for sel in selectors:
            try:
                loc = page.locator(sel)
                if loc.count() == 0:
                    continue
                el = loc.first
                tag = el.evaluate("n => n.tagName.toLowerCase()")
                if tag == "input":
                    input_type = (el.get_attribute("type") or "").lower()
                    if input_type == "checkbox":
                        return "Yes" if el.is_checked() else "No"
                    val = (el.input_value() or "").strip()
                    if val:
                        return val
                txt = (el.inner_text() or "").strip()
                if txt:
                    return txt
            except Exception:
                continue
        return ""

    @staticmethod
    def _scan_label_value_pairs(page: Any) -> dict[str, str]:
        """Extract 'Label | Value' or 'Label: Value' pairs from page text."""
        try:
            text = page.evaluate("() => (document.body && document.body.innerText) || ''")
        except Exception:
            return {}
        pairs: dict[str, str] = {}
        for line in (text or "").splitlines():
            clean = line.strip()
            if "|" in clean:
                parts = [p.strip() for p in clean.split("|") if p.strip()]
                if len(parts) >= 2:
                    pairs[parts[0].lower().rstrip(":")] = parts[1]
            elif ":" in clean:
                k, _, v = clean.partition(":")
                if k.strip() and v.strip():
                    pairs[k.strip().lower()] = v.strip()
        return pairs

    @staticmethod
    def _lookup(mapping: dict[str, str], keys: tuple[str, ...]) -> str:
        for k in keys:
            for mk, mv in mapping.items():
                if k in mk:
                    return mv
        return ""

    @staticmethod
    def _parse_ocr_text(text: str, data: TransactionData) -> None:
        m_trxn = re.search(r"Trxn\s*No\s*[:|]?\s*(\d{5,})", text, re.IGNORECASE)
        if m_trxn:
            data.transaction_number = m_trxn.group(1)
        m_veh = re.search(r"Vehicle\s*No\.?\s*[:|]?\s*([A-Z0-9-]+)", text, re.IGNORECASE)
        if m_veh:
            data.vehicle_number = m_veh.group(1)
        m_avc = re.search(r"AVC\s*Class\s*[:|]?\s*([A-Za-z0-9 ]+)", text, re.IGNORECASE)
        if m_avc:
            data.avc_class = m_avc.group(1).strip()
        m_tc = re.search(r"TC\s*Class\s*[:|]?\s*([A-Za-z0-9 ]+)", text, re.IGNORECASE)
        if m_tc:
            data.vehicle_class = m_tc.group(1).strip()
