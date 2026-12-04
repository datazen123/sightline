"""Issue #14, second batch: general header-evidence rules (weight, freight, total, zip, residential,
date, combined dimensions). Headers here are varied on purpose; production must not special-case them."""
from datetime import date
from decimal import Decimal as D

import pytest

import sightline.ingest.mapping as m
from corpora.parcel_invoices.plugin import INVOICE_SCHEMA
from sightline.ingest.tables import RawRow, RawTable, read_any


def table(header, *columns, context=""):
    n = len(columns[0])
    rows = [RawRow(f"row {i + 2}", [c[i] for c in columns]) for i in range(n)]
    return RawTable("t.csv", list(header), rows, context)


def cols(t, schema=INVOICE_SCHEMA):
    return m.propose_heuristic(t, schema).columns


MONEY = ["4.10", "5.25"]
WEIGHTS = ["3.0", "7.5"]


# 1. weight ---------------------------------------------------------------
@pytest.mark.parametrize("header", ["Weight", "Wt", "Wgt", "Lbs", "Kg", "Pkg Wt"])
def test_bare_weight_maps_to_actual_weight_when_alone(header):
    got = cols(table([header], WEIGHTS))
    assert got["actual_weight"] == header
    assert got["billed_weight"] is None


@pytest.mark.parametrize("other", ["Actual Wt", "Act Weight"])
def test_bare_weight_does_not_steal_existing_actual_weight(other):
    got = cols(table([other, "Wt"], ["2.0", "6.0"], WEIGHTS))
    assert got["actual_weight"] == other
    assert got["billed_weight"] != "Wt"


def test_bare_weight_next_to_billed_weight_is_actual():
    got = cols(table(["Wgt", "Billed Wt"], WEIGHTS, ["4.0", "8.0"]))
    assert got["actual_weight"] == "Wgt"
    assert got["billed_weight"] == "Billed Wt"


@pytest.mark.parametrize("header", ["Billable Wt", "Billable Weight (lb)", "Billable Wgt"])
def test_billable_counts_as_billed(header):
    got = cols(table([header], WEIGHTS))
    assert got["billed_weight"] == header
    assert got["actual_weight"] is None


def test_two_bare_weight_columns_are_a_tie_and_stay_unmapped():
    got = cols(table(["Wt", "Wgt"], WEIGHTS, ["4.0", "8.0"]))
    assert got["actual_weight"] is None


# 2. freight --------------------------------------------------------------
@pytest.mark.parametrize("header", ["Transportation", "Trans", "Transp", "Transp Chg", "Trans Charge"])
def test_transportation_words_map_to_freight(header):
    assert cols(table([header], MONEY))["freight"] == header


def test_net_charge_next_to_discount_is_freight():
    t = table(["Net Charge", "Discount"], MONEY, ["1.00", "2.00"])
    got = cols(t)
    assert got["freight"] == "Net Charge"


def test_net_charge_without_discount_column_is_not_freight():
    assert cols(table(["Net Charge"], MONEY))["freight"] is None


def test_two_net_charge_columns_next_to_discount_stay_unmapped():
    t = table(["Net Charge", "Net Chrg", "Discount"], MONEY, MONEY, ["1.00", "2.00"])
    assert cols(t)["freight"] is None


@pytest.mark.parametrize("header", ["List Rate", "Base Rate", "Published Rate", "Published Charge", "List Charge",
                                    "Base Charge"])
def test_list_base_published_are_not_freight(header):
    assert cols(table([header], MONEY))["freight"] is None


def test_list_rate_beside_net_charge_does_not_take_freight():
    t = table(["Base Rate", "Net Charge", "Discount"], ["9.00", "9.00"], MONEY, ["4.90", "3.75"])
    assert cols(t)["freight"] == "Net Charge"


# 3. total ----------------------------------------------------------------
@pytest.mark.parametrize("header", ["Invoice Amt", "Line Total", "Amount", "Amt", "Total", "Invoice Total",
                                    "Line Amount", "Total Chg"])
def test_total_headers_map_to_total(header):
    assert cols(table([header], MONEY))["total"] == header


def test_total_header_beats_plain_amount_when_both_present():
    got = cols(table(["Amt", "Invoice Total"], ["1.00", "2.00"], MONEY))
    assert got["total"] == "Invoice Total"


def test_line_amount_beats_bare_amount():
    got = cols(table(["Amt", "Line Amt"], ["1.00", "2.00"], MONEY))
    assert got["total"] == "Line Amt"


def test_two_equally_good_total_candidates_stay_unmapped():
    got = cols(table(["Invoice Amt", "Line Amt"], MONEY, ["1.00", "2.00"]))
    assert got["total"] is None


# 4. zip, punctuation, residential -----------------------------------------
@pytest.mark.parametrize("header,field", [
    ("Dest Postal", "dest_zip"), ("Destination Postcode", "dest_zip"), ("Dest Post Code", "dest_zip"),
    ("Dest Postal?", "dest_zip"), ("Orig Postal", "origin_zip"), ("Origin Postcode", "origin_zip"),
    ("Orig Post Code", "origin_zip"),
])
def test_postal_words_are_zip(header, field):
    assert cols(table([header], ["98101", "10001-1234"]))[field] == header


