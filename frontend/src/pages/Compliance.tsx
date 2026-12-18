import { useEffect, useState } from "react";
import { api, fmtDate } from "../api";
import { useAuth } from "../auth";
import { Badge, Notice, titleCase, useAsync } from "../components/ui";

export default function CompliancePage() {
  const { can } = useAuth();
  const [tab, setTab] = useState("suppression");
  return (
    <>
      <div className="page-head"><div><h1>Compliance</h1><div className="muted">Suppression and opt-out lists, data-subject requests (access, correction, deletion, complaints), audit trail and retention.</div></div></div>
      <div className="tabs">
        {[["suppression", "Suppression list"], ["requests", "Data-subject requests"], ["audit", "Audit trail"]].map(([k, v]) => (
          <button key={k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{v}</button>
        ))}
      </div>
      {tab === "suppression" && <Suppression edit={can("suppression.edit")} />}
      {tab === "requests" && <Requests edit={can("compliance.manage")} />}
      {tab === "audit" && <AuditTable />}
    </>
  );
}

function Suppression({ edit }: { edit: boolean }) {
  const [rows, setRows] = useState<any[]>([]);
  const [f, setF] = useState({ kind: "email", value: "", reason: "Opt-out" });
  const [msg, setMsg] = useState<string | null>(null);
  const { err, run } = useAsync();
  const load = () => api("/compliance/suppression").then((r) => setRows(r.entries));
  useEffect(() => { load(); }, []);
  return (
    <div className="card">
      {err && <Notice tone="bad">{err}</Notice>}
      {msg && <Notice tone="good">{msg}</Notice>}
      <Notice tone="info">Identifiers are stored only as one-way hashes with a masked label. Suppressed records are excluded from outreach-ready exports and are never reintroduced.</Notice>
      {edit && (
        <div className="row" style={{ marginBottom: 14, flexWrap: "nowrap" }}>
          <select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })} style={{ width: 170 }}>
            <option value="email">Email</option><option value="phone">Phone</option><option value="author_ref">Public handle</option><option value="source_url">Source URL</option>
          </select>
          <input placeholder="Identifier" value={f.value} onChange={(e) => setF({ ...f, value: e.target.value })} />
          <input placeholder="Reason" value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} style={{ width: 200 }} />
          <button className="btn primary" disabled={f.value.length < 2} onClick={() => run(async () => { const r = await api("/compliance/suppression", { body: f }); setMsg(`Added. ${r.leads_suppressed} matching lead(s) suppressed.`); setF({ ...f, value: "" }); await load(); })}>Add to suppression list</button>
        </div>
      )}
      <table>
        <thead><tr><th>Type</th><th>Identifier (masked)</th><th>Reason</th><th>Scope</th><th>Blocks re-ingestion</th><th>Added</th><th></th></tr></thead>
        <tbody>{rows.map((r) => (
          <tr key={r.id}><td>{titleCase(r.kind)}</td><td className="mono">{r.label}</td><td>{r.reason}</td><td>{r.scope}</td><td>{r.block_ingestion ? <Badge tone="bad">yes</Badge> : "no"}</td><td className="small">{fmtDate(r.created_at)}</td>
            <td>{edit && !r.block_ingestion && r.scope === "workspace" && <button className="btn sm" onClick={() => run(async () => { await api(`/compliance/suppression/${r.id}`, { method: "DELETE" }); await load(); })}>Remove</button>}</td></tr>
        ))}</tbody>
      </table>
      {rows.length === 0 && <div className="empty small">No suppression entries.</div>}
    </div>
  );
}

