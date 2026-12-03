"""Pay gate: decide what to pay on each invoice *before* it is paid.

An audit that runs after payment turns every error into a refund chase. The
pay gate runs first and gives accounts payable one decision per invoice:

    APPROVE    nothing found; pay the stated total
    SHORT-PAY  pay the stated total minus the verifiable overcharges billed on
               this invoice, and file the claims below for the difference
    HOLD       the file could not be verified (its rows or total did not
               reconcile), so nobody should pay it until a person looks

Items that need a person (``judgment_required``) never change the amount by
default. They are listed with the charge in question so a reviewer can decide;
``hold_judgment=True`` withholds those charges too, for teams that prefer to
pay disputed items only after the carrier explains them.

Every number here is computed by code from the audit's findings and the
invoice's own stated total. Each claim carries its evidence and the dispute
deadline from the agreement's dispute clause, counted from the invoice date.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from corpora.parcel_invoices.contract import money
from sightline.core.schema import AuditResult, Finding

ZERO = Decimal("0.00")


@dataclass
class Claim:
    claim_id: str
    invoice_id: str
    invoice_date: str | None
    dispute_by: str | None
    days_left: int | None
    rule: str
    title: str
    amount_usd: Decimal
    tracking_numbers: list[str]
    evidence: list[str]
    contract_clause: str
    dispute_note: str


@dataclass
class Review:
    finding_id: str
    invoice_id: str
    title: str
    amount_in_question: Decimal | None
    what_to_check: str


@dataclass
class Decision:
    invoice_id: str
    file: str
    invoice_date: str | None
    stated_total: Decimal | None
    decision: str  # APPROVE | SHORT-PAY | HOLD
    withheld_verifiable: Decimal = ZERO
    withheld_judgment: Decimal = ZERO
    pay_now: Decimal | None = None
    dispute_by: str | None = None
    days_left: int | None = None
    reason: str = ""
    claims: list[Claim] = field(default_factory=list)
    reviews: list[Review] = field(default_factory=list)


def _deadline(invoice_date: str | None, window: int | None, today: date) -> tuple[str | None, int | None]:
    if not invoice_date or window is None:
        return None, None
    try:
        d = date.fromisoformat(str(invoice_date)[:10])
    except ValueError:
        return None, None
    due = d + timedelta(days=window)
    return due.isoformat(), (due - today).days


def _billed_on(f: Finding) -> dict[str, Decimal | None]:
    raw = f.keys.get("billed_on") or {}
    return {k: (None if v is None else Decimal(str(v))) for k, v in raw.items()}


def _clause(f: Finding, contract_file: str) -> str:
    for c in f.citations:
        if c.file == contract_file:
            return f"{c.location}: {c.snippet}".strip(": ")
    return ""


def decide(result: AuditResult, files: list[dict], dispute_days: int | None, contract_file: str = "",
           rejected_files: list[str] | None = None, today: date | None = None,
           hold_judgment: bool = False) -> list[Decision]:
    """One decision per invoice file. ``files`` is the plugin's ``stats['files']``."""
    today = today or date.today()
    by_inv: dict[str, Decision] = {}
    for fi in files:
        inv = fi.get("invoice_id") or fi["file"]
        due, left = _deadline(fi.get("invoice_date"), dispute_days, today)
        stated = Decimal(str(fi["stated_total"])) if fi.get("stated_total") is not None else None
        by_inv[inv] = Decision(inv, fi["file"], fi.get("invoice_date"), stated, "APPROVE",
                               dispute_by=due, days_left=left)

    n = 0
    for f in result.findings:
        alloc = _billed_on(f)
        for inv, amt in alloc.items():
            d = by_inv.get(inv)
            if d is None:
                continue  # billed on an invoice outside this batch; nothing to gate here
            if f.classification == "verifiable" and amt is not None and amt > ZERO:
                n += 1
                d.withheld_verifiable += amt
                d.claims.append(Claim(
                    claim_id=f"C{n:03d}", invoice_id=inv, invoice_date=d.invoice_date,
                    dispute_by=d.dispute_by, days_left=d.days_left, rule=f.rule, title=f.title,
                    amount_usd=money(amt), tracking_numbers=list(f.keys.get("tracking_numbers", [])),
                    evidence=[f"{c.file} | {c.location}" for c in f.citations if c.file != contract_file],
                    contract_clause=_clause(f, contract_file), dispute_note=f.dispute_note))
            elif f.classification == "judgment_required":
                q = f.facts.get("amount_in_question")
                q = Decimal(str(q)) if q is not None else None
                d.reviews.append(Review(f.id, inv, f.title, q, f.explanation))
                if hold_judgment and q:
                    d.withheld_judgment += q

    k = 0
    for d in by_inv.values():  # number claims in the order AP will read them
        d.claims.sort(key=lambda c: (-c.amount_usd, c.rule))
        for c in d.claims:
            k += 1
            c.claim_id = f"C{k:03d}"
    for d in by_inv.values():
        d.withheld_verifiable = money(d.withheld_verifiable)
        d.withheld_judgment = money(d.withheld_judgment)
        withheld = d.withheld_verifiable + d.withheld_judgment
        d.pay_now = money(d.stated_total - withheld) if d.stated_total is not None else None
        if withheld > ZERO:
            d.decision = "SHORT-PAY"
            parts = [f"{len(d.claims)} verifiable overcharge(s) ${d.withheld_verifiable:,.2f}"] if d.claims else []
            if d.withheld_judgment:
                parts.append(f"${d.withheld_judgment:,.2f} held for review")
            d.reason = "; ".join(parts)
        else:
            d.reason = "no verifiable overcharges"
        if d.reviews:
            d.reason += f"; {len(d.reviews)} item(s) for a person to check"

    out = list(by_inv.values())
    for name in rejected_files or []:
        out.append(Decision(name, name, None, None, "HOLD", pay_now=None,
                            reason="file could not be verified: rows or stated total did not reconcile, "
                                   "so its lines were not trusted. A person must review it before payment."))
    return out


