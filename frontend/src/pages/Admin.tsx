import { useEffect, useState } from "react";
import { api, fmtDate } from "../api";
import { ROLE_LABELS } from "../auth";
import { Badge, Notice, Stat, useAsync } from "../components/ui";

export default function AdminPage() {
  const [o, setO] = useState<any>(null);
  const [users, setUsers] = useState<any[]>([]);
  const { err, run } = useAsync();
  const load = () => { api("/admin/overview").then(setO); api("/admin/users").then((r) => setUsers(r.users)); };
  useEffect(load, []);
  if (!o) return <div className="empty">Loading…</div>;
  return (
    <>
      <div className="page-head"><div><h1>Platform admin console</h1><div className="muted">Tenants, plans, users, source configuration and abuse response.</div></div>
        <button className="btn" onClick={() => run(async () => { const r = await api("/compliance/retention/run", { method: "POST" }); alert(`Retention run: ${r.deidentified} record(s) de-identified`); })}>Run retention purge</button></div>
      {err && <Notice tone="bad">{err}</Notice>}
      <div className="grid g5">
        <Stat label="Tenants" value={o.totals.tenants} /><Stat label="Users" value={o.totals.users} /><Stat label="Leads stored" value={o.totals.leads} />
        <Stat label="Registered sources" value={o.totals.sources} /><Stat label="Ingestion errors" value={o.totals.ingestion_errors} />
      </div>
      <div className="card" style={{ marginTop: 14 }}>
        <h2>Tenants</h2>
        <table>
          <thead><tr><th>Workspace</th><th>Plan</th><th>Status</th><th>Users</th><th>Searches</th><th>Leads</th><th>Created</th><th></th></tr></thead>
          <tbody>{o.tenants.map((t: any) => (
            <tr key={t.id}><td><b>{t.name}</b><div className="tiny mono">{t.slug}</div></td>
              <td><select value={t.plan} onChange={(e) => run(async () => { await api(`/admin/tenants/${t.id}`, { method: "PATCH", body: { plan: e.target.value } }); load(); })}>
                {Object.entries(o.plans).map(([k, v]: any) => <option key={k} value={k}>{v.label}</option>)}</select></td>
              <td><Badge tone={t.status === "active" ? "good" : "bad"}>{t.status}</Badge></td><td>{t.users}</td><td>{t.searches}</td><td>{t.leads}</td><td className="small">{fmtDate(t.created_at)}</td>
              <td><button className={`btn sm ${t.status === "active" ? "danger" : ""}`} onClick={() => run(async () => { await api(`/admin/tenants/${t.id}`, { method: "PATCH", body: { status: t.status === "active" ? "suspended" : "active" } }); load(); })}>{t.status === "active" ? "Suspend" : "Reactivate"}</button></td></tr>
          ))}</tbody>
        </table>
      </div>
      <div className="grid g2" style={{ marginTop: 14 }}>
        <div className="card">
          <h2>Plans &amp; usage limits</h2>
          <table><thead><tr><th>Plan</th><th>Users</th><th>Searches</th><th>Runs/day</th><th>Exports/month</th></tr></thead>
            <tbody>{Object.entries(o.plans).map(([k, p]: any) => <tr key={k}><td>{p.label}</td><td>{p.max_users}</td><td>{p.max_searches}</td><td>{p.runs_per_day}</td><td>{p.exports_per_month}</td></tr>)}</tbody></table>
        </div>
        <div className="card">
          <h2>All users</h2>
          <table><thead><tr><th>User</th><th>Workspace</th><th>Role</th><th></th></tr></thead>
            <tbody>{users.map((u) => <tr key={u.id}><td>{u.name}<div className="tiny">{u.email}</div></td><td className="small">{u.tenant}</td><td className="small">{ROLE_LABELS[u.role]}</td>
              <td>{u.role !== "platform_admin" && <button className="btn sm" onClick={() => run(async () => { await api(`/admin/users/${u.id}`, { method: "PATCH", params: { active: !u.active } }); load(); })}>{u.active ? "Disable" : "Enable"}</button>}</td></tr>)}</tbody></table>
        </div>
      </div>
    </>
  );
}
