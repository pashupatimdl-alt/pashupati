"""Playwright browser client for Microsoft Edge and Chromium automation.

Provides synchronous thread-safe wrappers around Playwright's sync API
designed to run inside a dedicated worker thread so the PySide6 GUI never freezes.
"""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from config.settings import BrowserSettings
from .edge_manager import EdgeManager


@dataclass
class PendingNativeDialog:
    """Represents an active native browser alert/confirm/prompt dialog."""

    dialog_type: str
    message: str
    timestamp: float
    _dialog_obj: Any = None


class PlaywrightClient:
    """Manages Playwright lifecycle, Edge connection, DOM queries, and screenshots."""

    def __init__(self, settings: BrowserSettings) -> None:
        self.settings = settings
        self.edge_manager = EdgeManager(settings)
        self._lock = threading.RLock()
        self._pw: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._page: Any = None
        self._connected: bool = False
        self._connection_mode: str = ""
        self._pending_dialog: Optional[PendingNativeDialog] = None
        self._last_network_error: str = ""
        self._last_http_status: int | None = None
        self._on_status_callback: Optional[Callable[[str], None]] = None

    @property
    def is_connected(self) -> bool:
        with self._lock:
            return self._connected and self._page is not None and not self._page.is_closed()

    @property
    def page(self) -> Any:
        return self._page

    @property
    def last_network_error(self) -> str:
        return self._last_network_error

    @property
    def last_http_status(self) -> int | None:
        return self._last_http_status

    def set_status_callback(self, callback: Callable[[str], None]) -> None:
        self._on_status_callback = callback

    def _emit_status(self, msg: str) -> None:
        if self._on_status_callback:
            self._on_status_callback(msg)

    def connect(self, mode: str | None = None) -> tuple[bool, str]:
        """Connect to Microsoft Edge via CDP attachment or dedicated persistent context."""
        from playwright.sync_api import sync_playwright

        selected_mode = mode or self.settings.connection_mode
        with self._lock:
            self.disconnect()
            try:
                self._pw = sync_playwright().start()
            except Exception as exc:
                return False, f"Failed to initialize Playwright: {exc}"

            if selected_mode == "attach_cdp":
                ok, probe_msg = self.edge_manager.probe_cdp_endpoint(self.settings.cdp_endpoint)
                if not ok:
                    self._cleanup_pw()
                    return False, probe_msg
                try:
                    self._browser = self._pw.chromium.connect_over_cdp(
                        self.settings.cdp_endpoint,
                        timeout=self.settings.connection_timeout_ms,
                    )
                    contexts = self._browser.contexts
                    self._context = contexts[0] if contexts else self._browser.new_context()
                    pages = self._context.pages
                    self._page = pages[0] if pages else self._context.new_page()
                    self._attach_page_listeners(self._page)
                    self._connected = True
                    self._connection_mode = "attach_cdp"
                    return True, f"Attached to Microsoft Edge via CDP ({self.settings.cdp_endpoint})"
                except Exception as exc:
                    self._cleanup_pw()
                    return False, f"CDP attachment failed: {exc}"

            # Dedicated persistent Edge automation session
            profile_dir = self.edge_manager.ensure_profile_dir()
            exe_path = self.edge_manager.resolve_edge_executable()
            launch_kwargs: dict[str, Any] = {
                "user_data_dir": str(profile_dir),
                "headless": False,
                "viewport": None,
                "args": [
                    "--no-first-run",
                    "--no-default-browser-check",
                ],
            }
            if exe_path:
                launch_kwargs["executable_path"] = exe_path
            else:
                # Try Playwright's msedge channel first, then default bundled chromium
                launch_kwargs["channel"] = "msedge"

            try:
                self._context = self._pw.chromium.launch_persistent_context(**launch_kwargs)
            except Exception as primary_exc:
                # Fallback to bundled Chromium if Edge is not installed on dev machine
                if "channel" in launch_kwargs or "executable_path" in launch_kwargs:
                    try:
                        fallback_kwargs = {
                            "user_data_dir": str(profile_dir),
                            "headless": bool(os.environ.get("TOLLXPERT_HEADLESS", "")),
                            "viewport": {"width": 1366, "height": 768},
                        }
                        self._context = self._pw.chromium.launch_persistent_context(**fallback_kwargs)
                    except Exception as fallback_exc:
                        self._cleanup_pw()
                        return False, (
                            f"Failed to launch Microsoft Edge ({primary_exc}) "
                            f"and Chromium fallback ({fallback_exc})."
                        )
                else:
                    self._cleanup_pw()
                    return False, f"Failed to launch browser: {primary_exc}"

            pages = self._context.pages
            self._page = pages[0] if pages else self._context.new_page()
            self._attach_page_listeners(self._page)
            self._connected = True
            self._connection_mode = "launch_dedicated"
            browser_label = "Microsoft Edge" if exe_path else "Browser (Chromium/Edge)"
            return True, f"Connected dedicated {browser_label} session (profile: {profile_dir})"

    def connect_headless_for_test(self) -> tuple[bool, str]:
        """Launch headless Chromium (or installed Edge/Chrome) for automated testing."""
        from playwright.sync_api import sync_playwright

        with self._lock:
            self.disconnect()
            self._pw = sync_playwright().start()
            try:
                self._browser = self._pw.chromium.launch(headless=True)
            except Exception:
                fallback_exes = [
                    self.edge_manager.resolve_edge_executable(),
                    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                ]
                launched = False
                for exe in fallback_exes:
                    if exe and os.path.exists(exe):
                        try:
                            self._browser = self._pw.chromium.launch(
                                executable_path=exe, headless=True
                            )
                            launched = True
                            break
                        except Exception:
                            continue
                if not launched:
                    self._cleanup_pw()
                    raise
            self._context = self._browser.new_context(viewport={"width": 1366, "height": 768})
            self._page = self._context.new_page()
            self._attach_page_listeners(self._page)
            self._connected = True
            self._connection_mode = "headless_test"
            return True, "Connected headless test browser"

    def _attach_page_listeners(self, page: Any) -> None:
        self._pending_dialog = None
        self._last_network_error = ""
        self._last_http_status = None

        def on_dialog(dialog: Any) -> None:
            self._pending_dialog = PendingNativeDialog(
                dialog_type=getattr(dialog, "type", "confirm"),
                message=getattr(dialog, "message", ""),
                timestamp=time.time(),
                _dialog_obj=dialog,
            )
            self._emit_status(f"Native browser dialog detected: {self._pending_dialog.message}")

        def on_request_failed(req: Any) -> None:
            failure = getattr(req, "failure", "")
            if failure and req.is_navigation_request():
                self._last_network_error = str(failure)

        def on_response(resp: Any) -> None:
            try:
                if resp.request.is_navigation_request():
                    self._last_http_status = int(resp.status)
            except Exception:
                pass

        page.on("dialog", on_dialog)
        page.on("requestfailed", on_request_failed)
        page.on("response", on_response)

    def disconnect(self) -> None:
        """Close Playwright session cleanly (without altering user's default Edge)."""
        with self._lock:
            self._connected = False
            self._pending_dialog = None
            try:
                if self._context and self._connection_mode != "attach_cdp":
                    self._context.close()
            except Exception:
                pass
            try:
                if self._browser:
                    self._browser.close()
            except Exception:
                pass
            self._cleanup_pw()

    def _cleanup_pw(self) -> None:
        self._page = None
        self._context = None
        self._browser = None
        if self._pw:
            try:
                self._pw.stop()
            except Exception:
                pass
            self._pw = None

    def navigate(self, url: str) -> tuple[bool, str]:
        """Navigate the active page to the given TollXpert URL."""
        if not self.is_connected:
            return False, "Browser is not connected."
        target = url.strip()
        if not target:
            return False, "TollXpert URL is empty."
        if not target.startswith(("http://", "https://", "file://")):
            target = f"http://{target}"

        self._last_network_error = ""
        self._last_http_status = None
        try:
            resp = self._page.goto(
                target,
                wait_until="domcontentloaded",
                timeout=self.settings.page_load_timeout_ms,
            )
            if resp is not None:
                self._last_http_status = int(resp.status)
                if resp.status >= 500:
                    return False, f"TollXpert server returned HTTP {resp.status}"
            return True, f"Opened {self._page.url}"
        except Exception as exc:
            self._last_network_error = str(exc)
            return False, f"Navigation failed for {target}: {exc}"

    def select_active_audit_page(self, url_hint: str = "", title_hint: str = "Audit") -> bool:
        """Switch active page reference if operator opened Audit Transaction in a new tab."""
        if not self._context:
            return False
        pages = [p for p in self._context.pages if not p.is_closed()]
        for p in pages:
            try:
                url = p.url or ""
                title = p.title() or ""
                if (url_hint and url_hint.lower() in url.lower()) or title_hint.lower() in title.lower():
                    if p != self._page:
                        self._page = p
                        self._attach_page_listeners(p)
                    return True
            except Exception:
                continue
        if pages and (self._page is None or self._page.is_closed()):
            self._page = pages[-1]
            self._attach_page_listeners(self._page)
            return True
        return False

    def get_pending_native_dialog(self) -> Optional[PendingNativeDialog]:
        return self._pending_dialog

    def respond_native_dialog(self, accept: bool) -> tuple[bool, str]:
        """Accept (YES/OK) or dismiss (NO/Cancel) a pending native browser dialog."""
        dlg = self._pending_dialog
        if not dlg or dlg._dialog_obj is None:
            return False, "No pending native dialog."
        try:
            if accept:
                dlg._dialog_obj.accept()
            else:
                dlg._dialog_obj.dismiss()
            msg = dlg.message
            self._pending_dialog = None
            return True, f"Native dialog {'accepted' if accept else 'dismissed'}: {msg}"
        except Exception as exc:
            self._pending_dialog = None
            return False, f"Failed to respond to native dialog: {exc}"

    def capture_screenshot_bytes(self) -> Optional[bytes]:
        """Capture PNG screenshot bytes of the current viewport."""
        if not self.is_connected:
            return None
        try:
            return self._page.screenshot(type="png")
        except Exception:
            return None

    def save_screenshot(self, output_path: str | Path) -> Optional[Path]:
        """Save a PNG screenshot to disk for debugging or calibration."""
        data = self.capture_screenshot_bytes()
        if data is None:
            return None
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target

    def get_viewport_size(self) -> tuple[int, int]:
        if not self.is_connected:
            return (1366, 768)
        try:
            dims = self._page.evaluate(
                "() => ({ w: window.innerWidth || 1366, h: window.innerHeight || 768 })"
            )
            return int(dims["w"]), int(dims["h"])
        except Exception:
            return (1366, 768)

    def inspect_dom_snapshot(self) -> dict[str, Any]:
        """Inspect live DOM buttons, inputs, headings, and dialogs for selector calibration."""
        if not self.is_connected:
            return {"error": "Browser not connected"}
        try:
            return self._page.evaluate(
                """() => {
                    const buttons = Array.from(document.querySelectorAll('button, input[type=button], input[type=submit], a.btn'))
                        .map(el => {
                            const rect = el.getBoundingClientRect();
                            const style = window.getComputedStyle(el);
                            return {
                                tag: el.tagName,
                                id: el.id || '',
                                name: el.name || '',
                                classes: el.className || '',
                                text: (el.innerText || el.value || '').trim(),
                                disabled: !!el.disabled || el.getAttribute('aria-disabled') === 'true',
                                backgroundColor: style.backgroundColor,
                                color: style.color,
                                visible: rect.width > 0 && rect.height > 0,
                                rect: { x: Math.round(rect.x), y: Math.round(rect.y), w: Math.round(rect.width), h: Math.round(rect.height) }
                            };
                        });
                    const headings = Array.from(document.querySelectorAll('h1,h2,h3,.page-title,.panel-title'))
                        .map(el => (el.innerText || '').trim())
                        .filter(Boolean);
                    return {
                        url: window.location.href,
                        title: document.title,
                        readyState: document.readyState,
                        online: navigator.onLine,
                        headings: headings.slice(0, 20),
                        buttons: buttons
                    };
                }"""
            )
        except Exception as exc:
            return {"error": str(exc)}

    def is_network_online(self) -> tuple[bool, str]:
        """Check browser online state and detect Chrome/Edge network error pages."""
        if not self.is_connected:
            return False, "Browser disconnected"
        if self._last_network_error:
            return False, f"Network error: {self._last_network_error}"
        try:
            info = self._page.evaluate(
                """() => ({
                    online: navigator.onLine,
                    url: window.location.href,
                    bodyText: (document.body && document.body.innerText || '').slice(0, 500)
                })"""
            )
            url = info.get("url", "")
            body = info.get("bodyText", "").lower()
            if url.startswith("chrome-error://") or url.startswith("edge-error://"):
                return False, "Browser error page detected (network or host unreachable)."
            for marker in (
                "err_internet_disconnected",
                "err_connection_refused",
                "err_connection_timed_out",
                "err_name_not_resolved",
                "this site can't be reached",
                "hmm. we’re having trouble finding that site",
                "no internet",
            ):
                if marker in body:
                    return False, f"Network disconnection detected ({marker})."
            if info.get("online") is False:
                return False, "Browser reports navigator.onLine == false."
            return True, "Online"
        except Exception as exc:
            return False, f"Failed network check: {exc}"
