"""Negotiation pack: rate-renewal asks priced from the shipper's own invoices.

Carrier renewals are won with numbers the carrier cannot argue with: the
shipper's own volume, mix and what each concession is worth on it. This
module turns audited invoice lines plus the verified agreement into that
evidence. Every figure is computed by code from contract-correct prices
(what each shipment *should* have cost), so billing errors found by the audit
do not inflate the baseline.

Sections:
  profile   shipments, spend and mix by service and by zone
  drivers   what pushes cost up: DIM (dimensional) weight, residential fees,
            address corrections, unpriced charges
  levers    the value of each standard ask on this exact volume, e.g. +1
            discount point per service, a larger DIM divisor, a lower fuel %,
            a smaller residential fee, a capped GRI (general rate increase)
  accuracy  verifiable overbilling found by the audit, as the case for an
            audit-and-credit clause

``annualize`` scales sample-period totals linearly (e.g. 3 months x 4). The
multiplier is printed next to every annualized number; seasonality is not
modelled.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import replace
from decimal import Decimal

from corpora.parcel_invoices.contract import RateAgreement, money

ZERO = Decimal("0.00")


def unique_shipments(lines: list[dict]) -> list[dict]:
    seen: set[str] = set()
    out = []
    for ln in lines:
        if ln.get("line_type", "SHIP") != "SHIP" or ln["tracking_number"] in seen:
            continue
        seen.add(ln["tracking_number"])
        out.append(ln)
    return out


def _price(terms: RateAgreement, ln: dict, gri: Decimal = Decimal(0)) -> tuple[int, int, Decimal]:
    zone = terms.zone_for(ln["dest_zip"])
    wt = terms.billable_weight(ln["actual_weight"], ln["length"], ln["width"], ln["height"])
    net = terms.net_transport(ln["service"], zone, wt, gri_pct=gri)
    return zone, wt, net


def _total(terms: RateAgreement, ships: list[dict], gri: Decimal = Decimal(0)) -> Decimal:
    tot = ZERO
    for ln in ships:
        _, _, net = _price(terms, ln, gri)
        tot += net + terms.fuel(net)
    return tot


def _share(part: Decimal, whole: Decimal) -> Decimal:
    return (part / whole * 100).quantize(Decimal("0.1")) if whole else Decimal("0.0")


def profile(terms: RateAgreement, ships: list[dict]) -> dict:
    by_svc = defaultdict(lambda: {"shipments": 0, "spend": ZERO})
    by_zone = defaultdict(lambda: {"shipments": 0, "spend": ZERO})
    total = ZERO
    for ln in ships:
        zone, _, net = _price(terms, ln)
        cost = net + terms.fuel(net)
        total += cost
        for agg, key in ((by_svc, ln["service"]), (by_zone, zone)):
            agg[key]["shipments"] += 1
            agg[key]["spend"] += cost
    rows = lambda agg: [{"key": k, "shipments": v["shipments"], "spend_usd": money(v["spend"]),  # noqa: E731
                         "share_pct": _share(v["spend"], total),
                         "avg_usd": money(v["spend"] / v["shipments"])} for k, v in sorted(agg.items())]
    return {"shipments": len(ships), "contract_spend_usd": money(total), "by_service": rows(by_svc),
            "by_zone": rows(by_zone)}


def drivers(terms: RateAgreement, ships: list[dict], lines: list[dict]) -> dict:
    dim_n, dim_extra = 0, ZERO
    for ln in ships:
        zone, wt, net = _price(terms, ln)
        actual = max(math.ceil(Decimal(ln["actual_weight"])), 1)
        if wt > actual:
            dim_n += 1
            base = terms.net_transport(ln["service"], zone, actual)
            dim_extra += (net + terms.fuel(net)) - (base + terms.fuel(base))
    resi = [ln for ln in ships if ln["address_type"] == "RES"]
    billed_resi = sum((ln["residential_fee"] for ln in lines if ln["residential_fee"] > ZERO), ZERO)
    addr = sum((ln["address_correction_fee"] for ln in lines), ZERO)
    other = sum((ln["other_charge"] for ln in lines if ln["other_charge"] > ZERO), ZERO)
    n = len(ships) or 1
    return {"dim_shipments": dim_n, "dim_share_pct": _share(Decimal(dim_n), Decimal(n)),
            "dim_extra_usd": money(dim_extra),
            "residential_shipments": len(resi), "residential_share_pct": _share(Decimal(len(resi)), Decimal(n)),
            "residential_fees_billed_usd": money(billed_resi),
            "address_corrections_billed_usd": money(addr), "unpriced_charges_billed_usd": money(other)}


def levers(terms: RateAgreement, ships: list[dict], gri_headline: Decimal = Decimal("5.9"),
           gri_cap: Decimal = Decimal("3.9"), divisor: int = 166) -> list[dict]:
    base = _total(terms, ships)
    out = []
    for svc in sorted({ln["service"] for ln in ships}):
        better = {k: (v + 1 if k[0] == svc else v) for k, v in terms.discounts.items()}
        alt = replace(terms, discounts=better)
        out.append({"lever": f"+1 discount point on {svc}", "ask": f"{svc} discounts each 1 point deeper",
                    "saves_usd": money(base - _total(alt, ships))})
    alt = replace(terms, dim_divisor=divisor)
    out.append({"lever": f"DIM divisor {terms.dim_divisor} -> {divisor}",
                "ask": f"dimensional weight divisor of {divisor}", "saves_usd": money(base - _total(alt, ships))})
    alt = replace(terms, fuel_pct=terms.fuel_pct - 1)
    out.append({"lever": f"Fuel {terms.fuel_pct}% -> {terms.fuel_pct - 1}%", "ask": "fuel surcharge 1 point lower",
                "saves_usd": money(base - _total(alt, ships))})
    resi_n = sum(1 for ln in ships if ln["address_type"] == "RES" and ln["residential_fee"] > ZERO)
    out.append({"lever": f"Residential fee ${terms.residential_fee} -> ${terms.residential_fee - 1}",
                "ask": "residential surcharge $1.00 lower", "saves_usd": money(Decimal(resi_n))})
    after_head, after_cap = _total(terms, ships, gri_headline), _total(terms, ships, gri_cap)
    out.append({"lever": f"Cap 2027 increase at {gri_cap}% (headline {gri_headline}%)",
                "ask": f"general rate increase capped at {gri_cap}%", "saves_usd": money(after_head - after_cap)})
    return sorted(out, key=lambda r: r["saves_usd"], reverse=True)


def build(terms: RateAgreement, lines: list[dict], recoverable_usd: float | None = None,
          annualize: int = 4, **lever_kw) -> dict:
    ships = unique_shipments(lines)
    lv = levers(terms, ships, **lever_kw)
    for r in lv:
        r["annualized_usd"] = money(r["saves_usd"] * annualize)
    return {"profile": profile(terms, ships), "drivers": drivers(terms, ships, lines), "levers": lv,
            "accuracy": {"verifiable_overbilling_usd": None if recoverable_usd is None else money(recoverable_usd)},
            "annualize": annualize, "agreement": terms.source_file}


def render_markdown(pack: dict) -> str:
    p, d, k = pack["profile"], pack["drivers"], pack["annualize"]
    out = [f"# Rate renewal brief ({pack['agreement'] or 'rate agreement'})", "",
           f"Sample: **{p['shipments']} shipments**, contract-correct spend **${p['contract_spend_usd']:,.2f}** "
           f"(freight + fuel). Annualized figures = sample x {k}; seasonality not modelled.", "",
           "## What each ask is worth", "", "| Ask | Sample $ | Annualized $ |", "| --- | ---: | ---: |"]
    out += [f"| {r['ask']} | {r['saves_usd']:,.2f} | {r['annualized_usd']:,.2f} |" for r in pack["levers"]]
    out += ["", "## Cost drivers", "",
            f"- DIM weight sets the price on **{d['dim_shipments']}** shipments ({d['dim_share_pct']}%), adding "
            f"**${d['dim_extra_usd']:,.2f}** over actual-weight pricing.",
            f"- Residential: {d['residential_shipments']} shipments ({d['residential_share_pct']}%); "
            f"${d['residential_fees_billed_usd']:,.2f} in residential fees billed.",
            f"- Address corrections billed: ${d['address_corrections_billed_usd']:,.2f}. "
            f"Charges the agreement does not price: ${d['unpriced_charges_billed_usd']:,.2f}.", "",
            "## Mix", "", "| Service | Shipments | Spend $ | Share | Avg $ |", "| --- | ---: | ---: | ---: | ---: |"]
    out += [f"| {r['key']} | {r['shipments']} | {r['spend_usd']:,.2f} | {r['share_pct']}% | {r['avg_usd']:,.2f} |"
            for r in p["by_service"]]
    out += ["", "| Zone | Shipments | Spend $ | Share |", "| --- | ---: | ---: | ---: |"]
    out += [f"| {r['key']} | {r['shipments']} | {r['spend_usd']:,.2f} | {r['share_pct']}% |" for r in p["by_zone"]]
    acc = pack["accuracy"]["verifiable_overbilling_usd"]
    if acc is not None:
        out += ["", "## Billing accuracy", "",
                f"The audit found **${acc:,.2f}** of verifiable overbilling in this sample. "
                "Ask for an audit-and-credit clause: errors found by the shipper's audit are credited "
                "without a separate claim for each one."]
    out += ["", "_Every figure is computed by code from the verified agreement and the invoices. "
            "Each lever is priced alone; levers interact, so they do not simply add up._", ""]
    return "\n".join(out)
