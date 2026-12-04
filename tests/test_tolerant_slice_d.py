"""Issue #11 slice D: combined dimension cells, blank-as-zero fees, negative discounts, owner-decision guards."""
from decimal import Decimal as D

import pytest

import sightline.ingest.mapping as m
from sightline.ingest.tables import RawRow, RawTable


# --- 1. dimensions in one cell --------------------------------------------
@pytest.mark.parametrize("raw,want", [
    ("12x8x6", (D("12"), D("8"), D("6"))),
    ("12 x 8 x 6", (D("12"), D("8"), D("6"))),
    ("12X8X6", (D("12"), D("8"), D("6"))),
    ("12×8×6", (D("12"), D("8"), D("6"))),
    ("12.5 x 8 x 6.25 in", (D("12.5"), D("8"), D("6.25"))),
    ('10x10x10"', (D("10"), D("10"), D("10"))),
    ("  14 X 9 X 4 IN ", (D("14"), D("9"), D("4"))),
])
def test_parse_dimensions_splits_into_length_width_height(raw, want):
    assert m.parse_dimensions(raw) == want


@pytest.mark.parametrize("raw", ["12x8", "12x8x6x2", "axbxc", "12x-8x6", "-12x8x6", "12x8x", "", "12 8 6", "0x8x6"])
def test_parse_dimensions_refuses_malformed(raw):
    with pytest.raises(ValueError):
        m.parse_dimensions(raw)


def test_parse_dimensions_error_truncates_untrusted_text():
    with pytest.raises(ValueError) as ei:
        m.parse_dimensions("z" * 500)
    assert "z" * 81 not in str(ei.value)


def test_parse_dimensions_rejects_overlong_input_before_regex():
    with pytest.raises(ValueError) as ei:
        m.parse_dimensions("1x" * 101 + " " * 50)
    assert "too long" in str(ei.value) and len(str(ei.value)) < 200


DIMS = m.CanonicalSchema("d", [m.FieldSpec("dims", "dimensions"), m.FieldSpec("total", "decimal")], "total")


def run_dims(cells):
    t = RawTable("t.csv", ["Dims", "Total"],
                 [RawRow(f"row {i + 2}", [c, "1.00"]) for i, c in enumerate(cells)],
                 f"Line Count: {len(cells)}\nInvoice Total: ${len(cells)}.00")
    return m.validate(t, DIMS, m.Mapping({"dims": "Dims", "total": "Total"}, {},
                                         m.extract_control_totals(t.context_text), "test"))


def test_validate_splits_dimensions_cell_into_three_decimal_keys():
    res = run_dims(["12 x 8 x 6.5 in"])
    assert res.ok, res.errors
    row = res.rows[0]
    assert (row["dims_length"], row["dims_width"], row["dims_height"]) == (D("12"), D("8"), D("6.5"))


def test_validate_malformed_dimensions_is_a_row_error():
    res = run_dims(["12x8"])
    assert not res.ok and any("row 2" in e and "'dims'" in e for e in res.errors)


# --- 2. blank-as-zero only for optional fees with a decimal default --------
FEE = m.FieldSpec("fee", "decimal", required=False, default=D(0))
NOTE = m.FieldSpec("note", "decimal", required=False)
SCHEMA = m.CanonicalSchema("d", [m.FieldSpec("total", "decimal"), FEE, NOTE], total_field="total")
COLS = {"total": "Total", "fee": "Fee", "note": "Note"}


def run(rows):
    t = RawTable("t.csv", ["Total", "Fee", "Note"],
                 [RawRow(f"row {i + 2}", r) for i, r in enumerate(rows)],
                 f"Line Count: {len(rows)}\nInvoice Total: ${len(rows)}.00")
    return m.validate(t, SCHEMA, m.Mapping(COLS, {}, m.extract_control_totals(t.context_text), "test"))


def test_blank_optional_fee_with_decimal_default_is_decimal_zero():
    res = run([["1.00", "", "3.00"]])
    assert res.ok, res.errors
    assert res.rows[0]["fee"] == D(0) and isinstance(res.rows[0]["fee"], D)


def test_int_default_on_decimal_field_is_coerced_to_decimal():
    spec = m.FieldSpec("fee", "decimal", required=False, default=0)
    got = m._parse("", spec, {})
    assert got == D(0) and isinstance(got, D)


def test_blank_optional_decimal_without_default_stays_none_in_validate():
    res = run([["1.00", "2.00", ""]])
    assert res.ok, res.errors
    assert res.rows[0]["note"] is None


def test_blank_required_money_still_fails_strictly():
    res = run([["", "2.00", "3.00"]])
    assert not res.ok and any("empty" in e for e in res.errors)


def test_whitespace_only_optional_fee_is_zero():
    res = run([["1.00", "   ", "3.00"]])
    assert res.ok, res.errors
    assert res.rows[0]["fee"] == D(0)


# --- 3. negative discounts are preserved ----------------------------------
@pytest.mark.parametrize("raw,want", [
    ("-5.00", D("-5.00")), ("(5.00)", D("-5.00")), ("($5.00)", D("-5.00")),
    ("5.00-", D("-5.00")), ("-$5.00", D("-5.00")), ("−5.00", D("-5.00")), ("5.00 CR", D("-5.00")),
])
def test_parse_money_keeps_negative_discounts_negative(raw, want):
    got = m.parse_money(raw)
    assert got == want and got < 0


def test_negative_optional_fee_survives_validate_unchanged():
    spec = m.FieldSpec("discount", "decimal", required=False, default=D(0))
    assert m._parse("-5.00", spec, {}) == D("-5.00")
    assert m._parse("(5.00)", spec, {}) == D("-5.00")


def test_negative_fee_column_is_summed_as_negative_in_validate():
    res = run([["1.00", "-5.00", ""], ["1.00", "(2.50)", ""]])
    assert res.ok, res.errors
    assert [r["fee"] for r in res.rows] == [D("-5.00"), D("-2.50")]


# --- 4. owner-decision guards ---------------------------------------------
def test_bare_year_rejected_as_ship_date():
    with pytest.raises(ValueError):
        m._parse("2024", m.FieldSpec("ship_date", "date"), {})


def test_all_ambiguous_slash_column_is_refused_not_guessed():
    s = m.CanonicalSchema("d", [m.FieldSpec("ship_date", "date"), m.FieldSpec("total", "decimal")], "total")
    t = RawTable("t.csv", ["Date", "Total"],
                 [RawRow("row 2", ["03/04/2024", "1.00"]), RawRow("row 3", ["05/06/2024", "1.00"])],
                 "Line Count: 2\nInvoice Total: $2.00")
    res = m.validate(t, s, m.Mapping({"ship_date": "Date", "total": "Total"}, {},
                                     m.extract_control_totals(t.context_text), "test"))
    assert not res.ok and any("ambiguous" in e for e in res.errors)
    assert res.rows == [] and len(res.errors) == 1
