"""Application entry point for TollXpert Smart Audit Bot."""

from __future__ import annotations

import sys
import traceback
from pathlib import Path

from PySide6.QtWidgets import QApplication, QMessageBox

from config.selectors import SelectorConfig
from config.settings import APP_NAME, AppSettings, default_data_dir
from database.db_manager import DatabaseManager
from gui.main_window import MainWindow
from gui.theme import APP_STYLESHEET, create_app_icon


def install_exception_hook(log_dir: Path) -> None:
    """Log uncaught exceptions to crash_report.log and notify operator."""
    log_dir.mkdir(parents=True, exist_ok=True)
    crash_file = log_dir / "crash_report.log"

    def _hook(exc_type, exc_value, exc_tb) -> None:
        details = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        with crash_file.open("a", encoding="utf-8") as fh:
            fh.write(details + "\n" + "=" * 60 + "\n")
        if QApplication.instance() is not None:
            QMessageBox.critical(
                None,
                f"{APP_NAME} - Unexpected Error",
                f"An unexpected error occurred and was logged to:\n{crash_file}\n\n{exc_value}",
            )

    sys.excepthook = _hook


def main() -> int:
    data_dir = default_data_dir()
    install_exception_hook(data_dir)

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(create_app_icon(64))
    app.setStyleSheet(APP_STYLESHEET)

    settings = AppSettings.load()
    selectors = SelectorConfig.load(settings.selectors_override_path)
    db = DatabaseManager(settings.db_path)

    window = MainWindow(settings, selectors, db)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
