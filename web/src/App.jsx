import { useEffect, useState } from "react";

const money = (v) => (v == null ? "" : v.toLocaleString("en-US", { style: "currency", currency: "USD" }));

export default function App() {
  const [corpora, setCorpora] = useState([]);
  const [corpus, setCorpus] = useState("parcel_invoices");
  const [files, setFiles] = useState([]);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [filter, setFilter] = useState("all");
  const [open, setOpen] = useState(null);
  const [gate, setGate] = useState(null);
  const [holdJudgment, setHoldJudgment] = useState(false);
  const [copied, setCopied] = useState("");

  useEffect(() => {
    fetch("/corpora").then((r) => r.json()).then(setCorpora).catch(() => setError("API not reachable on :8000"));
  }, []);

  async function post(path, extra = {}) {
    setBusy(true);
    setError("");
    setResult(null);
    setGate(null);
    const body = new FormData();
    body.append("corpus", corpus);
    for (const [k, v] of Object.entries(extra)) body.append(k, v);
    for (const f of files) body.append("files", f);
    try {
      const r = await fetch(path, { method: "POST", body });
      const j = await r.json();
      if (!r.ok) throw new Error(j.detail || r.statusText);
      return j;
    } catch (err) {
      setError(String(err.message || err));
      return null;
    } finally {
      setBusy(false);
    }
  }

  async function run(e) {
    e.preventDefault();
    const j = await post("/audit");
    if (j) setResult(j);
  }

  async function payCheck() {
    const j = await post("/paycheck", { hold_judgment: holdJudgment });
    if (j) setGate(j);
  }

  async function copyClaims() {
    try {
      await navigator.clipboard.writeText(gate.claims_csv);
      setCopied("Claims CSV copied");
    } catch {
      setCopied("Copy blocked: select the text below instead");
    }
  }

  const shown = (result?.findings || []).filter((f) => filter === "all" || f.classification === filter);
  const recoverable = (result?.findings || [])
    .filter((f) => f.classification === "verifiable")
    .reduce((s, f) => s + (f.amount_usd || 0), 0);

  return (
    <main>
      <header>
        <h1>Sightline</h1>
        <p className="sub">Code computes, AI explains. Every finding cites its file and row or page.</p>
      </header>

      <form onSubmit={run} className="card">
        <label>
          Corpus
          <select value={corpus} onChange={(e) => setCorpus(e.target.value)}>
            {corpora.map((c) => (
              <option key={c.name} value={c.name}>{c.title}</option>
            ))}
          </select>
        </label>
        <label>
          Files <span className="hint">(leave empty to audit the bundled synthetic sample)</span>
          <input type="file" multiple onChange={(e) => setFiles([...e.target.files])} />
        </label>
        <div className="actions">
          <button disabled={busy}>{busy ? "Working..." : "Run audit"}</button>
          {corpus === "parcel_invoices" && (
            <>
              <button type="button" className="secondary" disabled={busy} onClick={payCheck}>Pay check</button>
              <label className="inline">
                <input type="checkbox" checked={holdJudgment} onChange={(e) => setHoldJudgment(e.target.checked)} />
                also withhold charges a person must check
              </label>
            </>
          )}
        </div>
        {error && <p className="error">{error}</p>}
      </form>

      {gate && (
        <section className="card gate">
          <h2>Pay gate</h2>
          <p className="sub">
            Pay <b>{money(Number(gate.summary.pay_now_usd))}</b> of {money(Number(gate.summary.stated_usd))} stated.
            Withhold {money(Number(gate.summary.withheld_usd))} across {gate.summary.claims} claim(s).
          </p>
          <div className="scroll">
            <table>
              <thead>
                <tr><th>Invoice</th><th>Decision</th><th>Stated</th><th>Withhold</th><th>Pay now</th><th>Dispute by</th></tr>
              </thead>
              <tbody>
                {gate.decisions.map((d) => (
                  <tr key={d.invoice_id}>
                    <td>{d.invoice_id}</td>
                    <td><span className={`badge ${d.decision}`}>{d.decision}</span></td>
                    <td className="n">{d.stated_total == null ? "-" : money(Number(d.stated_total))}</td>
                    <td className="n">{money(Number(d.withheld_verifiable) + Number(d.withheld_judgment))}</td>
                    <td className="n">{d.pay_now == null ? "-" : money(Number(d.pay_now))}</td>
                    <td>{d.dispute_by ? `${d.dispute_by} (${d.days_left} days)` : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <ul className="claims">
            {gate.decisions.flatMap((d) => d.claims).map((c) => (
              <li key={c.claim_id}>
                <code>{c.claim_id}</code> {money(Number(c.amount_usd))} · {c.title}
                <small> · {c.tracking_numbers.join(", ") || c.invoice_id}</small>
              </li>
            ))}
          </ul>
          <button type="button" onClick={copyClaims}>Copy claims CSV</button>
          <span className="hint" aria-live="polite"> {copied}</span>
        </section>
      )}

      {result && (
        <>
          <section className="stats">
            <div><b>{result.findings.length}</b> findings</div>
            <div><b>{money(recoverable)}</b> verifiable impact</div>
            <div><b>{result.rejected_mappings.length}</b> rejected mappings</div>
            <div><b>{result.llm_cost_usd == null ? "n/a" : money(result.llm_cost_usd)}</b> LLM cost</div>
          </section>
          <div className="tabs">
            {["all", "verifiable", "judgment_required"].map((k) => (
              <button key={k} className={filter === k ? "on" : ""} onClick={() => setFilter(k)}>{k.replace("_", " ")}</button>
            ))}
          </div>
          <ul className="findings">
            {shown.map((f) => (
              <li key={f.id} className={`card ${f.classification}`}>
                <div className="row" onClick={() => setOpen(open === f.id ? null : f.id)}>
                  <span className="id">{f.id}</span>
                  <span className="title">{f.title}</span>
                  <span className={`badge ${f.classification}`}>{f.classification.replace("_", " ")}</span>
                  <span className="amt">{money(f.amount_usd)}</span>
                </div>
                <p>{f.explanation}</p>
                {open === f.id && (
                  <div className="detail">
                    <h4>Citations</h4>
                    <ul>
                      {f.citations.map((c, i) => (
                        <li key={i}><code>{c.file}</code> · {c.location}<br /><small>{c.snippet}</small></li>
                      ))}
                    </ul>
                    <h4>Dispute note</h4>
                    <p className="note">{f.dispute_note}</p>
                    <small>explained by: {f.explained_by}</small>
                  </div>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </main>
  );
}
