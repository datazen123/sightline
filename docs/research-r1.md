# Research note R1: what to improve next in Sightline

Date: 2026-12-04. Scope: parcel and freight invoice audit for small and
mid-size shippers and third-party logistics providers (3PLs).

## Method and honesty statement

- Every fetch of the allowed hosts failed: owasp.org, genai.owasp.org,
  arxiv.org, simonwillison.net, www.supplychaindive.com, www.freightwaves.com
  did not resolve in this session (network allowlist). Vendor hosts such as
  www.lateshipment.com failed the same way.
- Therefore **no claim below is Verified**. Everything comes from web-search
  summaries and is labelled **Unverified**. To upgrade, allow those hosts and
  re-run; each row has the URL to open.
- Most error-rate figures come from audit vendors who sell the service. Treat
  them as marketing-grade ceilings, not benchmarks.
- Evidence of Sightline's own behaviour is not covered here; this note is
  external research only.

Acronyms used: CSV (comma-separated values), XLSX (Excel workbook), PDF
(portable document format), EDI (electronic data interchange), X12 (the ANSI
accredited EDI standard), ANSI (American National Standards Institute), LTL
(less-than-truckload), 3PL (third-party logistics provider), DIM (dimensional
weight), LLM (large language model), OWASP (Open Worldwide Application
Security Project), OCR (optical character recognition), F1 (harmonic mean of
precision and recall), TMS (transportation management system), .eml (saved
email message file).

## 1. Common invoice errors and published rates

### 1a. Rates

| Claim | Source (URL) | Status |
|---|---|---|
| 15-20% of parcel invoices contain errors (enterprise research) | https://www.traxtech.com/blog/parcel-bill-auditing-at-enterprise-scale | Unverified |
| 2020 Journal of Commerce study of 77 shippers: average invoice inaccuracy 20.8% (cited second-hand; the summary notes no published method) | via search summary of the Traxtech page above | Unverified |
| Auditing recovers about 1-5% of total shipping spend; another vendor says 2-5% | https://www.easypost.com/?p=11959 and the Traxtech page | Unverified |
| 2-8% of carrier invoice value is refund-eligible for mid-market e-commerce | https://www.lateshipment.com/blog/parcel-audit-and-refund-recovery/ (search result; exact page for the 2-8% not confirmed) | Unverified |
| 3-5% of parcel spend lost to invoice errors (weight overrides, duplicates) | https://invoicedataextraction.com/blog/parcel-carrier-invoice-audit | Unverified |
| Freight (all modes) error rate 5-15% of spend; manual programs 5-8%, managed programs 1-2% | https://www.nuvocargo.com/blog-posts/freight-invoice-errors-hidden-costs and https://www.lojistic.com/blog/freight-invoice-auditing-common-errors-that-inflate-shipping-costs (which page holds which figure not confirmed) | Unverified |
| Another vendor: typical carrier billing error rate 2-3% | https://www.wwex.com/shipping-resources/freight-audit-explained (not confirmed) | Unverified |

Reading: error rate (share of invoices touched) runs 2-20% depending on who
counts. Recovery is the safer number to use in marketing: low single-digit
percent of spend. No independent, peer-reviewed rate was found.

### 1b. Parcel error types

| Error type | Evidence | Sightline rule today | Source | Status |
|---|---|---|---|---|
| DIM weight mistakes | Frequent in audits; one case study cites 3,670 DIM errors | DIM overbilling | https://deposco.com/blog/parcel-audit-case-study-carrier-billing-errors/ | Unverified |
| Late delivery / service guarantee refunds | Refundable but claim windows are short (one source: 15 days from invoice date) | None | https://www.lateshipment.com/blog/parcel-audit-and-refund-recovery/ | Unverified |
| Duplicate shipments | Same shipment billed twice on one invoice | Duplicate tracking | https://www.easypost.com/?p=11959 | Unverified |
| Misapplied surcharges (residential, delivery area) | Listed as common | Residential on commercial | same | Unverified |
| Rate not matching contract | Core audit check | None (no contract-rate input) | same | Unverified |
| Address correction fees | Not confirmed as common by the search; no rate found | Repeated address correction | n/a | Unverified (no evidence found) |

### 1c. LTL (less-than-truckload) errors

| Finding | Source | Status |
|---|---|---|
| LTL is the hardest mode to audit; reweigh and reclass (reclassification) can swing individual shipments by 5-25% | https://www.wearewarp.com/tools/reweigh-reclass-audit and https://www.supplychainbrain.com/logistics/ltl-truckload-services/blog/15883038/what-happens-to-a-freight-quote-after-the-truck-leaves | Unverified |
| A reweigh fee depends on a weight discrepancy; a reclass fee on a freight-class change; a reclass can also change fuel and accessorials at once | https://www.wearewarp.com/tools/reweigh-reclass-audit | Unverified |
| Accessorials (liftgate, residential, limited access, inside delivery, detention) are the most common source of surprises | https://www.wearewarp.com/warp-blogs/freight-invoice-audit-guide | Unverified |
| Risk-based sampling: audit all LTL, all invoices with accessorials, and those above a dollar threshold (vendor claim) | https://www.lojistic.com/blog/freight-invoice-auditing-common-errors-that-inflate-shipping-costs | Unverified |
| No independent LTL percentage of wrong invoices found | search summary | Unverified |

