"""Browser integration package for Microsoft Edge and Playwright."""

from .edge_manager import EdgeConnectionInfo, EdgeManager
from .page_detector import PageDetector, PageState, PageStatus
from .playwright_client import PlaywrightClient

__all__ = [
    "EdgeManager",
    "EdgeConnectionInfo",
    "PlaywrightClient",
    "PageDetector",
    "PageState",
    "PageStatus",
]
