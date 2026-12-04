"""CSV reader: delimiter sniffing, junk rows, banner rows, header finder."""

from __future__ import annotations

from sightline.ingest import tables
from sightline.ingest.tables import read_csv

HDR = ["Tracking", "Service", "Weight"]


def _read(tmp_path, text, name="inv.csv"):
    p = tmp_path / name
    p.write_text(text)
    return read_csv(p)


def test_semicolon_file(tmp_path):
    t = _read(tmp_path, "Tracking;Service;Weight\nA1;Ground;2\nA2;Air;5\n")
    assert t.header == HDR
    assert [r.values for r in t.rows] == [["A1", "Ground", "2"], ["A2", "Air", "5"]]


def test_tab_file(tmp_path):
    t = _read(tmp_path, "Tracking\tService\tWeight\nA1\tGround\t2\n")
    assert t.header == HDR
    assert t.rows[0].values == ["A1", "Ground", "2"]


def test_pipe_file(tmp_path):
    t = _read(tmp_path, "Tracking|Service|Weight\nA1|Ground|2\n")
    assert t.header == HDR
    assert t.rows[0].values == ["A1", "Ground", "2"]


def test_quoted_comma_in_semicolon_file_not_fooled(tmp_path):
    t = _read(tmp_path, 'Tracking;Service;Weight\nA1;"Ground, Res";2\nA2;"Air, Next, Day";5\n')
    assert t.header == HDR
    assert t.rows[0].values == ["A1", "Ground, Res", "2"]
    assert t.rows[1].values == ["A2", "Air, Next, Day", "5"]


def test_quoted_comma_in_comma_file(tmp_path):
    t = _read(tmp_path, 'Tracking,Service,Weight\nA1,"Ground, Res",2\n')
    assert t.rows[0].values == ["A1", "Ground, Res", "2"]


def test_blank_and_all_delimiter_rows_skipped(tmp_path):
    t = _read(tmp_path, "Tracking,Service,Weight\n\nA1,Ground,2\n,,\n,,,,\nA2,Air,5\n")
    assert [r.values[0] for r in t.rows] == ["A1", "A2"]
    t = _read(tmp_path, "Tracking;Service;Weight\nA1;Ground;2\n;;;;\nA2;Air;5\n", "s.csv")
    assert [r.values[0] for r in t.rows] == ["A1", "A2"]


def test_banner_rows_go_to_context_and_header_found(tmp_path):
    text = "Acme Carrier\nInvoice Date: 2024-03-05\nTracking,Service,Weight\nA1,Ground,2\n"
    t = _read(tmp_path, text)
    assert t.header == HDR
    assert t.context_text == "Acme Carrier\nInvoice Date: 2024-03-05"
    assert [r.values for r in t.rows] == [["A1", "Ground", "2"]]


def test_banner_and_comment_lines_both_in_context(tmp_path):
    text = "# note one\nAcme Carrier\nTracking,Service,Weight\nA1,Ground,2\n"
    t = _read(tmp_path, text)
    assert t.header == HDR
    assert t.context_text.splitlines() == ["note one", "Acme Carrier"]


def test_row_locations_use_physical_line_numbers(tmp_path):
    text = "Acme Carrier\n\nTracking,Service,Weight\nA1,Ground,2\n,,,\nA2,Air,5\n"
    t = _read(tmp_path, text)
    assert [r.location for r in t.rows] == ["row 4", "row 6"]


def test_numeric_row_not_mistaken_for_header(tmp_path):
    text = "100,200,300\nTracking,Service,Weight\nA1,Ground,2\n"
    t = _read(tmp_path, text)
    assert t.header == HDR
    assert t.context_text == "100,200,300"


def test_find_header_row_skips_banner_and_numeric_rows():
    rows = [["Acme Carrier"], ["Invoice Date", "2024-03-05"], ["1", "2", "3"], HDR, ["A1", "Ground", "2"]]
    assert tables.find_header_row(rows) == 3


def test_find_header_row_first_row_and_empty_cells_not_counted():
    assert tables.find_header_row([HDR, ["a", "b", "c"]]) == 0
    assert tables.find_header_row([["A", "", "B", ""], ["A", "B", "C"]]) == 1


def test_find_header_row_none_when_no_candidate():
    assert tables.find_header_row([]) is None
    assert tables.find_header_row([["x", "y"], ["1", "2", "3"]]) is None