### 1d. 3PL warehouse invoice errors

| Error type | Source | Status |
|---|---|---|
| Quote vs invoice mismatch: receiving, storage, account fees added beyond quoted pick/pack | https://amzprep.com/3pl-invoice-audit/ | Unverified |
| Pick fees not matching order data (orders x units x line items x contract rate); multi-line orders mis-billed | https://racklify.com/encyclopedia/how-to-audit-a-3pl-invoice-warehouse-storage-pick-fees-hidden-charges/ | Unverified |
| Packaging billed above cost or double-billed on top of a bundled pick fee | same | Unverified |
| Storage: small volumes billed as full pallets, fractional bin miscounts, storage billed on stock already shipped, aging-stock surcharges | https://www.extensiv.com/blog/3pl-billing-accuracy and Racklify page | Unverified |
| Duplicates, wrong rate tier, vague admin or compliance or relabel fees not in contract | https://invoicedataextraction.com/blog/3pl-invoice-reconciliation-guide | Unverified |
| Suggested practice: monthly 10-20% line-by-line spot check against rate card, order export and inventory report | https://3plcenter.com/how-to-audit-your-3pl-invoice/ | Unverified |
| No published 3PL error rate found | search summary | Unverified |

Key point: 3PL checks need a second input (order export, inventory report,
rate card), not just the invoice.

## 2. Input formats auditors receive

| Format | What the evidence says | Source | Status |
|---|---|---|---|
| Carrier CSV | FedEx alone publishes several layouts: CSV invoice file, ASC X12 (110 air, 210 motor freight), and a fixed-length 250-byte record. One parser cannot cover them | https://www.fedex.com/content/dam/fedex/us-united-states/services/FedEx_CSV-EDI_Implementation_Guide-October2021.pdf | Unverified |
| EDI 210 (motor carrier freight details and invoice, X12) | Fixed structure, but carriers populate segments differently | https://www.truecommerce.com/edi-transaction-codes/edi-210/ | Unverified |
| Shipments split across many invoice lines | Audit begins by regrouping fragmented lines by tracking number; column naming differences hurt most here | https://invoicedataextraction.com/blog/parcel-carrier-invoice-audit | Unverified |
| Vendors normalise "hundreds of carrier formats" to a common data model, or use AI extraction without templates | https://nshift.com/products/audit | Unverified |
| PDF and emailed (.eml) invoices | Search found no data on prevalence; common for LTL and small carriers (assumption, not sourced) | n/a | Unverified |

What breaks parsing most (partly inferred; only the first two have a source):

1. Differing column names and layouts per carrier (sourced above).
2. One shipment spread over several rows (sourced above).
3. PDF tables: merged cells, multi-page tables, scanned images needing OCR
   (inference, not sourced).
4. Currency, date and decimal formats; units (lb vs kg) (inference).
5. Header rows, subtotals and notes embedded in data rows (inference).

## 3. LLM failure modes on numbers and tables

| Finding | Source | Status |
|---|---|---|
| Models reliably produce correctly shaped output, so a hallucinated value usually passes schema validation; schema checks alone are insufficient | https://www.nutrient.io/blog/extraction-hallucination-detection/ | Unverified |
| Typical digit errors: off by 1,000x, sign flips, transposed digits | same | Unverified |
| Mitigation: grounding, i.e. check each extracted value literally appears in the source document | same; also a Google patent summary | Unverified |
| Mitigation: arithmetic consistency (line items, subtotals, tax, grand total reconcile) | https://arxiv.org/pdf/2511.05547 | Unverified |
| Mitigation: plausibility gates, and prefer extracting nothing over extracting wrong | https://www.bill.com/engineering/hyper-accurate-invoice-extraction-for-supplier-payments-plus | Unverified |
| Mitigation: route low-confidence items to a human | Nutrient page above | Unverified |
| One paper reports hallucination metric 0.10 (LLM + OCR) vs 0.03 (logic-aware validation); metric denominator unclear | https://arxiv.org/pdf/2608.16763 | Unverified |
| Ignore: a blog "postmortem" claiming 14% to 0.002% error; figures look unreliable | https://dev.to/johalputt/postmortem-how-a-gpt-4o-hallucination-caused-incorrect-billing-calculations-for-1k-enterprise-5210 | Unverified, distrust |

No rigorous independent benchmark of digit-level error rates on invoice
tables was found.

## 4. Prompt-injection defenses (OWASP LLM01)

