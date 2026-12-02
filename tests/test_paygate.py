import shutil
from datetime import date
from decimal import Decimal as D
from pathlib import Path

from fastapi.testclient import TestClient

from api.main import app
from corpora.parcel_invoices import paygate
from corpora.parcel_invoices.contract import parse_rate_agreement, verify_terms
from sightline.core import store
from sightline.core.schema import AuditResult

DATA = Path(__file__).resolve().parent.parent / "data" / "parcel"
TODAY = date(2026, 12, 2)


def _by_inv(decisions):
    return {d.invoice_id: d for d in decisions}


def test_dispute_window_is_read_cited_and_verified():
    terms, pages = parse_rate_agreement(DATA / "rate_agreement.pdf")
    assert terms.dispute_days == 90
    assert "90 days" in terms.citations["dispute_days"].text
    assert verify_terms(terms, pages) == []
    terms.dispute_days = 60  # a value the cited clause does not say
    assert any("dispute_days" in e for e in verify_terms(terms, pages))


def test_every_overcharge_is_allocated_exactly_once():
    result, _, _ = paygate.run(today=TODAY, persist=False)
    for f in result.findings:
        if f.classification != "verifiable":
            continue
        alloc = f.keys["billed_on"]
        assert sum(D(v) for v in alloc.values()) == D(str(f.amount_usd)).quantize(D("0.01")), f.rule


def test_short_pay_amounts_per_invoice():
    result, _, decisions = paygate.run(today=TODAY, persist=False)
    by = _by_inv(decisions)
    assert {d.decision for d in decisions} == {"SHORT-PAY"}
    # September: line-total error $10.00 + residential fee on a commercial address $4.85
    assert by["INV-260930"].withheld_verifiable == D("14.85")
    # October: missed discount, DIM weight, wrong zone, and the repeat address correction
    assert by["INV-261031"].withheld_verifiable == D("22.43") + D("3.99") + D("3.64") + D("18.00")
    # November: the duplicate (billed again in Nov) and the fuel % error
    assert by["INV-261130"].withheld_verifiable == D("26.11") + D("23.40")
    for d in decisions:
        assert d.pay_now == d.stated_total - d.withheld_verifiable
    s = paygate.summary(decisions)
    assert s["withheld_usd"] == D(str(result.stats["recoverable_usd"])) == D("112.42")
    assert s["claims"] == 8 and s["claims_usd"] == D("112.42")


def test_deadlines_count_from_invoice_date():
    _, _, decisions = paygate.run(today=TODAY, persist=False)
    by = _by_inv(decisions)
    assert by["INV-260930"].dispute_by == "2026-12-29" and by["INV-260930"].days_left == 27
    assert by["INV-261130"].dispute_by == "2027-02-28"
    assert all(c.dispute_by == by[c.invoice_id].dispute_by for d in decisions for c in d.claims)


def test_judgment_items_never_change_the_amount_unless_asked():
    _, _, base = paygate.run(today=TODAY, persist=False)
    _, _, held = paygate.run(today=TODAY, hold_judgment=True, persist=False)
    b, h = _by_inv(base), _by_inv(held)
    assert b["INV-260930"].withheld_judgment == D("0.00")
    assert h["INV-260930"].withheld_judgment == D("4.85")   # residential fee on "... LLC, Ste 210"
    assert h["INV-261031"].withheld_judgment == D("31.50")  # charge the agreement does not price
    assert len(b["INV-261031"].reviews) == 1 and b["INV-261031"].reviews[0].amount_in_question == D("31.50")


def test_unverifiable_file_is_held_not_paid(tmp_path):
    for p in DATA.iterdir():
        shutil.copy(p, tmp_path / p.name)
    csv = tmp_path / "inv_2026-09.csv"
    csv.write_text(csv.read_text().replace("$3,768.96", "$3,769.96"))  # stated total off by $1
    _, _, decisions = paygate.run(sorted(tmp_path.iterdir()), today=TODAY, persist=False)
    held = [d for d in decisions if d.decision == "HOLD"]
    assert [d.file for d in held] == ["inv_2026-09.csv"] and held[0].pay_now is None
    assert paygate.summary(decisions)["hold"] == 1


def test_clean_invoice_is_approved():
    result = AuditResult(run_id="r", corpus="parcel_invoices", findings=[])
    files = [{"file": "a.csv", "invoice_id": "INV-1", "invoice_date": "2026-11-30", "stated_total": "100.00"}]
    (d,) = paygate.decide(result, files, 90, today=TODAY)
    assert d.decision == "APPROVE" and d.pay_now == D("100.00") and not d.claims


def test_claims_csv_has_one_row_per_claim():
    _, _, decisions = paygate.run(today=TODAY, persist=False)
    lines = paygate.claims_csv(decisions).strip().splitlines()
    assert lines[0].split(",")[:3] == ["claim_id", "invoice_id", "invoice_date"]
    assert len(lines) == 9
    ids = [ln.split(",")[0] for ln in lines[1:]]
    assert ids == [f"C{i:03d}" for i in range(1, 9)]


def test_pay_decisions_are_stored():
    result, _, decisions = paygate.run(today=TODAY)
    con = store.connect()
    rows = con.execute("SELECT decision, invoices, withheld_usd FROM v_pay_gate WHERE run_id = ?",
                       [result.run_id]).fetchall()
    con.close()
    assert rows == [("SHORT-PAY", 3, 112.42)]


def test_paycheck_endpoint():
    files = [("files", (p.name, p.read_bytes())) for p in sorted(DATA.iterdir())]
    r = TestClient(app).post("/paycheck", data={"today": "2026-12-02"}, files=files)
    assert r.status_code == 200
    body = r.json()
    assert body["summary"]["short_pay"] == 3 and body["summary"]["withheld_usd"] == "112.42"
    assert body["claims_csv"].startswith("claim_id,")
    assert TestClient(app).post("/paycheck", data={"today": "12/02/2026"}).status_code == 400