def summary(decisions: list[Decision]) -> dict:
    stated = sum((d.stated_total or ZERO) for d in decisions if d.decision != "HOLD")
    pay = sum((d.pay_now or ZERO) for d in decisions if d.decision != "HOLD")
    claims = [c for d in decisions for c in d.claims]
    soonest = min((c.days_left for c in claims if c.days_left is not None), default=None)
    return {"invoices": len(decisions),
            "approve": sum(d.decision == "APPROVE" for d in decisions),
            "short_pay": sum(d.decision == "SHORT-PAY" for d in decisions),
            "hold": sum(d.decision == "HOLD" for d in decisions),
            "stated_usd": money(stated), "pay_now_usd": money(pay), "withheld_usd": money(stated - pay),
            "claims": len(claims), "claims_usd": money(sum((c.amount_usd for c in claims), ZERO)),
            "soonest_deadline_days": soonest}


CLAIM_COLUMNS = ["claim_id", "invoice_id", "invoice_date", "dispute_by", "days_left", "tracking_numbers",
                 "rule", "title", "amount_usd", "evidence", "contract_clause", "dispute_note"]


def claims_csv(decisions: list[Decision]) -> str:
    """One row per claim, in the shape a carrier dispute portal or a shared
    spreadsheet takes. Multi-value cells are joined with '; '."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(CLAIM_COLUMNS)
    for d in decisions:
        for c in d.claims:
            w.writerow([c.claim_id, c.invoice_id, c.invoice_date or "", c.dispute_by or "",
                        "" if c.days_left is None else c.days_left, "; ".join(c.tracking_numbers), c.rule,
                        c.title, f"{c.amount_usd:.2f}", "; ".join(c.evidence), c.contract_clause, c.dispute_note])
    return buf.getvalue()


def as_dict(d: Decision) -> dict:
    s = lambda v: None if v is None else str(v)  # noqa: E731
    return {"invoice_id": d.invoice_id, "file": d.file, "invoice_date": d.invoice_date,
            "stated_total": s(d.stated_total), "decision": d.decision,
            "withheld_verifiable": s(d.withheld_verifiable), "withheld_judgment": s(d.withheld_judgment),
            "pay_now": s(d.pay_now), "dispute_by": d.dispute_by, "days_left": d.days_left, "reason": d.reason,
            "claims": [{**c.__dict__, "amount_usd": s(c.amount_usd)} for c in d.claims],
            "reviews": [{**r.__dict__, "amount_in_question": s(r.amount_in_question)} for r in d.reviews]}


def run(files=None, today: date | None = None, hold_judgment: bool = False, persist: bool = True):
    """Audit ``files`` (default: the sample pack) and gate every invoice in it."""
    from sightline.core import store
    from sightline.core.engine import run_audit

    result, plugin = run_audit("parcel_invoices", files, persist=persist)
    decisions = decide(result, plugin.stats.get("files", []), plugin.terms.dispute_days,
                       plugin.terms.source_file, plugin.stats.get("files_rejected", []), today, hold_judgment)
    if persist:
        store.save_pay_decisions(result.run_id, decisions)
    return result, plugin, decisions
