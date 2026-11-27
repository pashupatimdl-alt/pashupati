"""Configuration package for TollXpert Smart Audit Bot."""

from .settings import (
    AppSettings,
    AuditSettings,
    AutomationMode,
    BrowserSettings,
    PopupSettings,
    SafetySettings,
    APP_NAME,
    APP_VERSION,
)
from .selectors import SelectorConfig, DEFAULT_SELECTORS

__all__ = [
    "AppSettings",
    "AuditSettings",
    "AutomationMode",
    "BrowserSettings",
    "PopupSettings",
    "SafetySettings",
    "SelectorConfig",
    "DEFAULT_SELECTORS",
    "APP_NAME",
    "APP_VERSION",
]
