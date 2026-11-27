"""Audit History, Filtering, and Excel/CSV Export Window."""

from __future__ import annotations

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from database.db_manager import DatabaseManager
from database.models import TransactionLogRecord
from reports.excel_export import export_transactions_to_csv, export_transactions_to_excel


class LogsWidget(QWidget):
    """Searchable SQLite transaction audit history with Excel and CSV export."""

    COLUMNS = [
        "ID",
        "Transaction No",
        "Plaza",
        "Vehicle No",
        "TC Class",
        "AVC Class",
        "AVC Btn",
        "TC Btn",
        "FV Btn",
        "Action",
        "Popup",
        "Response",
        "Result",
        "Dry Run",
        "Timestamp",
        "Duration (ms)",
        "Error",
    ]

    def __init__(self, db: DatabaseManager) -> None:
        super().__init__()
        self.db = db
        self._current_records: list[TransactionLogRecord] = []
        self._build_ui()
        self.refresh_logs()

    def _build_ui(self) -> None:
        vbox = QVBoxLayout(self)
        vbox.setSpacing(10)

        # Filter bar
        filt = QHBoxLayout()
        self.trxn_search = QLineEdit()
        self.trxn_search.setPlaceholderText("Search Transaction No...")

        self.plaza_combo = QComboBox()
        self.plaza_combo.addItem("All")

        self.result_combo = QComboBox()
        self.result_combo.addItems(["ALL", "SUCCESS", "FAILED", "PAUSED", "PENDING"])

        self.use_date_chk = QPushButton("Filter Dates: OFF")
        self.use_date_chk.setCheckable(True)
        self.use_date_chk.toggled.connect(self._toggle_dates)

        self.date_from = QDateEdit(QDate.currentDate().addDays(-7))
        self.date_from.setCalendarPopup(True)
        self.date_from.setEnabled(False)

        self.date_to = QDateEdit(QDate.currentDate())
        self.date_to.setCalendarPopup(True)
        self.date_to.setEnabled(False)

        search_btn = QPushButton("Search / Refresh")
        search_btn.setObjectName("SecondaryBtn")
        search_btn.clicked.connect(self.refresh_logs)

        export_xlsx_btn = QPushButton("Export Excel (.xlsx)")
        export_xlsx_btn.setObjectName("PrimaryBtn")
        export_xlsx_btn.clicked.connect(self._export_excel)

        export_csv_btn = QPushButton("Export CSV (.csv)")
        export_csv_btn.clicked.connect(self._export_csv)

        filt.addWidget(QLabel("Trxn No:"))
        filt.addWidget(self.trxn_search, stretch=1)
        filt.addWidget(QLabel("Plaza:"))
        filt.addWidget(self.plaza_combo)
        filt.addWidget(QLabel("Result:"))
        filt.addWidget(self.result_combo)
        filt.addWidget(self.use_date_chk)
        filt.addWidget(self.date_from)
        filt.addWidget(self.date_to)
        filt.addWidget(search_btn)
        filt.addWidget(export_xlsx_btn)
        filt.addWidget(export_csv_btn)
        vbox.addLayout(filt)

        # Table
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        vbox.addWidget(self.table, stretch=1)

        self.count_lbl = QLabel("0 records")
        vbox.addWidget(self.count_lbl, alignment=Qt.AlignmentFlag.AlignRight)

    def _toggle_dates(self, checked: bool) -> None:
        self.use_date_chk.setText("Filter Dates: ON" if checked else "Filter Dates: OFF")
        self.date_from.setEnabled(checked)
        self.date_to.setEnabled(checked)

    def refresh_logs(self) -> None:
        current_plaza = self.plaza_combo.currentText()
        plazas = ["All"] + self.db.get_distinct_plazas()
        self.plaza_combo.blockSignals(True)
        self.plaza_combo.clear()
        self.plaza_combo.addItems(plazas)
        idx = self.plaza_combo.findText(current_plaza)
        if idx >= 0:
            self.plaza_combo.setCurrentIndex(idx)
        self.plaza_combo.blockSignals(False)

        date_from = self.date_from.date().toString("yyyy-MM-dd") if self.use_date_chk.isChecked() else ""
        date_to = self.date_to.date().toString("yyyy-MM-dd") if self.use_date_chk.isChecked() else ""

        records = self.db.query_transactions(
            transaction_number=self.trxn_search.text(),
            plaza_name=self.plaza_combo.currentText(),
            date_from=date_from,
            date_to=date_to,
            audit_result=self.result_combo.currentText(),
            limit=1000,
        )
        self._current_records = records
        self.table.setRowCount(len(records))
        for r_idx, rec in enumerate(records):
            values = [
                str(rec.id or ""),
                rec.transaction_number,
                rec.plaza_name,
                rec.vehicle_number,
                rec.vehicle_class,
                rec.avc_class_value,
                rec.avc_status,
                rec.tc_status,
                rec.fake_violation_status,
                rec.action_selected,
                rec.popup_type,
                rec.popup_response,
                rec.audit_result,
                "Yes" if rec.dry_run else "No",
                rec.start_timestamp,
                f"{rec.processing_duration_ms:.1f}",
                rec.error_description,
            ]
            for c_idx, val in enumerate(values):
                self.table.setItem(r_idx, c_idx, QTableWidgetItem(val))

        self.table.resizeColumnsToContents()
        self.count_lbl.setText(f"{len(records)} records shown")

    def _export_excel(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Audit Logs to Excel", "tollxpert_audit_report.xlsx", "Excel Files (*.xlsx)"
        )
        if not path:
            return
        try:
            plaza = self.plaza_combo.currentText()
            out = export_transactions_to_excel(
                self._current_records,
                path,
                plaza_name=plaza if plaza != "All" else "All Plazas",
            )
            QMessageBox.information(self, "Export Complete", f"Excel report saved to:\n{out}")
        except Exception as exc:
            QMessageBox.critical(self, "Export Failed", str(exc))

    def _export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Audit Logs to CSV", "tollxpert_audit_report.csv", "CSV Files (*.csv)"
        )
        if not path:
            return
        try:
            out = export_transactions_to_csv(self._current_records, path)
            QMessageBox.information(self, "Export Complete", f"CSV report saved to:\n{out}")
        except Exception as exc:
            QMessageBox.critical(self, "Export Failed", str(exc))
