import shutil
from pathlib import Path

from sightline.core import store
from sightline.core.watch import fingerprint, watch_once

DATA = Path(__file__).resolve().parent.parent / "data" / "parcel"


def _stage(folder: Path, *names: str) -> None:
    for n in names:
        shutil.copy(DATA / n, folder / n)


def test_alerts_once_then_only_on_new_invoices(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    log = tmp_path / "alerts.jsonl"
    _stage(inbox, "rate_agreement.pdf", "inv_2026-09.csv", "inv_2026-10.xlsx")

    _, first = watch_once("parcel_invoices", inbox, log=log)
    assert len(first) == 8

    again, second = watch_once("parcel_invoices", inbox, log=log)
    assert second == [] and len(again.findings) == 8  # same problems, nobody paged twice

    _stage(inbox, "inv_2026-11.pdf")
    _, third = watch_once("parcel_invoices", inbox, log=log)
    assert sorted(f.rule for f in third) == ["duplicate_tracking", "fuel_rate_mismatch"]

    con = store.connect()
    n = con.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
    con.close()
    assert n == 10 and len(log.read_text().splitlines()) == 10


def test_fingerprint_ignores_run_ids_but_not_amounts(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    _stage(inbox, "rate_agreement.pdf", "inv_2026-09.csv")
    a, _ = watch_once("parcel_invoices", inbox, log=tmp_path / "a.jsonl")
    b, _ = watch_once("parcel_invoices", inbox, log=tmp_path / "a.jsonl")
    assert a.run_id != b.run_id
    assert [fingerprint(f) for f in a.findings] == [fingerprint(f) for f in b.findings]
    changed = a.findings[0].model_copy(update={"amount_usd": (a.findings[0].amount_usd or 0) + 1})
    assert fingerprint(changed) != fingerprint(a.findings[0])


def test_empty_folder_is_an_error(tmp_path):
    import pytest

    with pytest.raises(ValueError):
        watch_once("parcel_invoices", tmp_path)
