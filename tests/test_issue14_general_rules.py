"""Issue #14, general rules from the held-out pack (tests written first, synthetic data only).

1. CSV and XLSX share one footer rule: a trailing total-labelled row with no identity data is a
   control total, not a line.
2. A midnight datetime cell and a banner date with leading label punctuation parse.
3. A bare postal/ZIP column is dest_zip when nothing else claims it; ZIP+4 is cut to 5 digits.
4. A kg or oz weight header is converted to pounds (contract rounds weight up to a whole lb).
"""
from datetime import date
from decimal import Decimal as D

import pytest
from openpyxl import Workbook

import sightline.ingest.mapping as m
from corpora.parcel_invoices.plugin import INVOICE_SCHEMA
from sightline.ingest.tables import RawRow, RawTable, read_csv, read_xlsx

# --------------------------------------------------------------------------- 1. footer rows
HDR = ["Tracking", "Service", "Amount"]


def _is_num(s: str) -> bool:
    try:
        float(s)
    except ValueError:
        return False
    return True


def _read(tmp_path, kind, grid):
    """Write the same grid as a CSV or an XLSX and read it back with the public reader."""
    if kind == "csv":
        p = tmp_path / "inv.csv"
        p.write_text("\n".join(",".join(r) for r in grid) + "\n")
        return read_csv(p)
    wb = Workbook()
    ws = wb.active
    for r in grid:
        ws.append([float(c) if _is_num(c) else (c if c != "" else None) for c in r])
    p = tmp_path / "inv.xlsx"
    wb.save(p)
    return read_xlsx(p)


@pytest.mark.parametrize("kind", ["csv", "xlsx"])
@pytest.mark.parametrize("label", ["TOTAL", "Grand Total", "Invoice Total", "Total:"])
def test_money_total_footer_is_a_control_total_not_a_line(tmp_path, kind, label):
    grid = [HDR, ["A1", "Ground", "1000.00"], ["A2", "Air", "234.50"], [label, "", "1234.50"]]
    t = _read(tmp_path, kind, grid)
    assert [r.values[0] for r in t.rows] == ["A1", "A2"]
    assert m.extract_control_totals(t.context_text)["total_amount"] == "1234.50"


@pytest.mark.parametrize("kind", ["csv", "xlsx"])
def test_total_shipments_footer_is_not_a_line(tmp_path, kind):
    grid = [HDR, ["A1", "Ground", "10.00"], ["A2", "Air", "5.00"], ["Total Shipments", "", "2"]]
    t = _read(tmp_path, kind, grid)
    assert [r.values[0] for r in t.rows] == ["A1", "A2"]


@pytest.mark.parametrize("kind", ["csv", "xlsx"])
def test_footer_followed_by_page_note_is_dropped_and_note_kept_as_context(tmp_path, kind):
    grid = [HDR, ["A1", "Ground", "10.00"], ["Grand Total", "", "10.00"], ["Page 1 of 1"]]
    t = _read(tmp_path, kind, grid)
    assert [r.values[0] for r in t.rows] == ["A1"]
    assert "Page 1 of 1" in t.context_text
    assert m.extract_control_totals(t.context_text)["total_amount"] == "10.00"


def test_csv_and_xlsx_footers_behave_identically(tmp_path):
    grid = [HDR, ["A1", "Ground", "1000.00"], ["A2", "Air", "234.50"], ["Invoice Total", "", "1234.50"]]
    c, x = _read(tmp_path, "csv", grid), _read(tmp_path, "xlsx", grid)
    assert [r.values[:2] for r in c.rows] == [r.values[:2] for r in x.rows] == [["A1", "Ground"], ["A2", "Air"]]
    assert (m.extract_control_totals(c.context_text)["total_amount"]
            == m.extract_control_totals(x.context_text)["total_amount"] == "1234.50")


@pytest.mark.parametrize("kind", ["csv", "xlsx"])
def test_real_line_containing_total_with_identity_fields_stays(tmp_path, kind):
    grid = [HDR, ["A1", "Ground", "10.00"], ["Total Freight Surcharge", "Ground", "3.00"]]
    t = _read(tmp_path, kind, grid)
    assert [r.values[0] for r in t.rows] == ["A1", "Total Freight Surcharge"]


