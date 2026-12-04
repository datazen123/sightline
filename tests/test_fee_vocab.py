"""General fee wording seen across carriers maps to the right optional fee field."""
import pytest

from corpora.parcel_invoices.plugin import INVOICE_SCHEMA
from sightline.ingest.mapping import propose_heuristic
from sightline.ingest.tables import RawRow, RawTable

BASE = ["Tracking", "Ship Date", "Service", "Dest ZIP", "Zone", "Actual Wt", "Billed Wt",
        "Net Freight", "Fuel Surcharge"]


@pytest.mark.parametrize("header,field", [
    ("Resid Sur", "residential_fee"), ("Residential Surcharge", "residential_fee"), ("Resi Fee", "residential_fee"),
    ("Addr Fix", "address_correction_fee"), ("Address Correction Fee", "address_correction_fee"),
    ("Other Acc", "other_charge"), ("Accessorial", "other_charge"), ("Misc Fee", "other_charge"),
])
def test_fee_header_maps(header, field):
    t = RawTable("t.csv", [*BASE, header], [RawRow("row 2", ["1Z1", "2026-01-02", "GROUND", "46201", "2",
                                                             "1", "1", "9.00", "0.77", "4.85"])])
    assert propose_heuristic(t, INVOICE_SCHEMA).columns[field] == header


def test_fuel_surcharge_still_maps_to_fuel():
    t = RawTable("t.csv", BASE, [RawRow("row 2", ["1Z1", "2026-01-02", "GROUND", "46201", "2", "1", "1",
                                                  "9.00", "0.77"])])
    assert propose_heuristic(t, INVOICE_SCHEMA).columns["fuel"] == "Fuel Surcharge"
