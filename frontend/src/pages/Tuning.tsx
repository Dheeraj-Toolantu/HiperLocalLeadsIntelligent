import { useEffect, useState } from "react";
import { api, fmtDate } from "../api";
import { useAuth } from "../auth";
import { Badge, Notice, titleCase, useAsync } from "../components/ui";

export default function TuningPage() {
  const { can } = useAuth();
  const [sugg, setSugg] = useState<any[]>([]);
  const [changes, setChanges] = useState<any[]>([]);
  const [kw, setKw] = useState<any[]>([]);
  const { err, run } = useAsync();
  const load = () => {
    api("/tuning/suggestions").then((r) => setSugg(r.suggestions));
    api("/tuning/changes").then((r) => setChanges(r.changes));
    api("/dashboard").then((r) => setKw(r.keywords));
  };
  useEffect(load, []);
  const edit = can("tuning.manage") || can("keywords.edit");
  return (
    <>
      <div className="page-head"><div><h1>Feedback &amp; tuning</h1><div className="muted">Relevance feedback from lead reviews tunes search terms and ranking. Every change is visible and reversible.</div></div></div>
      {err && <Notice tone="bad">{err}</Notice>}
      <div className="grid g2">
        <div className="card">
          <h2>Suggested changes</h2>
          {sugg.length === 0 && <div className="empty small">No suggestions yet — review more leads as qualified / not relevant.</div>}
          {sugg.map((s, i) => (
            <div key={i} className="row between" style={{ borderBottom: "1px solid #eef0f3", padding: "8px 0" }}>
              <div><Badge tone={s.type === "add_negative" ? "bad" : "warn"}>{s.type === "add_negative" ? "Add negative keyword" : "Disable keyword"}</Badge> <b>{s.keyword}</b><div className="tiny">{s.reason}</div></div>
              {edit && <button className="btn sm primary" onClick={() => run(async () => { await api("/tuning/apply", { body: s }); load(); })}>Apply</button>}
            </div>
          ))}
        </div>
        <div className="card">
          <h2>Keyword performance</h2>
          <table>
            <thead><tr><th>Phrase</th><th>Matched</th><th>Qualified</th><th>Not relevant</th></tr></thead>
            <tbody>{kw.map((k) => <tr key={k.keyword}><td>{k.keyword}</td><td>{k.matched}</td><td>{k.qualified}</td><td>{k.not_relevant}</td></tr>)}</tbody>
          </table>
        </div>
      </div>
      <div className="card" style={{ marginTop: 14 }}>
        <h2>Change history</h2>
        <table>
          <thead><tr><th>When</th><th>Change</th><th>Detail</th><th>Reason</th><th>Status</th><th></th></tr></thead>
          <tbody>{changes.map((c) => (
            <tr key={c.id}><td className="small">{fmtDate(c.created_at)}</td><td>{titleCase(c.type)}</td>
              <td className="tiny mono" style={{ maxWidth: 380 }}>{c.payload.phrase || JSON.stringify(c.payload.after || c.payload)}</td>
              <td className="small">{c.reason}</td><td><Badge tone={c.status === "applied" ? "good" : undefined}>{c.status}</Badge></td>
              <td>{edit && c.status === "applied" && <button className="btn sm" onClick={() => run(async () => { await api(`/tuning/changes/${c.id}/revert`, { method: "POST" }); load(); })}>Revert</button>}</td></tr>
          ))}</tbody>
        </table>
        {changes.length === 0 && <div className="empty small">No tuning changes yet.</div>}
      </div>
    </>
  );
}