@pytest.mark.parametrize("kind", ["csv", "xlsx"])
def test_total_labelled_row_followed_by_data_stays(tmp_path, kind):
    grid = [HDR, ["A1", "Ground", "10.00"], ["Total", "", "10.00"], ["A2", "Air", "5.00"]]
    t = _read(tmp_path, kind, grid)
    assert [r.values[0] for r in t.rows] == ["A1", "Total", "A2"]


# --------------------------------------------------------------------------- 2. dates
def test_parse_date_midnight_datetime_cell():
    assert m.parse_date("2026-11-13 00:00:00") == date(2026, 11, 13)


def test_midnight_datetime_cell_validates_as_ship_date():
    schema = m.CanonicalSchema("d", [m.FieldSpec("ship_date", "date"), m.FieldSpec("total", "decimal")],
                               total_field="total")
    t = RawTable("t.csv", ["Date", "Total"], [RawRow("row 2", ["2026-11-13 00:00:00", "1.00"])],
                 "Line Count: 1\nInvoice Total: $1.00")
    res = m.validate(t, schema, m.Mapping({"ship_date": "Date", "total": "Total"}, {},
                                          m.extract_control_totals(t.context_text), "test"))
    assert res.ok, res.errors
    assert res.rows[0]["ship_date"] == date(2026, 11, 13)


def test_parse_date_still_rejects_junk_after_a_date():
    with pytest.raises(ValueError):
        m.parse_date("2026-11-13 garbage")


@pytest.mark.parametrize("banner", [
    "Invoice Date: : 2026-11-13",
    "Invoice Date :: 2026-11-13",
    "Invoice Date: - 2026-11-13",
])
def test_banner_date_leading_label_punctuation_is_stripped(banner):
    assert m.extract_control_totals(banner)["invoice_date"] == "2026-11-13"


def test_banner_date_with_midnight_time_part():
    assert m.extract_control_totals("Invoice Date: 2026-11-13 00:00:00")["invoice_date"] == "2026-11-13"


def test_banner_with_punctuation_does_not_raise_validation_error():
    t = RawTable("t.csv", ["Date", "Total"], [RawRow("row 2", ["2026-11-12", "1.00"])],
                 "Invoice Date: : 2026-11-13\nLine Count: 1\nInvoice Total: $1.00")
    schema = m.CanonicalSchema("d", [m.FieldSpec("ship_date", "date"), m.FieldSpec("total", "decimal")],
                               total_field="total")
    res = m.validate(t, schema, m.Mapping({"ship_date": "Date", "total": "Total"}, {},
                                          m.extract_control_totals(t.context_text), "test"))
    assert res.ok, res.errors


# --------------------------------------------------------------------------- 3. bare postal
def table(header, *columns, context=""):
    rows = [RawRow(f"row {i + 2}", [c[i] for c in columns]) for i in range(len(columns[0]))]
    return RawTable("t.csv", list(header), rows, context)


def cols(t):
    return m.propose_heuristic(t, INVOICE_SCHEMA).columns


@pytest.mark.parametrize("header", ["Zip", "Postal", "Postal Code", "ZIP Code"])
def test_lone_bare_postal_column_maps_to_dest_zip(header):
    got = cols(table([header], ["46201", "90210"]))
    assert got["dest_zip"] == header
    assert got["origin_zip"] is None


def test_lone_bare_postal_with_zip_plus_four_values_maps():
    assert cols(table(["Zip"], ["46201-1234", "90210"]))["dest_zip"] == "Zip"


def test_origin_worded_column_stays_origin_and_bare_postal_takes_dest():
    got = cols(table(["Origin Zip", "Postal"], ["98101", "98101"], ["46201", "90210"]))
    assert got["origin_zip"] == "Origin Zip"
    assert got["dest_zip"] == "Postal"


def test_origin_worded_column_alone_is_never_dest_zip():
    got = cols(table(["Origin Zip"], ["98101", "98101"]))
    assert got["origin_zip"] == "Origin Zip"
    assert got["dest_zip"] is None


def test_bare_postal_stays_unmapped_when_another_column_claims_dest_zip():
    got = cols(table(["Dest Zip", "Postal"], ["46201", "90210"], ["98101", "10001"]))
    assert got["dest_zip"] == "Dest Zip"
    assert "Postal" not in got.values()


def test_bare_postal_with_non_zip_values_stays_unmapped():
    assert cols(table(["Postal"], ["Indianapolis", "Austin"]))["dest_zip"] is None


ZIP_SCHEMA = m.CanonicalSchema("z", [
    m.FieldSpec("tracking_number", "str", synonyms=["tracking"]),
    m.FieldSpec("dest_zip", "str"),
    m.FieldSpec("total", "decimal"),
], total_field="total")


