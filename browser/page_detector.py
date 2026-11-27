"""Detects TollXpert page state: Audit Transaction ready, loading, session expired, or network failure."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

from config.selectors import SelectorConfig
from .playwright_client import PlaywrightClient


class PageStatus(str, Enum):
    """Possible high-level states of the connected browser page."""

    DISCONNECTED = "DISCONNECTED"
    NETWORK_DISCONNECTED = "NETWORK_DISCONNECTED"
    PAGE_LOADING = "PAGE_LOADING"
    NAVIGATION_FAILED = "NAVIGATION_FAILED"
    SESSION_EXPIRED = "SESSION_EXPIRED"
    LOGIN_REQUIRED = "LOGIN_REQUIRED"
    AUDIT_PAGE_READY = "AUDIT_PAGE_READY"
    UNEXPECTED_SCREEN = "UNEXPECTED_SCREEN"


@dataclass
class PageState:
    """Detailed snapshot of the current browser page state."""

    status: PageStatus
    url: str = ""
    title: str = ""
    plaza_name: str = ""
    message: str = ""
    is_stable: bool = False


class PageDetector:
    """Inspects Playwright DOM to verify whether TollXpert Audit Transaction is open and healthy."""

    SESSION_EXPIRED_KEYWORDS = (
        "session expired",
        "session timed out",
        "your session has expired",
        "please log in again",
        "please login again",
        "unauthorized",
        "token expired",
    )

    def __init__(self, client: PlaywrightClient, selectors: SelectorConfig) -> None:
        self.client = client
        self.selectors = selectors

    def detect(self) -> PageState:
        """Inspect current page and return structured PageState."""
        if not self.client.is_connected:
            return PageState(
                status=PageStatus.DISCONNECTED,
                message="Microsoft Edge is not connected.",
            )

        online, net_msg = self.client.is_network_online()
        if not online:
            return PageState(
                status=PageStatus.NETWORK_DISCONNECTED,
                url=self._safe_url(),
                message=net_msg,
            )

        if self.client.last_http_status and self.client.last_http_status >= 400:
            return PageState(
                status=PageStatus.NAVIGATION_FAILED,
                url=self._safe_url(),
                message=f"HTTP error {self.client.last_http_status} while loading page.",
            )

        page = self.client.page
        try:
            snapshot = page.evaluate(
                """() => ({
                    readyState: document.readyState,
                    url: window.location.href,
                    title: document.title || '',
                    bodyText: (document.body && document.body.innerText || '').slice(0, 4000)
                })"""
            )
        except Exception as exc:
            return PageState(
                status=PageStatus.NAVIGATION_FAILED,
                url=self._safe_url(),
                message=f"Page DOM unavailable during navigation or reload: {exc}",
            )

        url = snapshot.get("url", "")
        title = snapshot.get("title", "")
        ready_state = snapshot.get("readyState", "")
        body_text = snapshot.get("bodyText", "")
        body_lower = body_text.lower()

        if ready_state == "loading":
            return PageState(
                status=PageStatus.PAGE_LOADING,
                url=url,
                title=title,
                message="Page is still loading.",
            )

        # Check session expiration phrases first
        for kw in self.SESSION_EXPIRED_KEYWORDS:
            if kw in body_lower:
                return PageState(
                    status=PageStatus.SESSION_EXPIRED,
                    url=url,
                    title=title,
                    message=f"Session expired detected ('{kw}'). Please log in manually in Edge.",
                )

        # Check login screen indicators (password field / login button without Audit Transaction view)
        has_audit_markers = self._has_audit_transaction_markers(page, body_lower)
        if not has_audit_markers and self._has_login_form(page):
            return PageState(
                status=PageStatus.LOGIN_REQUIRED,
                url=url,
                title=title,
                message="TollXpert login screen detected. Please log in manually and open Audit Transaction.",
            )

        if has_audit_markers:
            plaza_name = self._extract_plaza_name(page, body_text)
            return PageState(
                status=PageStatus.AUDIT_PAGE_READY,
                url=url,
                title=title,
                plaza_name=plaza_name,
                message="Audit Transaction page detected and stable.",
                is_stable=(ready_state == "complete"),
            )

        return PageState(
            status=PageStatus.UNEXPECTED_SCREEN,
            url=url,
            title=title,
            message="Connected page is not the Audit Transaction screen.",
        )

    def _safe_url(self) -> str:
        try:
            return self.client.page.url if self.client.page else ""
        except Exception:
            return ""

    def _has_login_form(self, page: Any) -> bool:
        for sel in self.selectors.login_page_indicators:
            try:
                loc = page.locator(sel)
                if loc.count() > 0 and loc.first.is_visible():
                    return True
            except Exception:
                continue
        return False

    def _has_audit_transaction_markers(self, page: Any, body_lower: str) -> bool:
        has_heading = "audit transaction" in body_lower
        has_trxn_label = "trxn no" in body_lower or "transaction no" in body_lower
        has_audit_buttons = (
            "avc class" in body_lower
            and "tc class" in body_lower
            and "confirm" in body_lower
        )
        if has_heading and (has_trxn_label or has_audit_buttons):
            return True

        # Also check explicit button selectors
        matched_buttons = 0
        for key in ("avc_class", "tc_class", "confirm"):
            for sel in self.selectors.audit_buttons.get(key, []):
                try:
                    loc = page.locator(sel)
                    if loc.count() > 0 and loc.first.is_visible():
                        matched_buttons += 1
                        break
                except Exception:
                    continue
        return matched_buttons >= 2 and has_trxn_label

    def _extract_plaza_name(self, page: Any, body_text: str) -> str:
        for sel in self.selectors.plaza_header_selectors:
            try:
                loc = page.locator(sel)
                if loc.count() > 0:
                    txt = (loc.first.inner_text() or "").strip()
                    if "TOLL PLAZA" in txt.upper():
                        for line in txt.splitlines():
                            if "TOLL PLAZA" in line.upper():
                                return line.strip()
                        return txt[:80]
            except Exception:
                continue
        for line in body_text.splitlines():
            if "TOLL PLAZA" in line.upper():
                return line.strip()
        return ""
