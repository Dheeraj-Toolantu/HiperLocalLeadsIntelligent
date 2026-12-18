import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { Badge, Bars, Notice, Stat } from "../components/ui";

export default function DashboardPage() {
  const [d, setD] = useState<any>(null);
  const [days, setDays] = useState(30);
  const [searches, setSearches] = useState<any[]>([]);
  const [sid, setSid] = useState<string>("");
  useEffect(() => { api("/searches").then((r) => setSearches(r.searches)); }, []);
  useEffect(() => { api("/dashboard", { params: { days, search_id: sid || undefined } }).then(setD); }, [days, sid]);
  if (!d) return <div className="empty">Loading dashboard…</div>;
  const k = d.kpis;
  return (
    <>
      <div className="page-head">
        <div>
          <h1>Demand dashboard</h1>
          <div className="muted">Lead volume, intent, location, sources and review outcomes from permitted sources.</div>
        </div>
        <div className="row">
          <select value={sid} onChange={(e) => setSid(e.target.value)} style={{ width: 280 }} aria-label="Saved search">
            <option value="">All searches & inbound enquiries</option>
            {searches.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
          <select value={days} onChange={(e) => setDays(+e.target.value)} style={{ width: 140 }} aria-label="Date range">
            <option value={7}>Last 7 days</option>
            <option value={30}>Last 30 days</option>
            <option value={90}>Last 90 days</option>
          </select>
        </div>
      </div>
      <div className="grid g5">
        <Stat label="Leads discovered" value={k.leads} hint="Excluding likely duplicates" />
        <Stat label="High / very high intent" value={k.high_intent} hint="Score ≥ 60 (ranking estimate)" />
        <Stat label="Relevance rate" value={k.relevance_rate == null ? "—" : `${k.relevance_rate}%`} hint="Qualified ÷ reviewed · pilot target 60%" />
        <Stat label="Validated service area" value={k.location_validated_rate == null ? "—" : `${k.location_validated_rate}%`} hint="Locality-level service location · target 70%" />
        <Stat label="Median signal age" value={k.median_signal_age_hours == null ? "—" : `${k.median_signal_age_hours} h`} hint="Source timestamp → retrieval" />
      </div>

      <div className="card" style={{ marginTop: 14 }}>
        <h2>Lead funnel</h2>
        <div className="funnel">
          {d.funnel.map((f: any) => (
            <div key={f.stage}><div className="n">{f.count}</div><div className="s">{f.stage === "contacted" ? "contacted (where permitted)" : f.stage}</div></div>
          ))}
        </div>
      </div>

      <div className="grid g3" style={{ marginTop: 14 }}>
        <div className="card"><Bars title="Intent distribution" data={d.intent.map((x: any) => ({ label: x.label, count: x.count }))} labelWidth={170} /></div>
        <div className="card"><Bars title="Score bands" data={d.score_bands} labelWidth={100} /></div>
        <div className="card"><Bars title="Review outcomes" data={d.review_outcomes.map((x: any) => ({ label: x.label, count: x.count }))} labelWidth={120} /></div>
      </div>
      <div className="grid g3" style={{ marginTop: 14 }}>
        <div className="card">
          <Bars title="Demand by locality" data={d.localities} labelWidth={120} />
          <div className="tiny" style={{ marginTop: 8 }}>Only leads with locality-level location quality. <Link to="/map">Open demand map →</Link></div>
        </div>
        <div className="card"><Bars title="Location relevance" data={d.location_types.map((x: any) => ({ label: x.label, count: x.count }))} labelWidth={160} /></div>
        <div className="card"><Bars title="Product / service" data={d.products} labelWidth={130} /></div>
      </div>

      <div className="card" style={{ marginTop: 14 }}>
        <h2>Source performance</h2>
        <table>
          <thead><tr><th>Source</th><th>Health</th><th>Volume</th><th>Duplicates</th><th>Avg signal age</th><th>Errors</th><th>User-rated relevance</th><th>Est. cost</th><th>Cost / qualified</th></tr></thead>
          <tbody>
            {d.sources.map((s: any) => (
              <tr key={s.source}>
                <td>{s.source}</td>
                <td><Badge tone={s.health === "active" ? "good" : s.health === "paused" ? "warn" : "bad"}>{s.health}</Badge></td>
                <td>{s.volume}</td><td>{s.duplicates}</td>
                <td>{s.avg_signal_age_hours == null ? "—" : `${s.avg_signal_age_hours} h`}</td>
                <td>{s.errors}</td>
                <td>{s.relevance_rate == null ? "—" : `${s.relevance_rate}%`}</td>
                <td>${s.est_cost}</td><td>{s.cost_per_qualified == null ? "—" : `$${s.cost_per_qualified}`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="grid g2" style={{ marginTop: 14 }}>
        <div className="card">
          <h2>Keyword performance</h2>
          <table>
            <thead><tr><th>Phrase</th><th>Matched</th><th>Qualified</th><th>Not relevant</th><th>Relevance</th></tr></thead>
            <tbody>
              {d.keywords.map((k: any) => (
                <tr key={k.keyword}><td>{k.keyword}</td><td>{k.matched}</td><td>{k.qualified}</td><td>{k.not_relevant}</td><td>{k.relevance_rate == null ? "—" : `${k.relevance_rate}%`}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="card">
          <h2>Operational metrics</h2>
          <div className="kv">
            <div>Search runs</div><div>{d.ops.runs} ({d.ops.runs_with_source_issues} with skipped/blocked sources)</div>
            <div>Items fetched</div><div>{d.ops.items_fetched}</div>
            <div>Avg processing time</div><div>{d.ops.avg_processing_ms} ms per run</div>
            <div>Duplicate rate</div><div>{d.ops.duplicate_rate}%</div>
            <div>Exports</div><div>{d.ops.exports} ({d.ops.export_rows} rows)</div>
            <div>Opt-out / suppression events</div><div>{d.ops.opt_out_events} · {d.ops.suppression_entries} active entries</div>
            <div>Awaiting human review</div><div>{d.ops.needs_review} leads</div>
          </div>
          <Notice tone="info">Scores rank opportunities; they are not purchase probabilities. Targets are pilot hypotheses to validate with design partners.</Notice>
        </div>
      </div>
    </>
  );
}
