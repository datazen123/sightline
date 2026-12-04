import json
from decimal import Decimal as D
from pathlib import Path

import pytest

import sightline.ingest.mapping as m
from corpora.parcel_invoices.plugin import INVOICE_SCHEMA
from sightline.ingest.tables import RawRow, RawTable, read_any

DATA = Path(__file__).resolve().parent.parent / "data" / "parcel"


@pytest.mark.parametrize("name,rows", [("inv_2026-09.csv", 100), ("inv_2026-10.xlsx", 101), ("inv_2026-11.pdf", 100)])
def test_heuristic_maps_every_format(name, rows):
    t = read_any(DATA / name)
    res = m.validate(t, INVOICE_SCHEMA, m.propose_heuristic(t, INVOICE_SCHEMA))
    assert res.ok, res.errors
    assert len(res.rows) == rows
    assert all(r["service"] in {"GROUND", "2DAY", "NEXTDAY"} for r in res.rows)


def tiny(total="5.00", count=1, header=("Tracking", "Total"), vals=("A1", "5.00")):
    return RawTable("t.csv", list(header), [RawRow("row 2", list(vals))],
                    f"Line Count: {count}\nInvoice Total: ${total}")


SCHEMA = m.CanonicalSchema("tiny", [m.FieldSpec("tracking_number", "str", synonyms=["tracking"]),
                                    m.FieldSpec("total", "decimal")], total_field="total")


def mapping(cols=None, totals=None):
    return m.Mapping(cols or {"tracking_number": "Tracking", "total": "Total"}, {},
                     totals or m.extract_control_totals(tiny().context_text), "test")


def test_valid_tiny_table():
    res = m.validate(tiny(), SCHEMA, mapping())
    assert res.ok and res.rows[0]["total"] == D("5.00")


def test_rejects_unmapped_required_field():
    res = m.validate(tiny(), SCHEMA, mapping({"tracking_number": None, "total": "Total"}))
    assert not res.ok and "not mapped" in res.errors[0]


def test_rejects_nonexistent_column():
    res = m.validate(tiny(), SCHEMA, mapping({"tracking_number": "Pkg", "total": "Total"}))
    assert any("non-existent" in e for e in res.errors)


def test_rejects_column_used_twice():
    res = m.validate(tiny(), SCHEMA, mapping({"tracking_number": "Total", "total": "Total"}))
    assert any("more than one" in e for e in res.errors)


def test_rejects_bad_type():
    t = tiny(vals=("A1", "five"))
    assert not m.validate(t, SCHEMA, mapping()).ok


def test_rejects_unmapped_enum_value():
    schema = m.CanonicalSchema("e", [m.FieldSpec("svc", "enum", enum=["GROUND"]), m.FieldSpec("total", "decimal")],
                               total_field="total")
    t = RawTable("t.csv", ["Svc", "Total"], [RawRow("row 2", ["XYZ", "5.00"])], tiny().context_text)
    res = m.validate(t, schema, m.Mapping({"svc": "Svc", "total": "Total"}, {}, mapping().control_totals, "t"))
    assert any("unmapped enum" in e for e in res.errors)


def test_rejects_row_count_mismatch():
    t = tiny(count=2)
    res = m.validate(t, SCHEMA, mapping(totals=m.extract_control_totals(t.context_text)))
    assert any("row count" in e for e in res.errors)


def test_rejects_total_mismatch():
    t = tiny(total="6.00")
    res = m.validate(t, SCHEMA, mapping(totals=m.extract_control_totals(t.context_text)))
    assert any("stated total" in e for e in res.errors)


def test_rejects_missing_control_totals():
    t = RawTable("t.csv", ["Tracking", "Total"], [RawRow("row 2", ["A1", "5.00"])], "")
    res = m.validate(t, SCHEMA, mapping(totals={"line_count": None, "total_amount": None}))
    assert any("no stated line count" in e for e in res.errors)


def test_rejects_control_total_not_in_document():
    # e.g. a model "reading" a total that is not actually in the text
    res = m.validate(tiny(), SCHEMA, mapping(totals={"line_count": 1, "total_amount": "5.00", "invoice_id": "INV-999"}))
    assert any("does not appear" in e for e in res.errors)


