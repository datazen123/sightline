"""Issue #11 slice A: tolerant date parsing, slash-date disambiguation, banner dates, blank fees."""
from datetime import date
from decimal import Decimal as D

import pytest

import sightline.ingest.mapping as m
from sightline.ingest.tables import RawRow, RawTable

FEE = m.FieldSpec("fee", "decimal", required=False, default=D(0))
SCHEMA = m.CanonicalSchema("d", [m.FieldSpec("ship_date", "date"), m.FieldSpec("total", "decimal"), FEE],
                           total_field="total")
COLS = {"ship_date": "Date", "total": "Total", "fee": "Fee"}


def table(dates, fees=None, banner=""):
    fees = fees or ["1.00"] * len(dates)
    rows = [RawRow(f"row {i + 2}", [d, "1.00", f]) for i, (d, f) in enumerate(zip(dates, fees, strict=True))]
    ctx = f"Line Count: {len(dates)}\nInvoice Total: ${len(dates)}.00\n{banner}"
    return RawTable("t.csv", ["Date", "Total", "Fee"], rows, ctx)


def run(t, schema=SCHEMA):
    return m.validate(t, schema, m.Mapping(COLS, {}, m.extract_control_totals(t.context_text), "test"))


# --- parse_date -----------------------------------------------------------
@pytest.mark.parametrize("raw,want", [
    ("2024-03-05", date(2024, 3, 5)),
    ("03/25/2024", date(2024, 3, 25)),
    ("05-Mar-2024", date(2024, 3, 5)),
    ("Mar 5, 2024", date(2024, 3, 5)),
    ("Dec 31, 2023", date(2023, 12, 31)),
])
def test_parse_date_accepts_four_formats(raw, want):
    assert m.parse_date(raw) == want


@pytest.mark.parametrize("raw", ["2024", "  2024 ", "garbage", "Mar 5 2024 99"])
def test_parse_date_rejects_bare_year_and_junk(raw):
    with pytest.raises(ValueError):
        m.parse_date(raw)


def test_parse_date_lone_ambiguous_slash_raises():
    with pytest.raises(ValueError, match="ambiguous"):
        m.parse_date("03/04/2024")


def test_parse_date_lone_unambiguous_slash_ok():
    assert m.parse_date("13/04/2024") == date(2024, 4, 13)


def test_parse_rejects_bare_year_row():
    with pytest.raises(ValueError):
        m._parse("2024", m.FieldSpec("d", "date"), {})


def test_new_formats_via_validate():
    res = run(table(["Mar 5, 2024", "2024-03-06", "07-Mar-2024"]))
    assert res.ok, res.errors
    assert [r["ship_date"] for r in res.rows] == [date(2024, 3, 5), date(2024, 3, 6), date(2024, 3, 7)]


# --- per-column slash resolution -----------------------------------------
def test_column_resolves_mm_dd_from_second_part_over_12():
    res = run(table(["03/04/2024", "03/25/2024"]))
    assert res.ok, res.errors
    assert [r["ship_date"] for r in res.rows] == [date(2024, 3, 4), date(2024, 3, 25)]


def test_column_resolves_dd_mm_from_first_part_over_12():
    res = run(table(["03/04/2024", "25/03/2024"]))
    assert res.ok, res.errors
    assert [r["ship_date"] for r in res.rows] == [date(2024, 4, 3), date(2024, 3, 25)]


def test_column_all_ambiguous_is_refused():
    res = run(table(["03/04/2024", "05/06/2024"]))
    assert not res.ok and any("ambiguous" in e for e in res.errors)


def test_column_conflicting_evidence_is_refused():
    res = run(table(["03/25/2024", "25/03/2024"]))
    assert not res.ok and any("ambiguous" in e for e in res.errors)


def test_iso_column_unaffected_by_slash_logic():
    assert run(table(["2024-03-04", "2024-05-06"])).ok


# --- banner invoice date --------------------------------------------------
@pytest.mark.parametrize("banner,want", [
    ("Invoice Date: 2024-03-05", "2024-03-05"),
    ("Invoice Date: 03/25/2024", "2024-03-25"),
    ("Invoice Date: 05-Mar-2024", "2024-03-05"),
    ("Invoice Date: Mar 5, 2024", "2024-03-05"),
    ("Invoice Date: 25/03/2024", "2024-03-25"),
])
def test_banner_invoice_date_normalised_to_iso(banner, want):
    assert m.extract_control_totals(banner)["invoice_date"] == want


