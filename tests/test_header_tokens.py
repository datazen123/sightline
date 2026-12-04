"""Issue #14: header-token mapping, the step after propose_heuristic's exact synonyms."""
from decimal import Decimal as D

import sightline.ingest.mapping as m
from corpora.parcel_invoices.plugin import INVOICE_SCHEMA
from sightline.ingest.tables import RawRow, RawTable


def table(header, *columns, context=""):
    """One RawTable; `columns` are per-column value lists (equal length)."""
    n = len(columns[0])
    rows = [RawRow(f"row {i + 2}", [c[i] for c in columns]) for i in range(n)]
    return RawTable("t.csv", list(header), rows, context)


def cols(t, schema=INVOICE_SCHEMA):
    return m.propose_heuristic(t, schema).columns


def test_tokenizer_keeps_hash_and_units():
    tokens, _ = m.tokenize_header("Trk #")
    assert tokens == ["tracking", "number"]

    tokens, units = m.tokenize_header("Wt (lb)")
    assert tokens == ["weight"]
    assert "lb" in units

    tokens, _ = m.tokenize_header("shipDate")
    assert tokens == ["ship", "date"]


def test_unseen_abbreviated_headers_map_offline():
    t = table(["Trk #", "Shp Dt", "Bld Wt (lb)"], ["CP090001828"], ["2026-09-05"], ["7.3"],
              context="Line Count: 1\nInvoice Total: $7.30")
    got = cols(t)
    assert got["tracking_number"] == "Trk #"
    assert got["ship_date"] == "Shp Dt"
    assert got["billed_weight"] == "Bld Wt (lb)"

    # Same headers against a schema holding just these fields, so the mapping can be validated end to end.
    schema = m.CanonicalSchema("mini", [
        m.FieldSpec("tracking_number", "str", synonyms=["tracking"]),
        m.FieldSpec("ship_date", "date", synonyms=["shipdate"]),
        m.FieldSpec("billed_weight", "decimal", synonyms=["billed weight"]),
    ], total_field="billed_weight")
    mp = m.propose_heuristic(t, schema)
    assert mp.columns == {"tracking_number": "Trk #", "ship_date": "Shp Dt", "billed_weight": "Bld Wt (lb)"}
    res = m.validate(t, schema, mp)
    assert res.ok, res.errors
    assert res.rows[0]["billed_weight"] == D("7.3")


def test_no_evidence_header_stays_unmapped():
    t = table(["Notes"], ["2026-09-05", "2026-09-06"])
    assert cols(t)["ship_date"] is None


def test_unparseable_values_drop_header_match():
    t = table(["Shp Dt"], ["2026-09-05", "2026-02-31"])
    assert cols(t)["ship_date"] is None


def test_tied_header_maps_neither():
    # Both fields explain "Shp Dt" equally (one specific-token overlap each), so neither may win.
    schema = m.CanonicalSchema("tie", [
        m.FieldSpec("ship_date", "date"),
        m.FieldSpec("departed", "date", synonyms=["ship date"]),
    ], total_field="ship_date")
    t = table(["Shp Dt"], ["2026-09-05", "2026-09-06"])
    assert cols(t, schema) == {"ship_date": None, "departed": None}


def test_invoice_date_does_not_map_to_ship_date():
    t = table(["Invoice Date"], ["2026-09-05", "2026-09-06"])
    assert cols(t)["ship_date"] is None


def test_invoice_number_does_not_map_to_tracking_number():
    for header in ("Invoice No", "Order No"):
        t = table([header], ["INV-1001", "INV-1002"])
        assert cols(t)["tracking_number"] is None


def test_generic_charge_alone_maps_nothing():
    t = table(["Base Chg"], ["4.10", "5.25"])
    got = cols(t)
    assert got["other_charge"] is None
    assert got["freight"] is None


def test_stopword_only_overlap_maps_nothing():
    t = table(["Deliver To"], ["98101", "10001"])
    assert cols(t)["dest_zip"] is None


def test_exact_synonym_beats_token_match():
    # Basic exact-synonym case; ordering is guarded by test_exact_synonym_runs_before_token_pass.
    schema = m.CanonicalSchema("trk", [
        m.FieldSpec("carrier_tracking", "str", required=False),
        m.FieldSpec("tracking_number", "str", synonyms=["tracking"]),
    ], total_field="tracking_number")
    t = table(["Tracking"], ["CP090001828", "CP090001829"])
    got = cols(t, schema)
    assert got["tracking_number"] == "Tracking"
    assert got["carrier_tracking"] is None


def test_exact_synonym_runs_before_token_pass():
    # carrier_tracking is listed first and would win "TrackingNumber" on tokens alone
    # (it explains both tokens, waybill explains neither); the exact synonym must take it first.
    schema = m.CanonicalSchema("trk2", [
        m.FieldSpec("carrier_tracking", "str", required=False, synonyms=["tracking num"]),
        m.FieldSpec("waybill", "str", synonyms=["trackingnumber"]),
    ], total_field="waybill")
    t = table(["TrackingNumber"], ["CP090001828", "CP090001829"])
    got = cols(t, schema)
    assert got["waybill"] == "TrackingNumber"
    assert got["carrier_tracking"] is None


def test_length_and_height_charge_do_not_map_to_dimensions():
    for header in ("Length Charge", "Height Charge"):
        t = table([header], ["4.10", "5.25"])
        got = cols(t)
        assert got["length"] is None and got["height"] is None


def test_freight_charge_still_maps_via_own_tokens():
    t = table(["Freight Charge"], ["4.10", "5.25"])
    assert cols(t)["freight"] == "Freight Charge"


def test_bare_number_headers_map_nothing():
    for header in ("#", "No", "Number"):
        t = table([header], ["1", "2"])
        assert cols(t)["tracking_number"] is None


def test_city_values_do_not_map_to_zip():
    t = table(["Destination"], ["Seattle", "New York"])
    assert cols(t)["dest_zip"] is None
    t = table(["Destination"], ["98101", "10001-1234", "02134"])
    assert cols(t)["dest_zip"] == "Destination"


def test_dimension_headers_with_unit_map():
    t = table(["Len (in)", "Wid (in)", "Ht (in)"], ["10", "12"], ["8", "9"], ["4", "5"])
    got = cols(t)
    assert (got["length"], got["width"], got["height"]) == ("Len (in)", "Wid (in)", "Ht (in)")


def test_pathological_header_is_capped():
    tokens, _ = m.tokenize_header("a" * 300 + " b")
    assert tokens == ["a" * 256]
    m.tokenize_header("(" * 50000)
