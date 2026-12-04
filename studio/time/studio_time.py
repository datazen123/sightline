#!/usr/bin/env python3
"""Time ledger: log human minutes, record agent runs, report where time went.

Human minutes are the evidence for the hours-per-week claim. Log them yourself, as you
work; never back-fill from memory (people misjudge AI speedups; see docs/research.md).

  studio_time.py start review --issue 3        # start a timer
  studio_time.py stop                          # stop it, logs the minutes
  studio_time.py log 6 review --issue 3 --note "read diff, ok"
  studio_time.py agent --issue 3 --agent planner --model sonnet --tokens 21000 --seconds 48
  studio_time.py ci --issue 3 --conclusion success --url https://...
  studio_time.py report [--since 7d] [--format md|json]
  studio_time.py verify-numbers draft.md facts.json
"""

import argparse
import json
import re
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
HUMAN = DATA / "human.jsonl"
AGENTS = DATA / "agents.jsonl"
CI = DATA / "ci.jsonl"
TIMER = DATA / ".timer.json"
CATEGORIES = ["review", "decide", "fix-agent-mistake", "talk-to-founder", "other"]


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def append(path: Path, rec: dict) -> None:
    DATA.mkdir(exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(rec) + "\n")


def read(path: Path, since: datetime | None = None) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        if since and datetime.strptime(rec["ts"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) < since:
            continue
        out.append(rec)
    return out


def assumptions() -> dict:
    return json.loads((HERE / "assumptions.json").read_text())


# ---------- commands ----------

def cmd_log(a) -> None:
    if a.minutes <= 0 or a.minutes > 600:
        sys.exit("minutes must be between 0 and 600")
    rec = {"ts": now(), "minutes": a.minutes, "category": a.category, "issue": a.issue, "note": a.note}
    append(HUMAN, rec)
    print(f"logged {a.minutes} min {a.category}" + (f" on #{a.issue}" if a.issue else ""))


def cmd_start(a) -> None:
    if TIMER.exists():
        sys.exit("a timer is already running; run `stop` first")
    DATA.mkdir(exist_ok=True)
    TIMER.write_text(json.dumps({"t0": time.time(), "category": a.category, "issue": a.issue, "note": a.note}))
    print(f"timer started: {a.category}")


def cmd_stop(a) -> None:
    if not TIMER.exists():
        sys.exit("no timer running")
    t = json.loads(TIMER.read_text())
    minutes = max(1, round((time.time() - t["t0"]) / 60))
    TIMER.unlink()
    append(HUMAN, {"ts": now(), "minutes": minutes, "category": t["category"], "issue": t["issue"],
                   "note": a.note or t.get("note")})
    print(f"logged {minutes} min {t['category']}")


def cmd_agent(a) -> None:
    append(AGENTS, {
        "ts": now(), "issue": a.issue, "agent": a.agent, "model": a.model, "tokens": a.tokens,
        "seconds": a.seconds, "rework": a.rework, "findings": a.findings, "tests_added": a.tests_added,
        "verdict": a.verdict, "note": a.note,
    })
    print(f"recorded {a.agent} on #{a.issue}")


def cmd_ci(a) -> None:
    append(CI, {"ts": now(), "issue": a.issue, "conclusion": a.conclusion, "url": a.url})
    print(f"recorded CI {a.conclusion} on #{a.issue}")


def build_report(since: datetime | None) -> dict:
    asm = assumptions()
    prices = asm["price_per_million_tokens_usd"]
    human, agents, ci = read(HUMAN, since), read(AGENTS, since), read(CI, since)

    by_cat = defaultdict(int)
    for h in human:
        by_cat[h["category"]] += h["minutes"]

    issues: dict = defaultdict(lambda: {"human_min": 0, "agent_s": 0, "tokens": 0, "cost_usd": 0.0,
                                         "tests_added": 0, "findings": 0, "rework": False,
                                         "ci": None, "agents": []})
    for h in human:
        if h.get("issue") is not None:
            issues[h["issue"]]["human_min"] += h["minutes"]
    agent_stats: dict = defaultdict(lambda: {"runs": 0, "seconds": 0, "tokens": 0, "cost_usd": 0.0,
                                             "findings": 0, "model": None})
    for r in agents:
        cost = r["tokens"] / 1e6 * prices.get(r["model"], 0)
        it = issues[r["issue"]]
        it["agent_s"] += r["seconds"]
        it["tokens"] += r["tokens"]
        it["cost_usd"] += cost
        it["tests_added"] += r.get("tests_added") or 0
        it["findings"] += r.get("findings") or 0
        it["rework"] = it["rework"] or bool(r.get("rework"))
        it["agents"].append(r["agent"])
        s = agent_stats[r["agent"]]
        s["runs"] += 1
        s["seconds"] += r["seconds"]
        s["tokens"] += r["tokens"]
        s["cost_usd"] += cost
        s["findings"] += r.get("findings") or 0
        s["model"] = r["model"]
    for c in ci:
        if c.get("issue") is not None:
            issues[c["issue"]]["ci"] = c["conclusion"]

    worked = [i for i in issues.values() if i["agents"]]
    logged = [i for i in worked if i["human_min"] > 0]
    avg_human = round(sum(i["human_min"] for i in logged) / len(logged), 1) if logged else None
    fixed = sum(v for k, v in asm["fixed_weekly_minutes"].items() if not k.startswith("_"))
    projection = None
    if avg_human is not None:
        per_issue_week = avg_human * asm["issues_per_week"]
        projection = {
            "issues_per_week_assumed": asm["issues_per_week"],
            "avg_human_min_per_issue_measured": avg_human,
            "issue_minutes_per_week": round(per_issue_week),
            "fixed_minutes_per_week_assumed": fixed,
            "hours_per_week": round((per_issue_week + fixed) / 60, 1),
        }
    return {
        "since": since.strftime("%Y-%m-%d") if since else "all",
        "human_minutes_total": sum(by_cat.values()),
        "human_minutes_by_category": dict(by_cat),
        "issues_worked": len(worked),
        "issues_with_human_minutes_logged": len(logged),
        "agent_seconds_total": sum(i["agent_s"] for i in worked),
        "agent_tokens_total": sum(i["tokens"] for i in worked),
        "est_model_cost_usd_total": round(sum(i["cost_usd"] for i in worked), 2),
        "issues_needing_rework": sum(1 for i in worked if i["rework"]),
        "ci_green": sum(1 for i in worked if i["ci"] == "success"),
        "per_issue": {str(k): {**v, "cost_usd": round(v["cost_usd"], 3)} for k, v in sorted(issues.items(), key=lambda kv: int(kv[0]))},
        "per_agent": {k: {**v, "cost_usd": round(v["cost_usd"], 3)} for k, v in sorted(agent_stats.items())},
        "projection": projection,
    }


def render_md(r: dict) -> str:
    L = [f"# Time report (since {r['since']})", ""]
    p = r["projection"]
    if p:
        L += [f"**Projected human load: {p['hours_per_week']} h/week**", "",
              f"= {p['avg_human_min_per_issue_measured']} min/issue (measured) × "
              f"{p['issues_per_week_assumed']} issues/week (assumed) + "
              f"{p['fixed_minutes_per_week_assumed']} min fixed (assumed)", ""]
    else:
        L += ["**Projection: not available — no human minutes logged against issues yet.**", ""]
    L += ["| Measure | Value |", "|---|---|",
          f"| Issues worked | {r['issues_worked']} |",
          f"| …with human minutes logged | {r['issues_with_human_minutes_logged']} |",
          f"| Human minutes | {r['human_minutes_total']} |",
          f"| Agent runtime (min) | {round(r['agent_seconds_total'] / 60, 1)} |",
          f"| Agent tokens | {r['agent_tokens_total']:,} |",
          f"| Est. model cost (USD) | {r['est_model_cost_usd_total']} |",
          f"| Needed rework | {r['issues_needing_rework']} |",
          f"| CI green | {r['ci_green']} |", ""]
    if r["human_minutes_by_category"]:
        L += ["## Where human time went", "", "| Category | Min |", "|---|---|"]
        L += [f"| {k} | {v} |" for k, v in sorted(r["human_minutes_by_category"].items(), key=lambda kv: -kv[1])]
        L.append("")
    L += ["## Per issue", "", "| # | Human min | Agent min | Tokens | $ | Tests | Findings | Rework | CI |",
          "|---|---|---|---|---|---|---|---|---|"]
    for k, i in r["per_issue"].items():
        hm = i["human_min"] or "—"
        L.append(f"| {k} | {hm} | {round(i['agent_s'] / 60, 1)} | {i['tokens']:,} | {i['cost_usd']} | "
                 f"{i['tests_added']} | {i['findings']} | {'yes' if i['rework'] else 'no'} | {i['ci'] or '—'} |")
    L += ["", "## Per agent", "", "| Agent | Model | Runs | Min | Tokens | $ | Findings |", "|---|---|---|---|---|---|---|"]
    for k, s in r["per_agent"].items():
        L.append(f"| {k} | {s['model']} | {s['runs']} | {round(s['seconds'] / 60, 1)} | {s['tokens']:,} | "
                 f"{s['cost_usd']} | {s['findings']} |")
    return "\n".join(L) + "\n"


def parse_since(s: str | None) -> datetime | None:
    if not s:
        return None
    m = re.fullmatch(r"(\d+)d", s)
    if m:
        return datetime.now(timezone.utc) - timedelta(days=int(m.group(1)))
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)