@pytest.mark.parametrize("banner", ["Invoice Date: 2024", "Invoice Date: 03/04/2024", "Invoice Date: n/a"])
def test_banner_invoice_date_bare_year_or_ambiguous_is_none(banner):
    assert m.extract_control_totals(banner)["invoice_date"] is None


def test_banner_date_label_alone_is_not_invoice_date():
    assert m.extract_control_totals("Ship Date: 2024-03-05")["invoice_date"] is None


def test_validate_errors_on_ambiguous_banner_date():
    res = run(table(["2024-03-05"], banner="Invoice Date: 03/04/2024"))
    assert not res.ok and any("invoice date" in e.lower() and "ambiguous" in e.lower() for e in res.errors)


def test_validate_errors_on_bare_year_banner_date():
    res = run(table(["2024-03-05"], banner="Invoice Date: 2024"))
    assert not res.ok and any("invoice date" in e.lower() for e in res.errors)


def test_validate_ok_with_unambiguous_banner_date():
    t = table(["2024-03-05"], banner="Invoice Date: 03/25/2024")
    res = run(t)
    assert res.ok, res.errors


def test_validate_ok_with_no_banner_date():
    assert run(table(["2024-03-05"])).ok


def test_validate_ok_with_non_date_banner_text():
    res = run(table(["2024-03-05"], banner="Invoice Date: n/a"))
    assert res.ok, res.errors


@pytest.mark.parametrize("banner,want", [
    ("Invoice Date: 2024-03-05, Terms: Net 30", "2024-03-05"),
    ("Invoice Date: 2024-03-05 | Invoice No: X1234", "2024-03-05"),
    ("Invoice Date: Mar 5, 2024, Terms: Net 30", "2024-03-05"),
    ("Invoice Date,05-Mar-2024,,,", "2024-03-05"),
])
def test_banner_date_token_only(banner, want):
    assert m.extract_control_totals(banner)["invoice_date"] == want


def test_validate_errors_on_bare_year_banner_with_trailing_text():
    res = run(table(["2024-03-05"], banner="Invoice Date: 2024, Terms: Net 30"))
    assert not res.ok and any("invoice date" in e.lower() for e in res.errors)


@pytest.mark.parametrize("raw", ["13/13/2024", "02/30/2024", "00/05/2024"])
def test_parse_date_invalid_slash_says_not_a_valid_date(raw):
    with pytest.raises(ValueError, match="not a valid date") as ei:
        m.parse_date(raw)
    assert "ambiguous" not in str(ei.value)


@pytest.mark.parametrize("banner", ["Invoice Date: 5 March 2024", "Invoice Date: Mar 5 2024",
                                    "Invoice Date: soon, Terms: Net 30"])
def test_validate_errors_on_unsupported_banner_date_text(banner):
    res = run(table(["2024-03-05"], banner=banner))
    assert not res.ok and any("invoice date" in e.lower() and "cannot be read" in e for e in res.errors)


@pytest.mark.parametrize("banner", ["Invoice Date:", "Invoice Date: -", "Invoice Date: N/A, Terms: Net 30",
                                    "Invoice Date,,,"])
def test_validate_quiet_on_blank_or_na_banner_date(banner):
    res = run(table(["2024-03-05"], banner=banner))
    assert res.ok, res.errors


def test_required_field_with_default_and_blank_cell_is_empty_error():
    spec = m.FieldSpec("x", "decimal", required=True, default=D(0))
    with pytest.raises(ValueError, match="empty"):
        m._parse("", spec, {})


# --- blank amounts --------------------------------------------------------
def test_blank_optional_fee_with_default_reads_zero():
    res = run(table(["2024-03-05", "2024-03-06"], fees=["", "2.00"]))
    assert res.ok, res.errors
    assert [r["fee"] for r in res.rows] == [D(0), D("2.00")]


def test_blank_required_money_is_row_error():
    t = table(["2024-03-05"])
    t.rows[0].values[1] = ""
    res = run(t)
    assert not res.ok and any("empty" in e for e in res.errors)


def test_optional_decimal_without_default_is_not_zero():
    spec = m.FieldSpec("fee", "decimal", required=False)
    assert m._parse("", spec, {}) is None
