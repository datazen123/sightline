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


# --- security hardening ---------------------------------------------------
def test_banner_regexes_do_not_blow_up_on_huge_whitespace():
    import time
    text = "Invoice Date" + " " * 50_000 + "x\n" + "Invoice Date:" + "\t " * 25_000
    t0 = time.perf_counter()
    m.extract_control_totals(text)
    m.validate(table(["2024-03-05"], banner=text), SCHEMA,
               m.Mapping(COLS, {}, m.extract_control_totals(text), "test"))
    assert time.perf_counter() - t0 < 1.0


def llm_run(banner, llm_date):
    t = table(["2024-03-05"], banner=banner)
    ct = m.extract_control_totals(t.context_text)
    ct["invoice_date"] = llm_date
    res = m.validate(t, SCHEMA, m.Mapping(COLS, {}, ct, "llm:x"))
    return res, ct


def test_llm_invoice_date_unparseable_is_error():
    res, _ = llm_run("", "last tuesday")
    assert not res.ok and any("invoice date" in e.lower() for e in res.errors)


def test_llm_invoice_date_disagreeing_with_banner_is_error():
    res, _ = llm_run("Invoice Date: 2024-03-05", "2024-03-06")
    assert not res.ok and any("invoice date" in e.lower() and "disagree" in e for e in res.errors)


def test_llm_invoice_date_matching_banner_is_ok_and_validate_does_not_mutate():
    res, ct = llm_run("Invoice Date: 03/25/2024", "Mar 25, 2024")
    assert res.ok, res.errors
    assert ct["invoice_date"] == "Mar 25, 2024"


def test_llm_invoice_date_without_banner_label_is_refused():
    for banner in ("", "Dated 2024-03-05"):
        res, _ = llm_run(banner, "2024-03-05")
        assert not res.ok and any("invoice date" in e.lower() for e in res.errors)


@pytest.mark.parametrize("label", ["Invoice  Date", "Invoice\tDate", "Invoice_Date", "INVOICE DATE"])
def test_label_variants_recognised(label):
    assert m.extract_control_totals(f"{label}: 2024-03-05")["invoice_date"] == "2024-03-05"
    res = run(table(["2024-03-05"], banner=f"{label}: 2024"))
    assert not res.ok and any("invoice date" in e.lower() for e in res.errors)


@pytest.mark.parametrize("label", ["Line Count", "Invoice Total", "Invoice No"])
def test_other_banner_regexes_bounded_on_huge_whitespace(label):
    import time
    t0 = time.perf_counter()
    m.extract_control_totals(label + " " * 50_000 + "x")
    assert time.perf_counter() - t0 < 1.0


def test_other_banner_fields_still_extract():
    ct = m.extract_control_totals("Line Count: 12\nInvoice Total: $ 1,234.50\nInvoice No: INV-1234")
    assert (ct["line_count"], ct["total_amount"], ct["invoice_id"]) == (12, "1234.50", "INV-1234")


def test_multiple_invoice_date_labels_disagreeing_is_error():
    res = run(table(["2024-03-05"], banner="Invoice Date: 2024-03-05\nInvoice Date: 2024-03-06"))
    assert not res.ok and any("invoice date" in e.lower() for e in res.errors)


def test_multiple_invoice_date_labels_one_unreadable_is_error():
    res = run(table(["2024-03-05"], banner="Invoice Date: 2024-03-05\nInvoice Date: 2024"))
    assert not res.ok and any("invoice date" in e.lower() for e in res.errors)


def test_multiple_invoice_date_labels_agreeing_is_ok():
    res = run(table(["2024-03-05"], banner="Invoice Date: 2024-03-05\nInvoice Date: Mar 5, 2024"))
    assert res.ok, res.errors


def test_date_errors_truncate_untrusted_text():
    res = run(table(["2024-03-05"], banner="Invoice Date: " + "x" * 500))
    assert not res.ok and all("x" * 81 not in e for e in res.errors)
    with pytest.raises(ValueError) as ei:
        m.parse_date("y" * 500)
    assert "y" * 81 not in str(ei.value)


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


def test_invoice_date_phrase_in_prose_is_not_a_label():
    from sightline.ingest.mapping import _banner_dates

    text = "Invoice Date: 2026-11-13\nRemit per terms. Disputes within 90 days of invoice date."
    assert _banner_dates(text) == (["2026-11-13"], [])


def test_unreadable_invoice_date_value_still_errors():
    from sightline.ingest.mapping import _banner_dates

    assert _banner_dates("Invoice Date: 5 March 2024")[1]
