"""XLSX reader: shared header finder on any sheet, footer TOTAL row, row locations."""

from __future__ import annotations

import pytest
from openpyxl import Workbook

from sightline.ingest.mapping import extract_control_totals
from sightline.ingest.tables import read_xlsx

HDR = ["Tracking", "Service", "Amount"]


def _book(tmp_path, sheets, name="inv.xlsx"):
    wb = Workbook()
    wb.remove(wb.active)
    for title, grid in sheets.items():
        ws = wb.create_sheet(title)
        for r in grid:
            ws.append(r)
    p = tmp_path / name
    wb.save(p)
    return read_xlsx(p)


def test_banner_rows_above_header_go_to_context(tmp_path):
    grid = [["Acme Carrier"], ["Invoice Date", "2024-03-05"], HDR, ["A1", "Ground", 10]]
    t = _book(tmp_path, {"Detail": grid})
    assert t.header == HDR
    assert t.context_text == "Acme Carrier\nInvoice Date: 2024-03-05"
    assert [(r.location, r.values) for r in t.rows] == [("Detail!R4", ["A1", "Ground", "10"])]


def test_numeric_row_with_three_cells_is_not_the_header(tmp_path):
    t = _book(tmp_path, {"Detail": [[1, 2, 3], HDR, ["A1", "Ground", 10]]})
    assert t.header == HDR
    assert t.rows[0].location == "Detail!R3"


def test_other_sheets_go_to_context_and_longest_is_data(tmp_path):
    summary = [["Carrier", "Acme"]]
    detail = [HDR, ["A1", "Ground", 10], ["A2", "Air", 5]]
    t = _book(tmp_path, {"Summary": summary, "Detail": detail})
    assert t.header == HDR
    assert t.context_text == "[Summary] Carrier: Acme"
    assert [r.location for r in t.rows] == ["Detail!R2", "Detail!R3"]


def test_sheet_without_header_raises_clear_value_error(tmp_path):
    with pytest.raises(ValueError, match=r"inv\.xlsx"):
        _book(tmp_path, {"Detail": [["Acme"], ["x", "y"], [1, 2, 3]]})


def test_footer_total_row_becomes_context_not_a_line(tmp_path):
    grid = [HDR, ["A1", "Ground", 1000], ["A2", "Air", 234.5], [], ["TOTAL", None, 1234.5], ["Page 1 of 1"]]
    t = _book(tmp_path, {"Detail": grid})
    assert [r.location for r in t.rows] == ["Detail!R2", "Detail!R3"]
    assert "Total: 1,234.50" in t.context_text.splitlines()
    assert "Page 1 of 1" in t.context_text
    assert extract_control_totals(t.context_text)["total_amount"] == "1234.50"


def test_grand_total_label_case_insensitive(tmp_path):
    t = _book(tmp_path, {"Detail": [HDR, ["A1", "Ground", 12.25], ["Grand Total", "", 12.25]]})
    assert len(t.rows) == 1
    assert extract_control_totals(t.context_text)["total_amount"] == "12.25"


def test_totals_adjustment_and_midtable_subtotal_stay_lines(tmp_path):
    grid = [HDR, ["A1", "Ground", 10], ["Subtotal", "", 10], ["Totals adjustment", "", -2], ["A2", "Air", 5]]
    t = _book(tmp_path, {"Detail": grid})
    assert [r.values[0] for r in t.rows] == ["A1", "Subtotal", "Totals adjustment", "A2"]
    assert [r.location for r in t.rows] == ["Detail!R2", "Detail!R3", "Detail!R4", "Detail!R5"]


def test_total_prefixed_line_item_followed_by_rows_keeps_all_rows(tmp_path):
    grid = [HDR, ["A1", "Ground", 10], ["Total Freight Surcharge", "", 3], ["A2", "Air", 5], ["A3", "Air", 7]]
    t = _book(tmp_path, {"Detail": grid})
    assert [r.values[0] for r in t.rows] == ["A1", "Total Freight Surcharge", "A2", "A3"]


def test_total_row_followed_by_data_rows_is_not_a_footer(tmp_path):
    grid = [HDR, ["A1", "Ground", 10], ["Total", "", 10], ["A2", "Air", 5]]
    t = _book(tmp_path, {"Detail": grid})
    assert [r.values[0] for r in t.rows] == ["A1", "Total", "A2"]


def test_footer_ignores_text_cells_and_uses_rightmost_number(tmp_path):
    grid = [HDR, ["A1", "Ground", 1234.5], ["TOTAL", "(2 lines)", 1234.5]]
    t = _book(tmp_path, {"Detail": grid})
    assert len(t.rows) == 1
    assert "Total: 1,234.50" in t.context_text.splitlines()
    assert extract_control_totals(t.context_text)["total_amount"] == "1234.50"


def test_int_footer_total_is_formatted_with_two_decimals(tmp_path):
    t = _book(tmp_path, {"Detail": [HDR, ["A1", "Ground", 1234], ["Total:", "", 1234]]})
    assert "Total: 1,234.00" in t.context_text.splitlines()
