import { useEffect, useState } from "react";
import { api } from "../api";
import { useAuth } from "../auth";
import { Badge, Notice, useAsync } from "../components/ui";

const KIND_LABEL: Record<string, string> = { intent: "Intent phrase", question: "Question pattern", synonym: "Synonym", negative: "Negative keyword" };

export default function KeywordsPage() {
  const { can } = useAuth();
  const [kws, setKws] = useState<any[]>([]);
  const [profile, setProfile] = useState<any>(null);
  const [desc, setDesc] = useState("");
  const [offerings, setOfferings] = useState("");
  const [provider, setProvider] = useState<string | null>(null);
  const [filter, setFilter] = useState("all");
  const [nw, setNw] = useState({ phrase: "", kind: "intent", group: "General" });
  const [editing, setEditing] = useState<number | null>(null);
  const [editVal, setEditVal] = useState("");
  const { err, busy, run } = useAsync();
  const edit = can("keywords.edit");
  const load = () => api("/keywords").then((r) => setKws(r.keywords));
  useEffect(() => {
    load();
    api("/workspace/profile").then((r) => { setProfile(r.profile); setDesc(r.profile.description); setOfferings(r.profile.offerings.join(", ")); });
  }, []);
  const generate = () => run(async () => {
    const r = await api("/keywords/generate", { body: { description: desc, offerings: offerings.split(",").map((s) => s.trim()).filter(Boolean) } });
    setProvider(`${r.created.length} new suggestions from ${r.provider}`);
    await load();
  });
  const patch = (id: number, body: any) => run(async () => { await api(`/keywords/${id}`, { method: "PATCH", body }); await load(); });
  const shown = kws.filter((k) => filter === "all" || k.status === filter);
  const groups = Array.from(new Set(shown.map((k) => k.group)));
  const suggested = kws.filter((k) => k.status === "suggested");

  return (
    <>
      <div className="page-head">
        <div><h1>Keyword assistant</h1><div className="muted">Describe what you sell; AI proposes intent phrases, question patterns, synonyms and negative keywords. Review each suggestion.</div></div>
      </div>
      {err && <Notice tone="bad">{err}</Notice>}
      {edit && (
        <div className="card" style={{ marginBottom: 14 }}>
          <div className="grid g2">
            <div><label>Describe your product or service in plain language</label><textarea value={desc} onChange={(e) => setDesc(e.target.value)} /></div>
            <div>
              <label>Offerings (comma separated)</label><input value={offerings} onChange={(e) => setOfferings(e.target.value)} />
              <div className="tiny" style={{ marginTop: 6 }}>Industry: {profile?.industry} · Service city: {profile?.service_areas?.[0]?.city || "not set"}</div>
              <button className="btn primary" style={{ marginTop: 12 }} disabled={busy} onClick={generate}>✨ Generate suggestions</button>
              {provider && <div className="small" style={{ marginTop: 8 }}>{provider}</div>}
            </div>
          </div>
        </div>
      )}
      <div className="card">
        <div className="row between" style={{ marginBottom: 12 }}>
          <div className="tabs" style={{ marginBottom: 0, border: "none" }}>
            {[["all", `All (${kws.length})`], ["suggested", `Suggested (${suggested.length})`], ["accepted", "Accepted"], ["rejected", "Rejected"]].map(([k, v]) => (
              <button key={k} className={filter === k ? "on" : ""} onClick={() => setFilter(k)}>{v}</button>
            ))}
          </div>
          {edit && suggested.length > 0 && (
            <div className="row">
              <button className="btn sm good" onClick={() => run(async () => { await api("/keywords/bulk", { body: { ids: suggested.map((k) => k.id), status: "accepted" } }); await load(); })}>Accept all suggested</button>
              <button className="btn sm danger" onClick={() => run(async () => { await api("/keywords/bulk", { body: { ids: suggested.map((k) => k.id), status: "rejected" } }); await load(); })}>Reject all suggested</button>
            </div>
          )}
        </div>
        {edit && (
          <div className="row" style={{ marginBottom: 14, flexWrap: "nowrap" }}>
            <input placeholder="Add your own phrase…" value={nw.phrase} onChange={(e) => setNw({ ...nw, phrase: e.target.value })} />
            <select value={nw.kind} onChange={(e) => setNw({ ...nw, kind: e.target.value })} style={{ width: 180 }}>
              {Object.entries(KIND_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
            <input placeholder="Group" value={nw.group} onChange={(e) => setNw({ ...nw, group: e.target.value })} style={{ width: 160 }} />
            <button className="btn primary" disabled={nw.phrase.length < 2} onClick={() => run(async () => { await api("/keywords", { body: nw }); setNw({ ...nw, phrase: "" }); await load(); })}>Add</button>
          </div>
        )}
        {groups.map((g) => (
          <div key={g} style={{ marginBottom: 16 }}>
            <h3>{g}</h3>
            <table>
              <tbody>
                {shown.filter((k) => k.group === g).map((k) => (
                  <tr key={k.id}>
                    <td style={{ width: "40%" }}>
                      {editing === k.id ? (
                        <div className="row" style={{ flexWrap: "nowrap" }}>
                          <input value={editVal} onChange={(e) => setEditVal(e.target.value)} />
                          <button className="btn sm" onClick={() => { patch(k.id, { phrase: editVal }); setEditing(null); }}>Save</button>
                        </div>
                      ) : <span style={{ textDecoration: k.status === "rejected" ? "line-through" : undefined }}>{k.phrase}</span>}
                    </td>
                    <td><Badge tone={k.kind === "negative" ? "bad" : "info"}>{KIND_LABEL[k.kind]}</Badge></td>
                    <td><Badge tone={k.status === "accepted" ? "good" : k.status === "rejected" ? "bad" : "warn"}>{k.status}</Badge> <span className="tiny">{k.origin === "ai" ? "AI" : k.origin}</span></td>
                    <td style={{ textAlign: "right" }}>
                      {edit && (
                        <div className="row" style={{ justifyContent: "flex-end" }}>
                          {k.status !== "accepted" && <button className="btn sm good" onClick={() => patch(k.id, { status: "accepted" })}>Accept</button>}
                          {k.status !== "rejected" && <button className="btn sm danger" onClick={() => patch(k.id, { status: "rejected" })}>Reject</button>}
                          <button className="btn sm" onClick={() => { setEditing(k.id); setEditVal(k.phrase); }}>Edit</button>
                          <select className="btn sm" value={k.kind} onChange={(e) => patch(k.id, { kind: e.target.value })} style={{ width: 120 }} aria-label="Type">
                            {Object.entries(KIND_LABEL).map(([kk, v]) => <option key={kk} value={kk}>{v}</option>)}
                          </select>
                          <button className="btn sm" title="Remove" onClick={() => run(async () => { await api(`/keywords/${k.id}`, { method: "DELETE" }); await load(); })}>🗑</button>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
      </div>
    </>
  );
}