def test_rejected_mapping_is_logged(tmp_path):
    t = tiny(total="6.00")
    log = tmp_path / "rej.jsonl"
    m.log_rejection(t, mapping(), ["bad"], log)
    assert json.loads(log.read_text())["errors"] == ["bad"]


def test_ingest_raises_when_nothing_validates():
    t = RawTable("t.csv", ["Pkg", "Amt"], [RawRow("row 2", ["A1", "5.00"])], tiny().context_text)
    rej: list = []
    with pytest.raises(m.MappingRejected):
        m.ingest_table(t, SCHEMA, rej)
    assert rej and rej[0]["file"] == "t.csv"


# --- credits and adjustments -------------------------------------------------
@pytest.mark.parametrize("raw,want", [
    ("12.50", "12.50"), ("-12.50", "-12.50"), ("($12.50)", "-12.50"), ("12.50-", "-12.50"),
    ("12.50 CR", "-12.50"), ("12.50cr", "-12.50"), ("-$12.50", "-12.50"), ("$-12.50", "-12.50"),
    ("−12.50", "-12.50"), ("$1,234.56", "1234.56"), ("(1,234.56)", "-1234.56"),
])
def test_parse_money_reads_credit_formats(raw, want):
    assert m.parse_money(raw) == D(want)


@pytest.mark.parametrize("raw", ["twelve", "12.5.0", "NaN", "--", "()"])
def test_parse_money_rejects_non_numbers(raw):
    with pytest.raises(ValueError):
        m.parse_money(raw)


def credit_table(rows, stated):
    return RawTable("t.csv", ["Tracking", "Total"], [RawRow(f"row {i + 2}", list(r)) for i, r in enumerate(rows)],
                    f"Line Count: {len(rows)}\nInvoice Total: ${stated}")


def test_credit_lines_count_toward_the_reconciled_total():
    # 40.00 of charges, a 12.50 credit written two different ways: net 15.00
    t = credit_table([("A1", "20.00"), ("A2", "20.00"), ("A3", "(12.50)"), ("A4", "12.50 CR")], "15.00")
    res = m.validate(t, SCHEMA, m.Mapping({"tracking_number": "Tracking", "total": "Total"}, {},
                                          m.extract_control_totals(t.context_text), "test"))
    assert res.ok, res.errors
    assert sum(r["total"] for r in res.rows) == D("15.00")


def test_dropping_credit_lines_fails_reconciliation():
    # A reader that treats credits as "not costs" and skips them computes 40.00
    # against a stated 15.00. The check must refuse that, not accept it.
    full = credit_table([("A1", "20.00"), ("A2", "20.00"), ("A3", "-12.50"), ("A4", "-12.50")], "15.00")
    charges_only = RawTable(full.source_file, full.header, [r for r in full.rows if "-" not in r.values[1]],
                            "Line Count: 4\nInvoice Total: $15.00")
    res = m.validate(charges_only, SCHEMA, m.Mapping({"tracking_number": "Tracking", "total": "Total"}, {},
                                                     m.extract_control_totals(charges_only.context_text), "test"))
    assert not res.ok
    assert any("row count" in e for e in res.errors) and any("stated total" in e for e in res.errors)


# --- offline content inference (issue #7) ------------------------------------
def tab(header, rows, total, count=None):
    return RawTable("t.csv", header, [RawRow(f"row {i + 2}", list(r)) for i, r in enumerate(rows)],
                    f"Line Count: {count or len(rows)}\nInvoice Total: ${total}")


def sch(*specs):
    return m.CanonicalSchema("s", [*specs, m.FieldSpec("total", "decimal")], total_field="total")


def cols(t, schema):
    return m.propose_by_content(t, schema).columns


def test_content_finds_tracking_by_shape_not_note_text():
    t = tab(["Ref", "Note", "Total"], [("CP090001828", "Office #387", "5.00"), ("CP090001829", "Suite #12", "7.50")], "12.50")
    assert cols(t, SCHEMA)["tracking_number"] == "Ref"


