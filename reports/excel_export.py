"""Excel and CSV report exporters for TollXpert Smart Audit Bot."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Sequence

from database.models import TransactionLogRecord


def export_transactions_to_csv(
    records: Sequence[TransactionLogRecord],
    output_path: str | Path,
) -> Path:
    """Export transaction log records to a UTF-8 CSV file."""
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    rows = [r.to_export_dict() for r in records]
    fieldnames = (
        list(rows[0].keys())
        if rows
        else list(TransactionLogRecord(session_id=None, transaction_number="").to_export_dict().keys())
    )
    with target.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    return target


def export_transactions_to_excel(
    records: Sequence[TransactionLogRecord],
    output_path: str | Path,
    *,
    plaza_name: str = "Toll Plaza",
) -> Path:
    """Export transaction log records to a styled Excel workbook (.xlsx)."""
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Audit Transactions"

    rows = [r.to_export_dict() for r in records]
    headers = (
        list(rows[0].keys())
        if rows
        else list(TransactionLogRecord(session_id=None, transaction_number="").to_export_dict().keys())
    )

    # Title banner row
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
    title_cell = ws.cell(row=1, column=1, value=f"TollXpert Smart Audit Bot Report - {plaza_name}")
    title_cell.font = Font(bold=True, size=13, color="FFFFFF")
    title_cell.fill = PatternFill(start_color="1F2937", end_color="1F2937", fill_type="solid")
    title_cell.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 28

    # Header row
    header_fill = PatternFill(start_color="10B981", end_color="10B981", fill_type="solid")
    header_font = Font(bold=True, color="111827")
    for col_idx, header in enumerate(headers, start=1):
        cell = ws.cell(row=2, column=col_idx, value=header)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 22

    # Data rows
    success_fill = PatternFill(start_color="D1FAE5", end_color="D1FAE5", fill_type="solid")
    error_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
    for row_idx, row_dict in enumerate(rows, start=3):
        result_val = str(row_dict.get("Audit Result", "")).upper()
        for col_idx, header in enumerate(headers, start=1):
            cell = ws.cell(row=row_idx, column=col_idx, value=row_dict.get(header, ""))
            if header == "Audit Result":
                if result_val == "SUCCESS":
                    cell.fill = success_fill
                elif result_val in {"FAILED", "ERROR"}:
                    cell.fill = error_fill

    # Summary sheet
    summary_ws = wb.create_sheet(title="Summary")
    total = len(records)
    success_count = sum(1 for r in records if r.audit_result == "SUCCESS")
    failed_count = sum(1 for r in records if r.audit_result in {"FAILED", "ERROR"})
    paused_count = sum(1 for r in records if r.audit_result in {"PAUSED", "PENDING", "SKIPPED"})

    summary_rows = [
        ("Metric", "Value"),
        ("Plaza Name", plaza_name),
        ("Total Records", total),
        ("Successful", success_count),
        ("Failed / Error", failed_count),
        ("Paused / Pending / Skipped", paused_count),
    ]
    for r_idx, (k, v) in enumerate(summary_rows, start=1):
        c1 = summary_ws.cell(row=r_idx, column=1, value=k)
        c2 = summary_ws.cell(row=r_idx, column=2, value=v)
        if r_idx == 1:
            c1.font = Font(bold=True)
            c2.font = Font(bold=True)

    # Auto-fit column widths
    for sheet in (ws, summary_ws):
        for col in sheet.columns:
            max_len = 0
            col_letter = get_column_letter(col[0].column)
            for cell in col:
                if cell.row == 1 and sheet == ws:
                    continue
                val_len = len(str(cell.value or ""))
                if val_len > max_len:
                    max_len = val_len
            sheet.column_dimensions[col_letter].width = min(max(max_len + 4, 12), 45)

    wb.save(target)
    return target
