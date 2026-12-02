from decimal import Decimal as D
from pathlib import Path

from fastapi.testclient import TestClient

from api.main import app
from corpora.parcel_invoices import negotiate
from sightline.cli import dim_impact, gri_impact
from sightline.core.engine import run_audit

DATA = Path(__file__).resolve().parent.parent / "data" / "parcel"


def _pack():
    result, plugin = run_audit("parcel_invoices", persist=False)
    return negotiate.build(plugin.terms, plugin.lines, result.stats["recoverable_usd"]), plugin


def _lever(pack, prefix):
    return next(r for r in pack["levers"] if r["lever"].startswith(prefix))


def test_dim_lever_matches_the_dim_scenario():
    pack, _ = _pack()
    res = dim_impact(166)
    expected = -sum(r["delta_usd"] for r in res["rows"])
    assert _lever(pack, "DIM divisor")["saves_usd"] == expected == D("158.48")


def test_gri_cap_lever_matches_two_gri_scenarios():
    pack, _ = _pack()
    head = sum(r["after_usd"] for r in gri_impact(D("5.9")))
    cap = sum(r["after_usd"] for r in gri_impact(D("3.9")))
    assert _lever(pack, "Cap 2027")["saves_usd"] == head - cap


def test_fuel_lever_is_one_point_of_net_freight():
    pack, plugin = _pack()
    t = plugin.terms
    ships = negotiate.unique_shipments(plugin.lines)
    expected = D(0)
    for ln in ships:
        net = negotiate._price(t, ln)[2]
        expected += t.fuel(net) - (net * (t.fuel_pct - 1) / 100).quantize(D("0.01"), "ROUND_HALF_UP")
    assert _lever(pack, "Fuel")["saves_usd"] == expected


def test_profile_reconciles():
    pack, _ = _pack()
    p = pack["profile"]
    assert p["shipments"] == 299
    assert sum(r["shipments"] for r in p["by_service"]) == sum(r["shipments"] for r in p["by_zone"]) == 299
    assert sum(r["spend_usd"] for r in p["by_service"]) == p["contract_spend_usd"]
    assert abs(sum(r["share_pct"] for r in p["by_zone"]) - 100) <= D("0.5")


def test_levers_are_positive_and_annualized():
    pack, _ = _pack()
    assert all(r["saves_usd"] > 0 for r in pack["levers"])
    assert all(r["annualized_usd"] == r["saves_usd"] * 4 for r in pack["levers"])
    assert [r["saves_usd"] for r in pack["levers"]] == sorted((r["saves_usd"] for r in pack["levers"]), reverse=True)


def test_markdown_states_every_ask_and_the_multiplier():
    pack, _ = _pack()
    md = negotiate.render_markdown(pack)
    assert "sample x 4" in md and "$112.42" in md
    for r in pack["levers"]:
        assert r["ask"] in md


def test_negotiate_endpoint():
    files = [("files", (p.name, p.read_bytes())) for p in sorted(DATA.iterdir())]
    r = TestClient(app).post("/negotiate", data={"annualize": "4"}, files=files)
    assert r.status_code == 200 and r.json()["markdown"].startswith("# Rate renewal brief")
    assert TestClient(app).post("/negotiate", data={"annualize": "0"}).status_code == 400