def test_zip_plus_four_is_truncated_to_five_digits():
    t = table(["Tracking", "Zip", "Total"], ["A1", "A2"], ["46201-1234", "90210"], ["1.00", "2.00"],
              context="Line Count: 2\nInvoice Total: $3.00")
    mp = m.propose_heuristic(t, ZIP_SCHEMA)
    assert mp.columns["dest_zip"] == "Zip"
    res = m.validate(t, ZIP_SCHEMA, mp)
    assert res.ok, res.errors
    assert [r["dest_zip"] for r in res.rows] == ["46201", "90210"]


# --------------------------------------------------------------------------- 4. weight units
WT_SCHEMA = m.CanonicalSchema("w", [
    m.FieldSpec("tracking_number", "str", synonyms=["tracking"]),
    m.FieldSpec("actual_weight", "decimal"),
    m.FieldSpec("total", "decimal"),
], total_field="total")


def _weights(header, values):
    n = len(values)
    t = table(["Tracking", header, "Total"], [f"A{i}" for i in range(n)], values, ["1.00"] * n,
              context=f"Line Count: {n}\nInvoice Total: ${n}.00")
    mp = m.propose_heuristic(t, WT_SCHEMA)
    res = m.validate(t, WT_SCHEMA, mp)
    return mp, res


@pytest.mark.parametrize("header", ["Weight (kg)", "Weight kg", "Weight (KG)", "Wt (kg)"])
def test_kg_is_converted_to_pounds_and_rounded_up(header):
    # 5 kg = 11.0231 lb -> 12; 10 kg = 22.0462 lb -> 23; 2 kg = 4.40924 lb -> 5
    mp, res = _weights(header, ["5", "10", "2"])
    assert mp.columns["actual_weight"] == header
    assert res.ok, res.errors
    assert [r["actual_weight"] for r in res.rows] == [D(12), D(23), D(5)]


@pytest.mark.parametrize("header", ["Wt (oz)", "Weight (oz)", "Weight oz"])
def test_oz_is_converted_to_pounds_and_rounded_up(header):
    # 16 oz = 1 lb; 32 oz = 2 lb; 40 oz = 2.5 lb -> 3
    mp, res = _weights(header, ["16", "32", "40"])
    assert mp.columns["actual_weight"] == header
    assert res.ok, res.errors
    assert [r["actual_weight"] for r in res.rows] == [D(1), D(2), D(3)]


def test_kg_is_never_stored_unconverted():
    _, res = _weights("Weight (kg)", ["5"])
    assert res.ok, res.errors
    assert res.rows[0]["actual_weight"] == D(12)


@pytest.mark.parametrize("header", ["Weight", "Weight (lb)", "Wt (lb)", "Weight lbs"])
def test_unitless_or_pound_weight_is_untouched(header):
    mp, res = _weights(header, ["5.5", "10", "2.25"])
    assert mp.columns["actual_weight"] == header
    assert res.ok, res.errors
    assert [r["actual_weight"] for r in res.rows] == [D("5.5"), D("10"), D("2.25")]


# --------------------------------------------------------------------------- review follow-ups
@pytest.mark.parametrize("kind", ["csv", "xlsx"])
def test_stacked_footers_cut_at_the_first_footer_row(tmp_path, kind):
    grid = [HDR, ["A1", "Ground", "1000.00"], ["A2", "Air", "234.50"],
            ["Grand Total", "", "1234.50"], ["Total Shipments", "", "2"]]
    t = _read(tmp_path, kind, grid)
    assert [r.values[0] for r in t.rows] == ["A1", "A2"]
    assert m.extract_control_totals(t.context_text)["total_amount"] == "1234.50"


@pytest.mark.parametrize("kind", ["csv", "xlsx"])
def test_total_row_with_identity_text_cell_stays_a_line(tmp_path, kind):
    grid = [HDR, ["A1", "Ground", "10.00"], ["Total", "Ground", "10.00"]]
    t = _read(tmp_path, kind, grid)
    assert [r.values[0] for r in t.rows] == ["A1", "Total"]


