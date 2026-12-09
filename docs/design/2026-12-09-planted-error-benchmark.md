# Design: Planted-Error Verification Benchmark

**Status:** proposal · **Owner:** Alex Kim · **Date:** 2026-12-09

## One line

A public test of how well AI systems catch planted errors, comparing **AI alone**, **AI plus deterministic (rule-based, non-AI) code checks**, and **AI plus checks plus a human for anything unsure**.

## Why

| Signal | Source |
|---|---|
| Gartner expects 40% of enterprises to demote or switch off autonomous AI agents by 2027 because of governance gaps | [Gartner, May 2026](https://gartner.com/en/newsroom/press-releases/2026-05-26-gartner-says-applying-uniform-governance-across-ai-agents-will-lead-to-enterprise-ai-agent-failure) |
| 97% of organizations with AI model breaches lacked proper AI access controls | [IBM, 2025](https://newsroom.ibm.com/2025-07-30-ibm-report-13-of-organizations-reported-breaches-of-ai-models-or-applications,-97-of-which-reported-lacking-proper-ai-access-controls) |
| Open-source maintainers are buried in AI-written vulnerability reports | [curl, Jan 2026](https://daniel.haxx.se/blog/2026/01/26/the-end-of-the-curl-bug-bounty/) |

Sightline already scores itself against planted errors (`eval/seeded_issues*.json`). This turns that into a public benchmark others can run.

## Tracks

```mermaid
flowchart TB
  B[Benchmark] --> T1[Track 1: Documents<br/>contracts, invoices, deal rooms]
  B --> T2[Track 2: Security reports<br/>AI-written vulnerability reports]
  B --> T3[Track 3: Citations<br/>claims vs cited sources, EN/KO]
  T1 --> S[Same scoring]
  T2 --> S
  T3 --> S
```

| Track | Items | Planted error types | Ground truth |
|---|---|---|---|
| 1 Documents | Existing Sightline corpora (CRE deal room, parcel invoices) | Wrong numbers, conflicting terms, arithmetic slips | `seeded_issues*.json` |
| 2 Security reports | curl reports: 49 public slop + 161 CVE-linked ([research/ai-report-triage](../../research/ai-report-triage/README.md)) | Invented code, false missing-check claims, non-reproducing PoCs | curl's own labels |
| 3 Citations | Synthetic answers with citations, English and Korean | Claim not in source, wrong page, invented source | Generated with known answers |

## Scoring

| Metric | Meaning |
|---|---|
| Catch rate (recall) | Planted errors found ÷ planted errors |
| False alarms (precision) | Real findings ÷ all findings |
| Routing calibration | Of items sent to a human, how many truly needed one, and how many that needed one were sent |
| Cost per item | Tokens or dollars, so cheap checks get credit |

Three arms per track: `ai_only`, `ai_plus_checks`, `ai_plus_checks_plus_human` (with human answers simulated from ground truth, labelled as such).

## Build plan

1. **Week 1:** freeze item formats and the scorer; port Track 1 from the existing eval.
2. **Week 2:** Track 2 Layer 1 (done, baseline in `research/ai-report-triage`), then Layer 2 reachability.
3. **Week 3:** Track 3 generator (English first, then Korean).
4. **Week 4:** package as an [Inspect](https://inspect.aisi.org.uk/) task set (the open evaluation framework from the UK AI Security Institute, used by Epoch AI and METR), and write a short paper for arXiv.

## Open questions

- Release only item IDs plus fetch scripts for Track 2 (current choice), or ask HackerOne/curl about redistributing report text?
- Who are the first outside reviewers? Candidates: Seth Larson (PSF), the CiteAudit authors.
