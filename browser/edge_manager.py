"""Microsoft Edge launcher and CDP attachment helper.

Never modifies the user's existing default Edge profile or registry settings.
Supports either:
1. Attaching to a manually started Edge instance exposing CDP (--remote-debugging-port)
2. Launching a dedicated persistent-profile Edge automation window
"""

from __future__ import annotations

import os
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from config.settings import BrowserSettings, detect_default_edge_path


@dataclass
class EdgeConnectionInfo:
    """Result of an Edge discovery, launch, or CDP probe."""

    ok: bool
    mode: str
    message: str
    cdp_endpoint: str = ""
    executable_path: str = ""
    profile_dir: str = ""
    process_pid: int | None = None


class EdgeManager:
    """Manages Microsoft Edge executable discovery, CDP probing, and dedicated launches."""

    def __init__(self, settings: BrowserSettings) -> None:
        self.settings = settings
        self._launched_proc: Optional[subprocess.Popen] = None

    def resolve_edge_executable(self) -> str:
        """Return configured Edge executable or auto-detect installed binary."""
        configured = (self.settings.browser_executable_path or "").strip()
        if configured and os.path.exists(configured):
            return configured
        detected = detect_default_edge_path()
        if detected:
            return detected
        return ""

    def probe_cdp_endpoint(self, endpoint: str | None = None, timeout_sec: float = 2.0) -> tuple[bool, str]:
        """Check whether an Edge remote debugging endpoint is reachable."""
        target = (endpoint or self.settings.cdp_endpoint or "http://127.0.0.1:9222").rstrip("/")
        url = f"{target}/json/version"
        try:
            with urllib.request.urlopen(url, timeout=timeout_sec) as resp:
                if resp.status == 200:
                    return True, f"Edge CDP reachable at {target}"
                return False, f"Unexpected HTTP status {resp.status} from {url}"
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return False, (
                f"Cannot attach to existing Edge session at {target} ({exc}). "
                "Existing Edge windows without '--remote-debugging-port' cannot be attached "
                "for security reasons. Use 'Launch Dedicated Edge Session' or start Edge with "
                f"--remote-debugging-port={self.settings.cdp_port} --user-data-dir=<dedicated_folder>."
            )

    def ensure_profile_dir(self) -> Path:
        """Create and return the dedicated persistent Edge profile directory."""
        profile_path = Path(self.settings.browser_profile_dir).expanduser().resolve()
        profile_path.mkdir(parents=True, exist_ok=True)
        return profile_path

    def launch_dedicated_edge_process(self, start_url: str = "") -> EdgeConnectionInfo:
        """Launch a standalone Edge process with remote debugging on a dedicated profile."""
        exe_path = self.resolve_edge_executable()
        if not exe_path:
            return EdgeConnectionInfo(
                ok=False,
                mode="launch_dedicated",
                message=(
                    "Microsoft Edge executable was not found. "
                    "Please set the Edge executable path in Settings (msedge.exe on Windows)."
                ),
            )

        profile_dir = self.ensure_profile_dir()
        port = int(self.settings.cdp_port or 9222)
        endpoint = f"http://127.0.0.1:{port}"

        already_up, _ = self.probe_cdp_endpoint(endpoint, timeout_sec=1.0)
        if already_up:
            return EdgeConnectionInfo(
                ok=True,
                mode="attach_cdp",
                message=f"Dedicated Edge session already active at {endpoint}",
                cdp_endpoint=endpoint,
                executable_path=exe_path,
                profile_dir=str(profile_dir),
            )

        cmd = [
            exe_path,
            f"--remote-debugging-port={port}",
            f"--user-data-dir={profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        if start_url:
            cmd.append(start_url)

        try:
            self._launched_proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return EdgeConnectionInfo(
                ok=True,
                mode="launch_dedicated",
                message=f"Launched dedicated Microsoft Edge session (PID {self._launched_proc.pid})",
                cdp_endpoint=endpoint,
                executable_path=exe_path,
                profile_dir=str(profile_dir),
                process_pid=self._launched_proc.pid,
            )
        except OSError as exc:
            return EdgeConnectionInfo(
                ok=False,
                mode="launch_dedicated",
                message=f"Failed to launch Microsoft Edge: {exc}",
                executable_path=exe_path,
                profile_dir=str(profile_dir),
            )

    def terminate_launched_process(self) -> None:
        """Terminate dedicated Edge subprocess if this manager spawned it."""
        if self._launched_proc and self._launched_proc.poll() is None:
            self._launched_proc.terminate()
            self._launched_proc = None