@pytest.mark.parametrize("kind", ["csv", "xlsx"])
def test_total_shipments_footer_gives_validate_a_line_count(tmp_path, kind):
    schema = m.CanonicalSchema("s", [
        m.FieldSpec("tracking_number", "str", synonyms=["tracking"]),
        m.FieldSpec("total", "decimal", synonyms=["amount"]),
    ], total_field="total")
    grid = [HDR, ["A1", "Ground", "1000.00"], ["A2", "Air", "234.50"],
            ["Grand Total", "", "1234.50"], ["Total Shipments", "", "2"]]
    t = _read(tmp_path, kind, grid)
    assert m.extract_control_totals(t.context_text)["line_count"] == 2
    res = m.validate(t, schema, m.propose_heuristic(t, schema))
    assert res.ok, res.errors
    assert len(res.rows) == 2


@pytest.mark.parametrize("amount", ["(1234.50)", "1234.50-"])
@pytest.mark.parametrize("kind", ["csv", "xlsx"])
def test_footer_with_parenthesised_or_trailing_minus_amount_is_dropped(tmp_path, kind, amount):
    grid = [HDR, ["A1", "Ground", "10.00"], ["Total", "", amount]]
    t = _read(tmp_path, kind, grid)
    assert [r.values[0] for r in t.rows] == ["A1"]


@pytest.mark.parametrize("header", ["WeightKG", "NetWeightKg", "Weight_KG", "WEIGHT KGS"])
def test_run_together_kg_headers_are_converted(header):
    # explicit mapping: whether "Net Weight" feeds actual_weight is the proposer's call, not the unit rule's
    t = table(["Tracking", header, "Total"], ["A0"], ["5"], ["1.00"], context="Line Count: 1\nInvoice Total: $1.00")
    res = m.validate(t, WT_SCHEMA, m.Mapping({"tracking_number": "Tracking", "actual_weight": header, "total": "Total"},
                                             {}, m.extract_control_totals(t.context_text), "test"))
    assert res.ok, res.errors
    assert res.rows[0]["actual_weight"] == D(12)


@pytest.mark.parametrize("header", ["Weight (lb/oz)", "Weight (kg/lb)"])
def test_ambiguous_weight_unit_is_refused_not_divided(header):
    _, res = _weights(header, ["32"])
    assert not res.ok
    assert any("unit" in e for e in res.errors)


# --------------------------------------------------------------------------- hardening round 2
@pytest.mark.parametrize("kind", ["csv", "xlsx"])
def test_plain_total_ahead_of_grand_total_is_dropped_and_grand_total_is_the_control_total(tmp_path, kind):
    grid = [HDR, ["A1", "Ground", "10.00"], ["Total", "", "5.00"], ["Grand Total", "", "15.00"]]
    t = _read(tmp_path, kind, grid)
    assert [r.values[0] for r in t.rows] == ["A1"]
    assert m.extract_control_totals(t.context_text)["total_amount"] == "15.00"


@pytest.mark.parametrize("kind", ["csv", "xlsx"])
def test_grand_total_wins_even_when_a_plain_total_follows_it(tmp_path, kind):
    grid = [HDR, ["A1", "Ground", "10.00"], ["Grand Total", "", "15.00"], ["Total", "", "5.00"]]
    t = _read(tmp_path, kind, grid)
    assert [r.values[0] for r in t.rows] == ["A1"]
    assert m.extract_control_totals(t.context_text)["total_amount"] == "15.00"


@pytest.mark.parametrize("kind", ["csv", "xlsx"])
@pytest.mark.parametrize("amount", ["(2)", "(1)"])
def test_parenthesised_integer_note_is_not_the_amount(tmp_path, kind, amount):
    grid = [HDR, ["A1", "Ground", "10.00"], ["Grand Total", "", "15.00", amount]]
    t = _read(tmp_path, kind, grid)
    assert [r.values[0] for r in t.rows] == ["A1"]
    assert m.extract_control_totals(t.context_text)["total_amount"] == "15.00"


@pytest.mark.parametrize("kind", ["csv", "xlsx"])
@pytest.mark.parametrize("cell", ["-2", "(2)"])
def test_negative_or_note_only_count_is_not_a_footer(tmp_path, kind, cell):
    grid = [HDR, ["A1", "Ground", "10.00"], ["Total Shipments", "", cell]]
    t = _read(tmp_path, kind, grid)
    assert [r.values[0] for r in t.rows] == ["A1", "Total Shipments"]


@pytest.mark.parametrize("kind", ["csv", "xlsx"])
def test_total_due_is_a_footer_and_the_control_total(tmp_path, kind):
    grid = [HDR, ["A1", "Ground", "10.00"], ["Total Due", "", "10.00"]]
    t = _read(tmp_path, kind, grid)
    assert [r.values[0] for r in t.rows] == ["A1"]
    assert m.extract_control_totals(t.context_text)["total_amount"] == "10.00"