def cmd_report(a) -> None:
    r = build_report(parse_since(a.since))
    print(json.dumps(r, indent=2) if a.format == "json" else render_md(r))


_NUM = re.compile(r"\d[\d,]*\.?\d*")


def numbers(text: str) -> set[str]:
    out = set()
    for m in _NUM.findall(text):
        v = m.replace(",", "").rstrip(".")
        try:
            out.add(str(float(v)))
        except ValueError:
            pass
    return out


def cmd_verify(a) -> None:
    """Every number in a draft must appear somewhere in the facts JSON."""
    draft = Path(a.draft).read_text()
    facts = Path(a.facts).read_text()
    bad = sorted(numbers(draft) - numbers(facts), key=float)
    if bad:
        print("Numbers not found in facts:", ", ".join(bad))
        sys.exit(1)
    print("All numbers verified against facts.")


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    lg = sub.add_parser("log")
    lg.add_argument("minutes", type=int)
    lg.add_argument("category", choices=CATEGORIES)
    lg.add_argument("--issue", type=int)
    lg.add_argument("--note")
    st = sub.add_parser("start")
    st.add_argument("category", choices=CATEGORIES)
    st.add_argument("--issue", type=int)
    st.add_argument("--note")
    sp = sub.add_parser("stop")
    sp.add_argument("--note")
    ag = sub.add_parser("agent")
    ag.add_argument("--issue", type=int, required=True)
    ag.add_argument("--agent", required=True)
    ag.add_argument("--model", required=True, choices=["haiku", "sonnet", "opus"])
    ag.add_argument("--tokens", type=int, required=True)
    ag.add_argument("--seconds", type=int, required=True)
    ag.add_argument("--rework", action="store_true")
    ag.add_argument("--findings", type=int, default=0)
    ag.add_argument("--tests-added", type=int, default=0)
    ag.add_argument("--verdict")
    ag.add_argument("--note")
    ci = sub.add_parser("ci")
    ci.add_argument("--issue", type=int, required=True)
    ci.add_argument("--conclusion", required=True, choices=["success", "failure", "cancelled"])
    ci.add_argument("--url")
    rp = sub.add_parser("report")
    rp.add_argument("--since")
    rp.add_argument("--format", choices=["md", "json"], default="md")
    vn = sub.add_parser("verify-numbers")
    vn.add_argument("draft")
    vn.add_argument("facts")
    a = p.parse_args(argv)
    {"log": cmd_log, "start": cmd_start, "stop": cmd_stop, "agent": cmd_agent, "ci": cmd_ci,
     "report": cmd_report, "verify-numbers": cmd_verify}[a.cmd](a)


if __name__ == "__main__":
    main()