def test_content_finds_iso_date_column():
    t = tab(["Shp Dte", "Total"], [("2026-09-01", "5.00"), ("2026-09-02", "7.50")], "12.50")
    assert cols(t, sch(m.FieldSpec("ship_date", "date")))["ship_date"] == "Shp Dte"


def test_content_date_needs_header_evidence_for_every_field_word():
    t = tab(["Billing Date", "Total"], [("2026-09-01", "5.00"), ("2026-09-02", "7.50")], "12.50")
    assert cols(t, sch(m.FieldSpec("ship_date", "date"))).get("ship_date") is None


def test_content_tracking_may_repeat_but_is_not_guessed_from_another_column():
    t = tab(["Pkg Ref", "Order Ref", "Total"], [("CP090001828", "ORD1", "5.00"), ("CP090001828", "ORD2", "7.50")], "12.50")
    assert cols(t, SCHEMA).get("tracking_number") is None


def test_content_fits_enum_and_builds_value_map():
    svc = m.FieldSpec("service", "enum", enum=["GROUND", "2DAY"], enum_synonyms={"GROUND": ["GND"], "2DAY": ["2DA"]})
    t = tab(["Kind", "Total"], [("GND", "5.00"), ("2DA", "7.50"), ("GND", "1.00")], "13.50")
    mp = m.propose_by_content(t, sch(svc))
    assert mp.columns["service"] == "Kind"
    assert mp.value_maps["service"] == {"GND": "GROUND", "2DA": "2DAY"}


def test_content_uses_header_direction_for_zips():
    t = tab(["Zip To", "Zip From", "Total"], [("60601", "94105", "5.00"), ("10001", "30301", "7.50")], "12.50")
    c = cols(t, sch(m.FieldSpec("dest_zip", "str"), m.FieldSpec("origin_zip", "str")))
    assert (c["dest_zip"], c["origin_zip"]) == ("Zip To", "Zip From")


def test_content_zone_is_small_ints_and_excludes_dimensions():
    t = tab(["Zne", "Len", "Total"], [("7", "9", "5.00"), ("4", "21", "7.50"), ("6", "9", "1.00"), ("3", "21", "2.00")], "15.50")
    c = cols(t, sch(m.FieldSpec("zone", "int")))
    assert c["zone"] == "Zne" and "Len" not in c.values()


def test_content_zone_needs_a_zone_header_not_just_small_ints():
    t = tab(["Tracking", "Pcs", "Total"], [("CP1", "7", "5.00"), ("CP2", "3", "7.50"), ("CP3", "2", "1.25")], "13.75")
    assert cols(t, sch(m.FieldSpec("tracking_number", "str", synonyms=["tracking"]),
                       m.FieldSpec("zone", "int"))).get("zone") is None


WEIGHTS = sch(m.FieldSpec("actual_weight", "decimal"), m.FieldSpec("billed_weight", "decimal"))


def test_content_weight_needs_weight_evidence_in_the_header():
    t = tab(["Tracking", "Pcs", "Lbs", "Total"], [("CP1", "2", "10", "5.00"), ("CP2", "3", "22", "7.50")], "12.50")
    c = cols(t, WEIGHTS)
    assert c.get("actual_weight") is None and c.get("billed_weight") is None


def test_content_weight_pair_needs_two_evidence_columns():
    t = tab(["Pcs", "Wt", "Total"], [("2", "10", "5.00"), ("3", "22", "7.50")], "12.50")
    c = cols(t, WEIGHTS)
    assert c.get("actual_weight") is None and c.get("billed_weight") is None


def test_content_fee_is_not_guessed_from_value_shape_alone():
    # Misc is the only unmapped money column, so it is the sole candidate for fuel; it must still be refused
    t = tab(["Tracking", "Freight", "Misc", "Total"], [("T1", "4.00", "1.00", "5.00"), ("T2", "5.50", "2.00", "7.50")], "12.50")
    c = cols(t, ARITH)
    assert c["freight"] == "Freight" and c.get("fuel") is None


