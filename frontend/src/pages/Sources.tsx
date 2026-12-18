import { useEffect, useState } from "react";
import { api, fmtDate } from "../api";
import { useAuth } from "../auth";
import { Badge, Notice, titleCase, useAsync } from "../components/ui";
import { AddSourceForm, SourceSetup } from "../components/SourceForms";

const healthTone = (h: string) => (h === "active" ? "good" : h === "paused" ? "warn" : "bad") as any;
const permTone = (p: string) => (p === "approved" ? "good" : p === "pending" ? "warn" : "bad") as any;

export default function SourcesPage() {
  const { can } = useAuth();
  const [sources, setSources] = useState<any[]>([]);
  const [sel, setSel] = useState<any>(null);
  const [errors, setErrors] = useState<any[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [licence, setLicence] = useState(false);
  const [uploadRes, setUploadRes] = useState<any>(null);
  const [perm, setPerm] = useState({ permission_status: "approved", legal_review_ref: "", note: "" });
  const [adding, setAdding] = useState(false);
  const { err, busy, run } = useAsync();
  const load = () => api("/sources").then((r) => { setSources(r.sources); setSel((cur: any) => (cur ? r.sources.find((s: any) => s.id === cur.id) || cur : cur)); });
  useEffect(() => { load(); }, []);
  useEffect(() => { if (sel) api(`/sources/${sel.id}/errors`).then((r) => setErrors(r.errors)); }, [sel?.id]);
  const govern = can("sources.manage") || can("sources.review");

  return (
    <>
      <div className="page-head"><div><h1>Source registry &amp; health</h1><div className="muted">Governed inventory of permitted sources: access method, permitted fields, purpose restrictions, retention, rate limits and review dates.</div></div>
        {can("sources.manage") && !adding && <button className="btn primary" onClick={() => setAdding(true)}>+ Add source</button>}
      </div>
      {adding && <AddSourceForm onCancel={() => setAdding(false)} onDone={(s) => { setAdding(false); load().then(() => setSel(s)); }} />}
      {err && <Notice tone="bad">{err}</Notice>}
      <Notice tone="info">Collection only runs from approved sources within their review date and quota. Revoked permissions, expired reviews, access restrictions and quota limits stop collection — the platform never uses evasion techniques.</Notice>
      <div className="card" style={{ padding: 0 }}>
        <table>
          <thead><tr><th>Source</th><th>Type</th><th>Permission</th><th>Health</th><th>Last success</th><th>Quota today</th><th>Retention</th><th>Errors</th></tr></thead>
          <tbody>
            {sources.map((s) => (
              <tr key={s.id} className={`click ${sel?.id === s.id ? "sel" : ""}`} onClick={() => setSel(s)}>
                <td><b>{s.name}</b><div className="tiny">{s.content_kind === "tenders" && <Badge tone="info">Tenders</Badge>} {s.connector_label}{s.access_method ? ` · ${s.access_method}` : ""}</div></td>
                <td className="small">{titleCase(s.source_type)}</td>
                <td><Badge tone={permTone(s.permission_status)}>{s.permission_status}</Badge>{s.review_date && <div className="tiny">review by {fmtDate(s.review_date).slice(0, 11)}</div>}</td>
                <td><Badge tone={healthTone(s.health_status)}>{s.health_status}</Badge>{!s.eligible && <div className="tiny" style={{ maxWidth: 200 }}>{s.eligibility_reason}</div>}</td>
                <td className="small">{fmtDate(s.last_success_at)}</td>
                <td className="small">{s.quota_used_today} / {s.quota_daily}<div className="bar-track" style={{ height: 6, marginTop: 4 }}><div className="bar-fill" style={{ height: 6, width: `${Math.min(100, (s.quota_used_today / s.quota_daily) * 100)}%` }} /></div></td>
                <td className="small">{s.retention_days} days</td>
                <td className="small">{s.error_count}{s.last_error && <div className="tiny" style={{ color: "var(--bad)", maxWidth: 220 }}>{s.last_error}</div>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {sel && (
        <div className="grid g2" style={{ marginTop: 14 }}>
          <div className="card">
            <h2>{sel.name}</h2>
            <div className="kv">
              <div>Owner</div><div>{sel.owner || "—"}</div>
              <div>Access method</div><div>{sel.access_method}</div>
              <div>Permitted fields</div><div>{sel.permitted_fields.map((f: string) => <Badge key={f}>{f}</Badge>)}</div>
              <div>Purpose restrictions</div><div>{sel.purpose_restrictions || "—"}</div>
              <div>Terms note</div><div>{sel.terms_note || "—"}</div>
              <div>Legal review ref</div><div>{sel.legal_review_ref || "—"}</div>
              <div>Rate limit</div><div>{sel.rate_limit_per_hour} / hour</div>
              <div>Cost</div><div>${sel.cost_per_1k_items} per 1,000 items</div>
              <div>Eligibility</div><div>{sel.eligible ? <Badge tone="good">Eligible for collection</Badge> : <Badge tone="bad">{sel.eligibility_reason}</Badge>}</div>
            </div>
            <SourceSetup src={sel} canManage={can("sources.manage")} canTest={govern} onSaved={load} />
            {govern && (
              <div style={{ marginTop: 14 }}>
                <h3>Operational controls</h3>
                <div className="row">
                  {sel.health_status === "paused" ? <button className="btn sm" onClick={() => run(async () => { await api(`/sources/${sel.id}/toggle`, { method: "POST", params: { action: "resume" } }); await load(); })}>Resume</button>
                    : <button className="btn sm" onClick={() => run(async () => { await api(`/sources/${sel.id}/toggle`, { method: "POST", params: { action: "pause" } }); await load(); })}>Pause</button>}
                  {sel.enabled ? <button className="btn sm danger" onClick={() => run(async () => { await api(`/sources/${sel.id}/toggle`, { method: "POST", params: { action: "disable" } }); await load(); })}>Kill switch: disable</button>
                    : <button className="btn sm" onClick={() => run(async () => { await api(`/sources/${sel.id}/toggle`, { method: "POST", params: { action: "enable" } }); await load(); })}>Re-enable</button>}
                </div>
                <h3 style={{ marginTop: 14 }}>Permission review</h3>
                <div className="grid g2" style={{ gap: 8 }}>
                  <select value={perm.permission_status} onChange={(e) => setPerm({ ...perm, permission_status: e.target.value })}>
                    <option value="approved">Approved</option><option value="pending">Pending</option><option value="expired">Expired</option><option value="revoked">Revoked</option>
                  </select>
                  <input placeholder="Legal / policy review reference" value={perm.legal_review_ref} onChange={(e) => setPerm({ ...perm, legal_review_ref: e.target.value })} />
                  <input placeholder="Note" value={perm.note} onChange={(e) => setPerm({ ...perm, note: e.target.value })} />
                  <button className="btn" onClick={() => run(async () => { await api(`/sources/${sel.id}/permission`, { body: perm }); await load(); })}>Record decision</button>
                </div>
              </div>
            )}
          </div>
          <div className="card">
            {sel.connector === "upload" && can("searches.run") && (
              <div style={{ marginBottom: 16 }}>
                <h3>Upload licensed data</h3>
                <p className="small muted">CSV or JSON with columns: ref, text, published_at, url, author_ref.</p>
                <input type="file" accept=".csv,.json" onChange={(e) => setFile(e.target.files?.[0] || null)} />
                <label className="check" style={{ marginTop: 8 }}><input type="checkbox" checked={licence} onChange={(e) => setLicence(e.target.checked)} /> I confirm we hold documented rights to supply and process this data for this purpose.</label>
                <button className="btn primary" style={{ marginTop: 8 }} disabled={!file || !licence || busy} onClick={() => run(async () => {
                  const fd = new FormData(); fd.append("file", file!); fd.append("licence_confirmed", "true");
                  setUploadRes(await api(`/sources/${sel.id}/upload`, { form: fd, method: "POST" }));
                })}>Ingest file</button>
                {uploadRes && <Notice tone="good">{uploadRes.rows} rows: {Object.entries(uploadRes.counts).map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`).join(", ")}</Notice>}
              </div>
            )}
            <h3>Ingestion errors (dead-letter)</h3>
            {errors.length === 0 ? <div className="empty small">No ingestion errors recorded.</div> : (
              <table><thead><tr><th>When</th><th>Item</th><th>Error</th><th>Attempts</th></tr></thead>
                <tbody>{errors.map((e) => <tr key={e.id}><td className="small">{fmtDate(e.created_at)}</td><td className="mono">{e.item_ref || "—"}</td><td className="small">{e.error}</td><td>{e.attempts}</td></tr>)}</tbody></table>
            )}
          </div>
        </div>
      )}
    </>
  );
}