def test_origin_and_destination_postcodes_side_by_side():
    got = cols(table(["Orig Postcode", "Dest Postcode"], ["98101", "02134"], ["10001", "94105"]))
    assert got["origin_zip"] == "Orig Postcode"
    assert got["dest_zip"] == "Dest Postcode"


def test_postal_column_of_words_is_not_zip():
    assert cols(table(["Dest Postal"], ["Seattle", "Boston"]))["dest_zip"] is None


@pytest.mark.parametrize("header", ["Resid?", "Resid", "Is Resid", "Residential?"])
def test_resid_yes_no_column_is_address_type_with_value_map(header):
    mp = m.propose_heuristic(table([header], ["Y", "N", "Y"]), INVOICE_SCHEMA)
    assert mp.columns["address_type"] == header
    assert mp.columns["residential_fee"] is None
    assert mp.value_maps["address_type"] == {"Y": "RES", "N": "COM"}


def test_residential_yes_no_words_map_to_res_com():
    mp = m.propose_heuristic(table(["Resid?"], ["Yes", "No", "yes"]), INVOICE_SCHEMA)
    assert mp.columns["address_type"] == "Resid?"
    assert mp.value_maps["address_type"] == {"Yes": "RES", "No": "COM", "yes": "RES"}


def test_res_com_codes_still_map_to_themselves():
    mp = m.propose_heuristic(table(["Resid?"], ["RES", "COM"]), INVOICE_SCHEMA)
    assert mp.columns["address_type"] == "Resid?"
    assert mp.value_maps["address_type"] == {"RES": "RES", "COM": "COM"}


def test_residential_fee_amounts_are_not_address_type():
    got = cols(table(["Resid Surch"], ["4.10", "0.00"]))
    assert got["address_type"] is None


def test_yes_no_values_alone_never_create_address_type():
    assert cols(table(["Flag"], ["Y", "N"]))["address_type"] is None


# 5. date -----------------------------------------------------------------
@pytest.mark.parametrize("header", ["Ship Dt", "Pickup Dt"])
def test_dt_means_date(header):
    assert cols(table([header], ["2025-03-04", "2025-03-05"]))["ship_date"] == header


@pytest.mark.parametrize("values", [
    ["4-Mar-2025", "5-Mar-2025"],
    ["03/14/2025", "04/02/2025"],  # one self-resolving slash date, one that looks ambiguous alone
    ["03/04/2025", "03/14/2025"],
])
def test_non_iso_date_values_confirm_the_date_header(values):
    assert cols(table(["Ship Dt"], values))["ship_date"] == "Ship Dt"


def test_invoice_dt_is_not_ship_date():
    assert cols(table(["Invoice Dt"], ["2025-03-04", "2025-03-05"]))["ship_date"] is None


def test_dt_column_of_words_is_not_ship_date():
    assert cols(table(["Ship Dt"], ["Monday", "Tuesday"]))["ship_date"] is None


# 6. one combined dimensions column ---------------------------------------
DIMS = ["10x8x4", "12 X 9 X 6 in"]


@pytest.mark.parametrize("header", ["Dims", "Dimensions", "LxWxH", "Dims (LxWxH)", "Dim (in)"])
def test_single_dimensions_column_feeds_length_width_height(header):
    got = cols(table([header], DIMS))
    assert got["length"] == got["width"] == got["height"] == header


def test_dimensions_column_of_non_dimensions_stays_unmapped():
    got = cols(table(["Dims"], ["big", "small"]))
    assert got["length"] is None and got["width"] is None and got["height"] is None


def test_separate_dimension_columns_still_win_over_nothing():
    t = table(["Len (in)", "Wid (in)", "Ht (in)"], ["10", "12"], ["8", "9"], ["4", "6"])
    got = cols(t)
    assert (got["length"], got["width"], got["height"]) == ("Len (in)", "Wid (in)", "Ht (in)")


def _dim_schema():
    return m.CanonicalSchema("dims", [
        m.FieldSpec("tracking_number", "str", synonyms=["tracking"]),
        m.FieldSpec("length", "decimal"),
        m.FieldSpec("width", "decimal"),
        m.FieldSpec("height", "decimal"),
    ], total_field="length")


def _dim_table():
    return table(["Tracking", "Dims (LxWxH)"], ["CP1", "CP2"], ["10x8x4", "12 x 9 x 6 in"],
                 context="Line Count: 2\nInvoice Total: $22.00")


def test_validate_splits_shared_dimensions_column_into_numbers():
    t = _dim_table()
    mp = m.Mapping({"tracking_number": "Tracking", "length": "Dims (LxWxH)", "width": "Dims (LxWxH)",
                    "height": "Dims (LxWxH)"}, {}, m.extract_control_totals(t.context_text), "test")
    res = m.validate(t, _dim_schema(), mp)
    assert res.ok, res.errors
    assert [(r["length"], r["width"], r["height"]) for r in res.rows] == [
        (D("10"), D("8"), D("4")), (D("12"), D("9"), D("6"))]