def test_content_weight_refuses_to_guess_when_a_candidate_does_not_parse():
    # without the refusal, Wt/Lbs would be the single valid pair and Lbs would become billed weight
    t = tab(["Wt", "Pcs", "Billed Wt", "Lbs", "Total"],
            [("7.3", "30", "10 lb", "8", "5.00"), ("22", "40", "22 lb", "25", "7.50")], "12.50")
    c = cols(t, sch(m.FieldSpec("actual_weight", "decimal"), m.FieldSpec("billed_weight", "decimal")))
    assert c.get("billed_weight") is None


def test_content_weight_refuses_to_guess_when_a_column_is_partly_unparseable():
    t = tab(["Wt", "Billed Wt", "Len", "Lbs", "Total"],
            [("7.3", "10", "9", "9", "5.00"), ("8", "n/a", "21", "25", "7.50")], "12.50")
    c = cols(t, sch(m.FieldSpec("actual_weight", "decimal"), m.FieldSpec("billed_weight", "decimal")))
    assert c.get("billed_weight") is None


def test_content_weight_pair_skips_blank_cells():
    t = tab(["Wt", "Billed Wt", "Total"], [("7.3", "10", "5.00"), ("", "22", "7.50")], "12.50")
    c = cols(t, WEIGHTS)
    assert (c["actual_weight"], c["billed_weight"]) == ("Wt", "Billed Wt")


def test_content_weight_pair_must_respect_a_premapped_actual_weight():
    # Actual Weight (30, 40) is mapped by header; billed must be >= it, so neither Wt X nor Wt Y qualifies
    t = tab(["Actual Weight", "Wt X", "Wt Y", "Total"], [("30", "5", "8", "5.00"), ("40", "6", "9", "7.50")], "12.50")
    c = cols(t, WEIGHTS)
    assert c["actual_weight"] == "Actual Weight" and c.get("billed_weight") is None


def test_content_weight_pair_uses_a_premapped_actual_weight_as_the_actual_column():
    t = tab(["Actual Weight", "Wt X", "Wt Y", "Total"], [("3", "5", "1", "5.00"), ("4", "6", "2", "7.50")], "12.50")
    c = cols(t, WEIGHTS)
    assert c["actual_weight"] == "Actual Weight" and c["billed_weight"] == "Wt X"


def test_content_weight_pair_must_respect_a_premapped_billed_weight():
    # Billed Weight (30, 40) is mapped by header; both Wt X and Wt Y fit below it, so there is no single answer
    t = tab(["Billed Weight", "Wt X", "Wt Y", "Total"], [("30", "5", "1", "5.00"), ("40", "6", "2", "7.50")], "12.50")
    c = cols(t, WEIGHTS)
    assert c["billed_weight"] == "Billed Weight" and c.get("actual_weight") is None


def test_content_weight_only_writes_fields_in_the_schema():
    t = tab(["Wt", "Lbs", "Total"], [("7.3", "10", "5.00"), ("22", "22", "7.50")], "12.50")
    assert "billed_weight" not in cols(t, sch(m.FieldSpec("actual_weight", "decimal")))


def test_content_reads_abbreviated_headers_from_canonical_tokens():
    t = tab(["Trk", "Amt"], [("A1", "5.00"), ("A2", "7.50")], "12.50")
    c = cols(t, m.CanonicalSchema("s", [m.FieldSpec("tracking_number", "str"), m.FieldSpec("total", "decimal")], "total"))
    assert (c["tracking_number"], c["total"]) == ("Trk", "Amt")


def test_content_billed_weight_is_never_below_actual():
    t = tab(["Wt", "Billed Wt", "Total"], [("7.3", "10", "5.00"), ("22", "22", "7.50")], "12.50")
    c = cols(t, sch(m.FieldSpec("actual_weight", "decimal"), m.FieldSpec("billed_weight", "decimal")))
    assert (c["actual_weight"], c["billed_weight"]) == ("Wt", "Billed Wt")


