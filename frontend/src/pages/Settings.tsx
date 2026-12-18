import { useEffect, useState } from "react";
import { api, fmtDate } from "../api";
import { ROLE_LABELS, useAuth } from "../auth";
import { Badge, Notice, useAsync } from "../components/ui";

const FACTOR_LABELS: Record<string, string> = {
  explicit_need: "Explicit stated need", timeline: "Buying / service timeline", budget: "Budget / quotation signal",
  specificity: "Specificity of requirement", recency: "Recency", repeated_signals: "Relevant repeated public signals",
};

export default function SettingsPage() {
  const { can, me } = useAuth();
  const [users, setUsers] = useState<any[]>([]);
  const [usage, setUsage] = useState<any>(null);
  const [scoring, setScoring] = useState<any>(null);
  const [w, setW] = useState<Record<string, number>>({});
  const [inv, setInv] = useState({ email: "", name: "", role: "researcher" });
  const [msg, setMsg] = useState<any>(null);
  const { err, run } = useAsync();
  const load = () => {
    api("/workspace/users").then((r) => setUsers(r.users));
    api("/workspace/usage").then(setUsage);
    api("/workspace/scoring").then((r) => { setScoring(r); setW(r.weights); });
  };
  useEffect(load, []);
  const total = Object.values(w).reduce((a, b) => a + b, 0);
  return (
    <>
      <div className="page-head"><div><h1>Team, plan &amp; scoring</h1><div className="muted">{me?.tenant?.name}</div></div></div>
      {err && <Notice tone="bad">{err}</Notice>}
      {msg && <Notice tone="good">{msg}</Notice>}
      {usage && (
        <div className="grid g4" style={{ marginBottom: 14 }}>
          {[["Users", "users", "max_users"], ["Saved searches", "searches", "max_searches"], ["Runs today", "runs_today", "runs_per_day"], ["Exports this month", "exports_this_month", "exports_per_month"]].map(([l, u, lim]) => (
            <div className="card stat" key={u}><div className="label">{l}</div><div className="value">{usage.used[u]} <span className="muted" style={{ fontSize: 14 }}>/ {usage.limits[lim]}</span></div>
              <div className="bar-track" style={{ marginTop: 6 }}><div className="bar-fill" style={{ width: `${Math.min(100, (usage.used[u] / usage.limits[lim]) * 100)}%` }} /></div>
              <div className="hint">{usage.limits.label} plan</div></div>
          ))}
        </div>
      )}
      <div className="grid g2">
        <div className="card">
          <h2>Team members &amp; roles</h2>
          {can("users.manage") && (
            <div className="row" style={{ marginBottom: 12, flexWrap: "nowrap" }}>
              <input placeholder="Name" value={inv.name} onChange={(e) => setInv({ ...inv, name: e.target.value })} />
              <input placeholder="Email" value={inv.email} onChange={(e) => setInv({ ...inv, email: e.target.value })} />
              <select value={inv.role} onChange={(e) => setInv({ ...inv, role: e.target.value })} style={{ width: 200 }}>
                {["account_admin", "researcher", "marketing", "compliance"].map((r) => <option key={r} value={r}>{ROLE_LABELS[r]}</option>)}
              </select>
              <button className="btn primary" onClick={() => run(async () => {
                const r = await api("/workspace/users", { body: inv });
                setMsg(<>Invitation created for {inv.email}.{r.dev_invite_token && <> Dev mode invite link: <a href={`/reset/${r.dev_invite_token}`}>set password</a></>}</>);
                setInv({ email: "", name: "", role: "researcher" }); load();
              })}>Invite</button>
            </div>
          )}
          <table>
            <thead><tr><th>Name</th><th>Role</th><th>Status</th><th>Last login</th></tr></thead>
            <tbody>{users.map((u) => (
              <tr key={u.id}><td>{u.name}<div className="tiny">{u.email}</div></td>
                <td>{can("users.manage") && u.id !== me?.user.id ? (
                  <select value={u.role} onChange={(e) => run(async () => { await api(`/workspace/users/${u.id}`, { method: "PATCH", body: { role: e.target.value } }); load(); })}>
                    {["account_admin", "researcher", "marketing", "compliance"].map((r) => <option key={r} value={r}>{ROLE_LABELS[r]}</option>)}
                  </select>) : ROLE_LABELS[u.role]}</td>
                <td>{u.active ? <Badge tone="good">active</Badge> : <Badge tone="bad">inactive</Badge>}{!u.email_verified && <Badge tone="warn">invited</Badge>}
                  {can("users.manage") && u.id !== me?.user.id && <button className="btn sm" style={{ marginLeft: 6 }} onClick={() => run(async () => { await api(`/workspace/users/${u.id}`, { method: "PATCH", body: { active: !u.active } }); load(); })}>{u.active ? "Deactivate" : "Activate"}</button>}</td>
                <td className="small">{fmtDate(u.last_login_at)}</td></tr>
            ))}</tbody>
          </table>
        </div>
        {scoring && (
          <div className="card">
            <h2>Scoring weights <span className="tiny">{scoring.scoring_version}</span></h2>
            <Notice tone="info">{scoring.note}</Notice>
            {Object.keys(FACTOR_LABELS).map((k) => (
              <div key={k} className="factor" style={{ gridTemplateColumns: "220px 1fr 70px" }}>
                <div>{FACTOR_LABELS[k]}<div className="tiny">default {scoring.defaults[k]}%</div></div>
                <input type="range" min={0} max={50} value={w[k] ?? 0} disabled={!can("tuning.manage")} onChange={(e) => setW({ ...w, [k]: +e.target.value })} />
                <div className="small" style={{ textAlign: "right" }}><b>{w[k]}</b> ({total ? Math.round((w[k] / total) * 100) : 0}%)</div>
              </div>
            ))}
            {can("tuning.manage") && (
              <div className="row">
                <button className="btn primary" onClick={() => run(async () => { await api("/workspace/scoring", { method: "PUT", body: { weights: w, reason: "Calibration from settings" } }); setMsg("Weights saved — change is logged and reversible under Feedback & tuning."); load(); })}>Save weights</button>
                <button className="btn" onClick={() => setW(scoring.defaults)}>Reset to BRD defaults</button>
              </div>
            )}
          </div>
        )}
      </div>
    </>
  );
}