function Requests({ edit }: { edit: boolean }) {
  const [rows, setRows] = useState<any[]>([]);
  const [f, setF] = useState({ request_type: "deletion", requester_name: "", identifier_kind: "author_ref", identifier: "", details: "" });
  const [result, setResult] = useState<any>(null);
  const { err, run } = useAsync();
  const load = () => api("/compliance/requests").then((r) => setRows(r.requests));
  useEffect(() => { load(); }, []);
  const process = (id: number, action: string) => run(async () => { setResult(await api(`/compliance/requests/${id}/process`, { body: { action } })); await load(); });
  return (
    <div className="card">
      {err && <Notice tone="bad">{err}</Notice>}
      {result && <Notice tone="good">Request #{result.id} {result.status}. Affected records: {result.affected_leads}.{result.records && ` ${result.records.length} record(s) returned for access request.`}</Notice>}
      {edit && (
        <div className="grid g5" style={{ gap: 8, marginBottom: 14 }}>
          <select value={f.request_type} onChange={(e) => setF({ ...f, request_type: e.target.value })}>
            <option value="access">Access</option><option value="correction">Correction</option><option value="deletion">Deletion</option><option value="opt_out">Opt-out</option><option value="complaint">Complaint</option>
          </select>
          <select value={f.identifier_kind} onChange={(e) => setF({ ...f, identifier_kind: e.target.value })}>
            <option value="author_ref">Public handle</option><option value="email">Email</option><option value="phone">Phone</option><option value="source_url">Source URL</option>
          </select>
          <input placeholder="Identifier" value={f.identifier} onChange={(e) => setF({ ...f, identifier: e.target.value })} />
          <input placeholder="Requester name" value={f.requester_name} onChange={(e) => setF({ ...f, requester_name: e.target.value })} />
          <button className="btn primary" disabled={f.identifier.length < 2} onClick={() => run(async () => { await api("/compliance/requests", { body: f }); setF({ ...f, identifier: "" }); await load(); })}>Log request</button>
        </div>
      )}
      <table>
        <thead><tr><th>#</th><th>Type</th><th>Identifier</th><th>Status</th><th>Received</th><th>Affected</th><th></th></tr></thead>
        <tbody>{rows.map((r) => (
          <tr key={r.id}><td>DSR-{r.id}</td><td>{titleCase(r.request_type)}</td><td className="mono">{titleCase(r.identifier_kind)}: {r.identifier_label}</td>
            <td><Badge tone={r.status === "completed" ? "good" : r.status === "rejected" ? "bad" : "warn"}>{r.status}</Badge></td>
            <td className="small">{fmtDate(r.created_at)}</td><td>{r.affected_leads}</td>
            <td>{edit && !["completed", "rejected"].includes(r.status) && <div className="row"><button className="btn sm good" onClick={() => process(r.id, "complete")}>Complete</button><button className="btn sm danger" onClick={() => process(r.id, "reject")}>Reject</button></div>}</td></tr>
        ))}</tbody>
      </table>
      {rows.length === 0 && <div className="empty small">No requests. Public requests arrive through the <a href="/opt-out" target="_blank">opt-out page</a>.</div>}
      <div className="tiny" style={{ marginTop: 8 }}>Completing a deletion request de-identifies matching records and blocks the same content from being re-ingested. Opt-outs suppress matching records from outreach.</div>
    </div>
  );
}

function AuditTable() {
  const [rows, setRows] = useState<any[]>([]);
  const [cat, setCat] = useState("");
  useEffect(() => { api("/compliance/audit", { params: { category: cat || undefined } }).then((r) => setRows(r.events)); }, [cat]);
  return (
    <div className="card">
      <div className="row" style={{ marginBottom: 10 }}>
        <select value={cat} onChange={(e) => setCat(e.target.value)} style={{ width: 220 }}>
          <option value="">All categories</option><option value="user_action">User actions</option><option value="export">Data exports</option><option value="config">Configuration changes</option><option value="compliance">Compliance actions</option><option value="auth">Authentication</option>
        </select>
      </div>
      <table>
        <thead><tr><th>When</th><th>User</th><th>Category</th><th>Action</th><th>Entity</th><th>Details</th></tr></thead>
        <tbody>{rows.map((e) => (
          <tr key={e.id}><td className="small">{fmtDate(e.created_at)}</td><td className="small">{e.user || "system / public"}</td><td><Badge>{e.category}</Badge></td><td className="small">{e.action}</td><td className="small">{e.entity ? `${e.entity} ${e.entity_id || ""}` : "—"}</td><td className="tiny mono" style={{ maxWidth: 360, wordBreak: "break-all" }}>{JSON.stringify(e.details)}</td></tr>
        ))}</tbody>
      </table>
    </div>
  );
}

export function AuditPage() {
  return (
    <>
      <div className="page-head"><div><h1>Platform audit log</h1></div></div>
      <AuditTable />
    </>
  );
}