def test_validate_still_rejects_other_duplicate_columns():
    t = _dim_table()
    ct = m.extract_control_totals(t.context_text)
    # tracking_number sharing the dimensions column is not allowed
    mp = m.Mapping({"tracking_number": "Dims (LxWxH)", "length": "Dims (LxWxH)", "width": "Dims (LxWxH)",
                    "height": "Dims (LxWxH)"}, {}, ct, "test")
    res = m.validate(t, _dim_schema(), mp)
    assert not res.ok
    assert any("more than one field" in e for e in res.errors)
    # two dimension fields on one column and the third elsewhere is still a duplicate
    t2 = table(["Tracking", "Dims", "Ht"], ["CP1", "CP2"], ["10x8x4", "12x9x6"], ["4", "6"],
               context="Line Count: 2\nInvoice Total: $22.00")
    mp2 = m.Mapping({"tracking_number": "Tracking", "length": "Dims", "width": "Dims", "height": "Ht"},
                    {}, ct, "test")
    res2 = m.validate(t2, _dim_schema(), mp2)
    assert not res2.ok
    assert any("more than one field" in e for e in res2.errors)


def test_validate_rejects_unparseable_shared_dimensions():
    t = table(["Tracking", "Dims"], ["CP1", "CP2"], ["10x8x4", "big box"],
              context="Line Count: 2\nInvoice Total: $22.00")
    mp = m.Mapping({"tracking_number": "Tracking", "length": "Dims", "width": "Dims", "height": "Dims"},
                   {}, m.extract_control_totals(t.context_text), "test")
    res = m.validate(t, _dim_schema(), mp)
    assert not res.ok
    assert any("big box" in e for e in res.errors)


# End to end: varied headers, offline ------------------------------------------
HEADER = ["Trk #", "Ship Dt", "Svc", "Orig Postcode", "Dest Post Code", "Resid?", "Dims (LxWxH)", "Wt (lb)",
          "Billable Wt", "Zn", "Transportation", "Fuel Surch", "Invoice Amt"]
ROWS = [
    ["CP100001", "4-Mar-2025", "GND", "98101", "10001", "Y", "10x8x4", "3.0", "4.0", "5", "8.00", "1.00", "9.00"],
    ["CP100002", "5-Mar-2025", "2DA", "98101", "60601", "N", "12 x 9 x 6 in", "5.5", "6.0", "6", "10.00", "1.50", "11.50"],
    ["CP100003", "6-Mar-2025", "GND", "02134", "94105", "N", "20x10x8", "12", "12", "8", "15.00", "2.00", "17.00"],
]


def test_varied_header_parcel_export_ingests_offline(tmp_path, monkeypatch):
    monkeypatch.setenv("SIGHTLINE_PROVIDER", "mock")
    lines = ["# Synthetic Carrier Invoice INV-20250301", "# Line Count: 3", "# Invoice Total: $37.50", ",".join(HEADER)]
    lines += [",".join(r) for r in ROWS]
    p = tmp_path / "export.csv"
    p.write_text("\n".join(lines) + "\n")
    rejections: list[dict] = []
    rows, mp = m.ingest_table(read_any(p), INVOICE_SCHEMA, rejections)
    assert rejections == []
    assert mp.proposed_by == "heuristic"
    assert mp.columns["length"] == mp.columns["width"] == mp.columns["height"] == "Dims (LxWxH)"
    assert mp.columns["actual_weight"] == "Wt (lb)"
    assert mp.columns["billed_weight"] == "Billable Wt"
    assert mp.columns["freight"] == "Transportation"
    assert mp.columns["total"] == "Invoice Amt"
    assert mp.columns["address_type"] == "Resid?"
    assert (mp.columns["origin_zip"], mp.columns["dest_zip"]) == ("Orig Postcode", "Dest Post Code")
    assert len(rows) == 3
    r0, r1, r2 = rows
    assert r0["tracking_number"] == "CP100001"
    assert r0["ship_date"] == date(2025, 3, 4)
    assert (r0["service"], r1["service"]) == ("GROUND", "2DAY")
    assert (r0["address_type"], r1["address_type"]) == ("RES", "COM")
    assert (r0["length"], r0["width"], r0["height"]) == (D("10"), D("8"), D("4"))
    assert (r1["length"], r1["width"], r1["height"]) == (D("12"), D("9"), D("6"))
    assert (r2["length"], r2["width"], r2["height"]) == (D("20"), D("10"), D("8"))
    assert (r0["actual_weight"], r0["billed_weight"]) == (D("3.0"), D("4.0"))
    assert r2["freight"] == D("15.00") and r2["fuel"] == D("2.00") and r2["zone"] == 8
    assert sum(r["total"] for r in rows) == D("37.50")
