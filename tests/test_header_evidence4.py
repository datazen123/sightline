"""Issue #14, fourth batch: dimension units are an allow-list; negated residential headers do not map."""
import pytest

import sightline.ingest.mapping as m
from corpora.parcel_invoices.plugin import INVOICE_SCHEMA
from sightline.ingest.tables import RawRow, RawTable


def table(header, *columns):
    rows = [RawRow(f"row {i + 2}", [c[i] for c in columns]) for i in range(len(columns[0]))]
    return RawTable("t.csv", list(header), rows, "")


def cols(t):
    return m.propose_heuristic(t, INVOICE_SCHEMA).columns


DIMS = ["100x50x40", "90x40x30"]


@pytest.mark.parametrize("unit", ["centimetres", "meter", "foot", "yards", "cms"])
def test_unknown_dims_units_stay_unmapped(unit):
    got = cols(table([f"Dims ({unit})"], DIMS))
    assert got["length"] is None and got["width"] is None and got["height"] is None


@pytest.mark.parametrize("unit", ["inches", "in", "LxWxH"])
def test_inch_or_layout_dims_units_still_map(unit):
    h = f"Dims ({unit})"
    got = cols(table([h], DIMS))
    assert got["length"] == got["width"] == got["height"] == h


@pytest.mark.parametrize("header", ["Is Not Residential", "Non-Residential"])
def test_negated_residential_header_does_not_map(header):
    assert cols(table([header], ["Y", "N", "Y"]))["address_type"] is None
