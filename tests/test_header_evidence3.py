"""Issue #14, third batch: dimension units, the word "code", and yes/no residential flags."""
import pytest

import sightline.ingest.mapping as m
from corpora.parcel_invoices.plugin import INVOICE_SCHEMA
from sightline.ingest.tables import RawRow, RawTable


def table(header, *columns, context=""):
    n = len(columns[0])
    rows = [RawRow(f"row {i + 2}", [c[i] for c in columns]) for i in range(n)]
    return RawTable("t.csv", list(header), rows, context)


def cols(t, schema=INVOICE_SCHEMA):
    return m.propose_heuristic(t, schema).columns


ZIPS = ["98101", "10001-1234"]


# A. dimension columns in a non-inch unit are never mapped (rules are in inches)
@pytest.mark.parametrize("unit", ["cm", "mm", "m", "ft"])
def test_non_inch_dimension_units_stay_unmapped(unit):
    t = table([f"Len ({unit})", f"Wid ({unit})", f"Ht ({unit})"], ["10", "12"], ["8", "9"], ["4", "5"])
    got = cols(t)
    assert got["length"] is None and got["width"] is None and got["height"] is None


def test_combined_dims_in_cm_stay_unmapped():
    got = cols(table(["Dims (cm)"], ["10x8x4", "12x9x6"]))
    assert got["length"] is None and got["width"] is None and got["height"] is None


def test_inch_dimension_units_still_map():
    t = table(["Len (in)", "Wid [IN]", "Ht (in)"], ["10", "12"], ["8", "9"], ["4", "5"])
    got = cols(t)
    assert (got["length"], got["width"], got["height"]) == ("Len (in)", "Wid [IN]", "Ht (in)")


# B. "code" is a real token; postal/post/zip code collapse to zip
@pytest.mark.parametrize("header", ["Post Code", "Postal Code", "Zip Code", "ZIP CODE", "postalCode"])
def test_zip_phrases_collapse_to_zip(header):
    assert m.tokenize_header(header)[0] == ["zip"]


@pytest.mark.parametrize("header,field", [
    ("Dest Zip Code", "dest_zip"), ("Destination Postal Code", "dest_zip"), ("Orig Post Code", "origin_zip"),
])
def test_zip_code_headers_still_map(header, field):
    assert cols(table([header], ZIPS))[field] == header


@pytest.mark.parametrize("header", ["Dest Code", "Origin Code"])
def test_bare_code_is_not_zip_evidence(header):
    got = cols(table([header], ZIPS))
    assert got["dest_zip"] is None and got["origin_zip"] is None


def test_service_code_header_is_not_service():
    assert cols(table(["Service Code"], ["GND", "2DA"]))["service"] is None


# C. Y/N values mean residential only when the header says residential
def test_plugin_enum_synonyms_have_no_yes_no():
    syns = {s.lower() for ss in INVOICE_SCHEMA.get("address_type").enum_synonyms.values() for s in ss}
    assert not syns & {"y", "n", "yes", "no"}


def test_yes_no_under_delivery_type_is_not_value_mapped():
    mp = m.propose_heuristic(table(["Delivery Type"], ["Y", "N", "Y"]), INVOICE_SCHEMA)
    assert mp.value_maps.get("address_type", {}) == {}


def test_yes_no_under_residential_header_is_value_mapped():
    mp = m.propose_heuristic(table(["Is Resi"], ["Y", "No", "yes"]), INVOICE_SCHEMA)
    assert mp.columns["address_type"] == "Is Resi"
    assert mp.value_maps["address_type"] == {"Y": "RES", "No": "COM", "yes": "RES"}


def test_mixed_yes_no_and_other_values_under_residential_header_fail_closed():
    mp = m.propose_heuristic(table(["Resid?"], ["Y", "maybe"]), INVOICE_SCHEMA)
    assert mp.columns["address_type"] is None