@pytest.mark.parametrize("kind", ["csv", "xlsx"])
def test_subtotal_is_dropped_and_never_the_control_total(tmp_path, kind):
    grid = [HDR, ["A1", "Ground", "10.00"], ["Subtotal", "", "10.00"], ["Total Due", "", "12.00"]]
    t = _read(tmp_path, kind, grid)
    assert [r.values[0] for r in t.rows] == ["A1"]
    assert m.extract_control_totals(t.context_text)["total_amount"] == "12.00"


@pytest.mark.parametrize("kind", ["csv", "xlsx"])
def test_subtotal_alone_is_dropped_without_becoming_a_total(tmp_path, kind):
    grid = [HDR, ["A1", "Ground", "10.00"], ["Subtotal", "", "10.00"]]
    t = _read(tmp_path, kind, grid)
    assert [r.values[0] for r in t.rows] == ["A1"]
    assert m.extract_control_totals(t.context_text)["total_amount"] is None


@pytest.mark.parametrize("kind", ["csv", "xlsx"])
def test_total_count_footer_gives_a_line_count(tmp_path, kind):
    grid = [HDR, ["A1", "Ground", "10.00"], ["Total Count", "", "1"]]
    t = _read(tmp_path, kind, grid)
    assert [r.values[0] for r in t.rows] == ["A1"]
    assert m.extract_control_totals(t.context_text)["line_count"] == 1


@pytest.mark.parametrize("bad", ["1E+999999999", "1E+16", "1E-16", "Infinity", "-inf", "NaN", "sNaN"])
def test_parse_money_rejects_non_finite_and_absurd_exponents(bad):
    with pytest.raises(ValueError):
        m.parse_money(bad)


def test_parse_money_rejects_overlong_cell_and_is_fast_on_whitespace_floods():
    import time

    with pytest.raises(ValueError) as e:
        m.parse_money("1" * 65)
    assert len(str(e.value)) < 200
    t0 = time.perf_counter()
    with pytest.raises(ValueError):
        m.parse_money("\t" * 50_000 + "x")
    assert time.perf_counter() - t0 < 1.0


@pytest.mark.parametrize("good,want", [("12.50 CR", D("-12.50")), ("12.50CREDIT", D("-12.50")),
                                       ("12.50 cr.", D("-12.50")), ("12.50-", D("-12.50")),
                                       ("($12.50)", D("-12.50")), ("1,234.50", D("1234.50"))])
def test_parse_money_still_reads_credit_spellings(good, want):
    assert m.parse_money(good) == want


def test_total_shipments_with_huge_exponent_is_not_a_footer_and_does_not_hang(tmp_path):
    t = _read(tmp_path, "csv", [HDR, ["A1", "Ground", "10.00"], ["Total Shipments", "", "1E+999999999"]])
    assert [r.values[0] for r in t.rows] == ["A1", "Total Shipments"]


def test_huge_exponent_data_cell_is_rejected_not_a_crash():
    schema = m.CanonicalSchema("d", [m.FieldSpec("total", "decimal")], total_field="total")
    t = RawTable("t.csv", ["Total"], [RawRow("row 2", ["1E+999999999"])], "Line Count: 1\nInvoice Total: $1.00")
    res = m.validate(t, schema, m.Mapping({"total": "Total"}, {}, m.extract_control_totals(t.context_text), "test"))
    assert not res.ok


def test_unreadable_stated_total_is_a_rejection_not_a_crash():
    schema = m.CanonicalSchema("d", [m.FieldSpec("total", "decimal")], total_field="total")
    t = RawTable("t.csv", ["Total"], [RawRow("row 2", ["1.00"])], "Line Count: 1")
    ct = {"line_count": 1, "total_amount": "1E+999999999", "invoice_id": None, "invoice_date": None}
    res = m.validate(t, schema, m.Mapping({"total": "Total"}, {}, ct, "test"))
    assert not res.ok


def test_echoed_raw_values_are_capped():
    with pytest.raises(ValueError) as e:
        m.parse_money("x" * 64)
    assert len(str(e.value)) < 120
    with pytest.raises(ValueError) as e:
        m._parse("y" * 500, m.FieldSpec("e", "enum", enum=["A"]), {})
    assert len(str(e.value)) < 120