AMBIG = tab(["Tracking", "A", "B"], [("T1", "10.00", "10.00"), ("T2", "20.00", "20.00")], "30.00")
AMBIG_SCHEMA = m.CanonicalSchema("s", [m.FieldSpec("tracking_number", "str", synonyms=["tracking"]),
                                       m.FieldSpec("freight", "decimal"), m.FieldSpec("total", "decimal")], "total")


def test_content_does_not_guess_between_identical_money_columns():
    mp = m.propose_by_content(AMBIG, AMBIG_SCHEMA)
    assert mp.columns.get("freight") is None
    assert not m.validate(AMBIG, AMBIG_SCHEMA, mp).ok


def test_content_wrong_total_column_is_rejected_by_reconciliation():
    t = tab(["Tracking", "Fuel"], [("T1", "1.00"), ("T2", "2.00")], "65.10")
    res = m.validate(t, SCHEMA, m.propose_by_content(t, SCHEMA))
    assert not res.ok


ARITH = m.CanonicalSchema("s", [m.FieldSpec("tracking_number", "str", synonyms=["tracking"]), m.FieldSpec("freight", "decimal"),
                                m.FieldSpec("fuel", "decimal"), m.FieldSpec("total", "decimal")], "total")


def arith_table(stated, bump=None, other=False):
    # Gross = Freight + Fuel on every row: (10+i) + 1.00 = 11+i; sum over i<100 is 6050.00
    rows = [(f"T{i}", f"{10 + i}.00", "1.00", f"{11 + i + (5 if i == bump else 0)}.00", *(["3.00"] if other else []))
            for i in range(100)]
    return tab(["Tracking", "Freight", "Fuel", "Gross", *(["Other"] if other else [])], rows, stated)


def test_content_total_tolerates_one_percent_arithmetic_disagreement():
    # Other is a second total candidate, so the arithmetic filter runs: Gross agrees on 99/100 rows, Other on none
    t = arith_table("6055.00", bump=50, other=True)
    mp = m.propose_by_content(t, ARITH)
    assert mp.columns["total"] == "Gross" and m.validate(t, ARITH, mp).ok


def test_content_mapping_with_wrong_control_total_is_rejected():
    t = arith_table("6051.00")  # off by 1.00
    mp = m.propose_by_content(t, ARITH)
    res = m.validate(t, ARITH, mp)
    assert mp.columns["total"] == "Gross" and any("stated total" in e for e in res.errors)


def test_clean_csv_is_still_mapped_by_heuristic():  # regression guard: passes today
    rows, mp = m.ingest_table(read_any(DATA / "inv_2026-09.csv"), INVOICE_SCHEMA, [])
    assert mp.proposed_by == "heuristic" and len(rows) == 100


ACC = m.CanonicalSchema("acc", [m.FieldSpec("tracking_number", "str"), m.FieldSpec("ship_date", "date"),
                                m.FieldSpec("service", "enum", enum=["GROUND", "2DAY"],
                                            enum_synonyms={"GROUND": ["GND"], "2DAY": ["2DA"]}),
                                m.FieldSpec("dest_zip", "str"), m.FieldSpec("zone", "int"),
                                m.FieldSpec("total", "decimal")], "total")


def test_unseen_headers_are_mapped_offline_and_validate():
    t = tab(["Ref", "Shp Dte", "Kind", "Zip To", "Zne", "Gross"],
            [("CP090001828", "2026-09-01", "GND", "60601", "7", "5.00"),
             ("CP090001829", "2026-09-02", "2DA", "10001", "4", "7.50"),
             ("CP090001830", "2026-09-03", "GND", "30301", "6", "10.00")], "22.50")
    rows, mp = m.ingest_table(t, ACC, [])
    assert [r["service"] for r in rows] == ["GROUND", "2DAY", "GROUND"]
    assert sum(r["total"] for r in rows) == D("22.50") and mp.proposed_by == "content"


def test_ambiguous_unseen_headers_are_rejected():  # regression guard: passes today, must keep passing
    with pytest.raises(m.MappingRejected):
        m.ingest_table(AMBIG, AMBIG_SCHEMA, [])
