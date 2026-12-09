# AI vulnerability-report triage: first baseline (2026-12-09)

**Question:** can plain code (no AI) flag AI-generated "slop" security reports by checking whether the files, line numbers and functions they cite actually exist?

**Short answer: barely.** Only 12% of the slop reports cite something that doesn't exist. Most AI slop now cites real code, and the invention is in the reasoning, not the names. So existence checks are a cheap first layer, and the verifier has to go deeper.

```mermaid
flowchart LR
  R[Incoming report] --> E{Layer 1: do cited files,<br/>lines and functions exist?}
  E -- no --> H[Flag: likely invented]
  E -- yes --> C{Layer 2: is the claimed<br/>code path reachable?}
  C --> P{Layer 3: does the PoC<br/>build and reproduce?}
  P -- unsure --> M[Human maintainer]
```

## Data

| Label | Source | Count |
|---|---|---|
| `slop` | curl's public AI-slop list, curated by Daniel Stenberg ([gist](https://gist.github.com/bagder/07f7581f6e3d78ef37dfbfc81fd1d1cd)) | 49 |
| `valid` | HackerOne (bug bounty platform) reports linked from a confirmed curl CVE (Common Vulnerabilities and Exposures entry) in [curl.se/docs/vuln.json](https://curl.se/docs/vuln.json) | 161 |

- `labels.csv` holds IDs, labels, titles, filing date, the curl version current on that date, and the check results. **Report bodies are not stored here.** `triage.py fetch` downloads the public report JSON to a local `.cache/`.
- Each report is checked against the **curl release that was current when it was filed**. A first run against today's code wrongly flagged 37% of valid reports, because curl renames and removes internals over time.

## Layer 1 results (version-pinned existence checks)

| Rule | Slop caught | Valid wrongly flagged |
|---|---|---|
| Any unverifiable claim | 6/49 (12%) | 13/161 (8%) |
| 2+ unverifiable claims | 4/49 (8%) | 5/161 (3%) |
| ≥50% of claims unverifiable | 4/49 (8%) | 1/161 (1%) |

- **Coverage gap:** 13 of 49 slop reports (27%) and 47 of 161 valid ones (29%) cite no file or function the regexes recognise.
- **Why valid reports get flagged:** they cite another project's files (for example libssh), a proof-of-concept file the reporter wrote, or a function that the fix later added.
- **Caught examples:** invented helpers such as `curl_easy_setopt_timeout`, and outdated buffer APIs (`Curl_add_buffer`) cited for current-version bugs.

## What this means

1. Name-level hallucination is no longer the main signal. Stenberg himself [noted](https://social.kernel.org/notice/B1s5wTpUFiobVCIrVQ) that slop is now "less mind-numbingly stupid" but long and AI-written.
2. **Next layers to build:**
   - **Reachability:** is the cited function reachable from a public API or option?
   - **Guard detection:** does a bounds check the report says is missing actually exist?
   - **PoC reproduction:** build the proof-of-concept in a sandbox at the filed version.
3. These layers are the "code verifies, a person gets the unsure" pattern Sightline already uses for invoices.

## Limits

- Small sample, one project, labels curated by one maintainer. The slop list is a showcase, not every slop report.
- Regex extraction misses claims written in prose.
- This is a baseline to beat, not a detector to deploy.