| Pattern | What it is | Source | Status |
|---|---|---|---|
| Risk definition | LLM01 Prompt Injection: inputs alter model behaviour in unintended ways; indirect injection arrives via documents | https://genai.owasp.org/llmrisk/llm01/ (2025) and https://genai.owasp.org/llm2026/llm012026-prompt-injection/ (2026) | **Verified** (https://genai.owasp.org/llmrisk/llm01-prompt-injection/ read 2026-12-04: segregate untrusted content, validate output formats with deterministic code, least privilege, human-in-the-loop) |
| Root cause | Instructions and data are processed together without clear separation | https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html | Unverified |
| Treat all retrieved or user content as untrusted; constrain role, allowed actions and output format | Radware summary of OWASP: https://www.radware.com/cyberpedia/owasp-top-llm/ | Unverified |
| Spotlighting: delimiting, datamarking (interleave a marker token), encoding. Authors recommend datamarking over delimiting | https://arxiv.org/abs/2403.14720 | **Verified** (abstract read 2026-12-04: attack success from >50% to <2% with GPT-family models) |
| Reported effect: attack success from over 50% to under 2% in the authors' tests | same | Unverified |
| Weakness: an attack string with no spaces escapes datamarking; marker may need to be randomised | same | Unverified |
| No filter or prompt pattern eliminates the risk (secondary reports of OWASP and NIST position) | search summary | Unverified |

Practical stack for Sightline (design advice, built on the above):

1. Document text goes in a clearly marked data block, never in the system
   prompt; use randomised datamarking, not just delimiters.
2. LLM gets only findings the code computed, plus minimal raw text; no tools,
   no network, no write actions.
3. Output check: every number in the explanation must be in the set of
   code-computed values (matches CLAUDE.md rule 1); reject otherwise.
4. Output check for injected content: no URLs, instructions or text outside
   the template fields.
5. Red-team fixtures: invoices with "ignore previous instructions" in a
   memo or address field.

## 5. Blind evaluation

| Point | Source | Status |
|---|---|---|
| Evaluation data leaking into training or prompts inflates scores; measure contamination per benchmark | https://arxiv.org/pdf/2310.18018 | Unverified |
| Private or retro holdout sets built after the fact, shown to match the original distribution | https://arxiv.org/abs/2410.09247 | Unverified |
| Hidden test sets still allow overfitting through repeated queries | https://arxiv.org/html/2505.18102 (CapBencher discussion) | Unverified |

Applied to Sightline (design advice, not sourced):

- The person or agent writing detection rules must not write the test
  invoices. Have a separate author seed errors, keep the answer key out of
  the repo working tree the code author sees, and do not tune on it.
- Never paste test invoices into prompts used to build the rules.
- Keep two sets: a dev set (tune freely) and a sealed set (score once per
  release). Retire sealed items after they are seen.
- Score per rule, not just overall:
  - Precision = true flags / all flags (cost: false disputes with carriers).
  - Recall = true flags / all seeded errors (cost: missed refunds).
  - F1 = 2PR / (P + R). Also report dollars recovered vs dollars missed.
- Include clean invoices and near-misses (legit residential fee, legit
  address correction) so precision is measurable.

## 6. Top 5 improvements, ranked by impact

| Rank | Improvement | Tied to finding | Why |
|---|---|---|---|
| 1 | Contract-rate and rate-card input: check billed rate vs negotiated rate, plus late-delivery (service guarantee) refunds with claim-window deadline | 1a, 1b (rate mismatch and late deliveries are core checks Sightline lacks) | Biggest recoverable dollars; deadline countdown is a clear selling point |
| 2 | Format-robust ingestion: column-mapping layer with per-carrier profiles, regrouping of multi-line shipments, FedEx CSV profile first, EDI 210 reader later | 2 | Parsing is the main adoption blocker; small shippers receive messy files |
| 3 | Code-side number verification and grounding for PDF extraction: each value must appear in source text, line totals must reconcile, otherwise flag for human review (never guess) | 3 | Protects the rule that code computes every number; builds trust |
| 4 | LTL and 3PL rule packs: reweigh/reclass, accessorial vs rate card; 3PL pick/pack, storage and packaging vs rate card plus order export | 1c, 1d | Opens the 3PL market; LTL variance is large per shipment |
| 5 | Sealed blind evaluation set, authored separately, with per-rule precision/recall published in the README, plus injection red-team fixtures and a number-allowlist output check | 4, 5 | Credible marketing claim ("measured, not promised"); also guards LLM01 |

## Gaps to close next

- Allow owasp.org, genai.owasp.org, arxiv.org, simonwillison.net,
  www.supplychaindive.com, www.freightwaves.com in the session network
  settings, then fetch and upgrade rows to Verified.
- Seek an independent source for error rates (trade press, carrier filings).
- Confirm prevalence of PDF and .eml invoices with real interviews.

> Verification note: the research agent could not fetch pages from its tool. The orchestrator re-checked the two prompt-injection sources directly on 2026-12-04 and upgraded them. Everything else stays **Unverified**, especially vendor error and recovery rates.
