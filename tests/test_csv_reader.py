"""CSV reader: delimiter sniffing, junk rows, banner rows, header finder."""

from __future__ import annotations

import csv

import pytest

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


@pytest.mark.parametrize("sep", [" ", " ", "\u0085", "\x0c", "\x0b", "\x1c"])
def test_unicode_line_separators_do_not_split_records(tmp_path, sep):
    t = _read(tmp_path, f"Tracking,Service,Weight\nA1,Ground{sep}Res,2\n")
    assert len(t.rows) == 1
    assert t.rows[0].values == ["A1", f"Ground{sep}Res", "2"]
    assert t.rows[0].location == "row 2"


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


def test_banner_row_with_date_not_mistaken_for_header(tmp_path):
    text = "Acme Carrier,Invoice,2024-03-05\nTracking,Service,Weight\nA1,Ground,2\n"
    t = _read(tmp_path, text)
    assert t.header == HDR
    assert [r.values for r in t.rows] == [["A1", "Ground", "2"]]
    assert tables.find_header_row([["a", "b", "2024/3/5"], HDR]) == 1
    assert tables.find_header_row([["a", "b", "3/5/2024"], HDR]) == 1


def test_oversized_cell_raises_with_file_and_line(tmp_path):
    big = "x" * (csv.field_size_limit() + 10)
    text = f"Tracking,Service,Weight\nA1,Ground,2\nA2,{big},5\nA3,Air,5\n"
    with pytest.raises(ValueError, match=r"inv\.csv.*line 3"):
        _read(tmp_path, text)


def test_unclosed_quote_raises_instead_of_swallowing_rows(tmp_path):
    text = 'Tracking,Service,Weight\nA1,"Ground,2\nA2,Air,5\n'
    with pytest.raises(ValueError, match=r"inv\.csv.*line 2"):
        _read(tmp_path, text)


def test_cli_reports_value_error_without_traceback(monkeypatch, capsys):
    from sightline import cli

    def boom(_args):
        raise ValueError("inv.csv: bad")

    monkeypatch.setattr(cli, "cmd_audit", boom)
    assert cli.main(["audit", "parcel_invoices"]) == 2
    assert "inv.csv: bad" in capsys.readouterr().err.replace("'", "")


def test_hash_row_after_header_stays_a_data_row(tmp_path):
    text = "# banner, x\nTracking,Service,Weight\nA1,Ground,2\n#B2,Air,5\n# lone note\nA3,Ground,1\n"
    t = _read(tmp_path, text)
    assert t.header == HDR
    assert [r.values for r in t.rows] == [["A1", "Ground", "2"], ["#B2", "Air", "5"], ["A3", "Ground", "1"]]
    assert t.context_text == "banner,x\nlone note"


def test_error_messages_escape_file_name(tmp_path):
    from sightline.ingest.tables import read_any

    p = tmp_path / "bad\x1b[31m.txt"
    p.write_text("x")
    with pytest.raises(ValueError) as ei:
        read_any(p)
    assert "\x1b" not in str(ei.value)
    q = tmp_path / "e\x1b[31m.csv"
    q.write_text('Tracking,Service,Weight\nA1,"Ground,2\n')
    with pytest.raises(ValueError) as ei:
        read_csv(q)
    assert "\x1b" not in str(ei.value)


def test_cli_error_output_is_escaped(monkeypatch, capsys):
    from sightline import cli

    def boom(_args):
        raise ValueError("bad\x1b[31m name")

    monkeypatch.setattr(cli, "cmd_audit", boom)
    assert cli.main(["audit", "parcel_invoices"]) == 2
    err = capsys.readouterr().err
    assert "\x1b" not in err
    assert "\\x1b" in err


def test_sniff_delimiter_does_not_splitlines_whole_text(monkeypatch):
    class Guard(str):
        def splitlines(self, *a, **k):
            raise AssertionError("splitlines over whole text")

    assert tables._sniff_delimiter(Guard("a;b;c\n1;2;3\n")) == ";"


def test_find_header_row_none_when_no_candidate():
    assert tables.find_header_row([]) is None
    assert tables.find_header_row([["x", "y"], ["1", "2", "3"]]) is None


def test_footer_with_bare_line_count_note_is_a_footer():
    from sightline.ingest.tables import split_footer

    rows = [
        ["T1", "GROUND", "$10.00"],
        ["TOTAL", "", "42 lines", "$10.00"],
        ["", "", "", ""],
        ["-- end of report --"],
    ]
    first, lines = split_footer(rows)
    assert first == 1
    assert "Total: 10.00" in lines


def test_footer_note_must_be_a_count_not_identity_text():
    from sightline.ingest.tables import split_footer

    rows = [["T1", "GROUND", "$10.00"], ["TOTAL", "GROUND", "$10.00"]]
    assert split_footer(rows)[0] is None


def test_plural_totals_label_is_a_footer():
    from sightline.ingest.tables import split_footer

    rows = [["T1", "GROUND", "10.00"], ["TOTALS", "", "1 shipments", "10.00"]]
    first, lines = split_footer(rows)
    assert first == 1
    assert "Total: 10.00" in lines


def test_footer_count_note_becomes_stated_line_count():
    from sightline.ingest.mapping import extract_control_totals
    from sightline.ingest.tables import split_footer

    rows = [["T1", "GROUND", "$10.00"], ["T2", "GROUND", "$5.00"], ["TOTAL", "2 lines", "$15.00"]]
    _, lines = split_footer(rows)
    ct = extract_control_totals("\n".join(lines))
    assert ct["line_count"] == 2
    assert str(ct["total_amount"]) in {"15.00", "15"}
