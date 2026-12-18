import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { ago, api, download, fmtDate } from "../api";
import { useAuth } from "../auth";
import { Badge, Notice, Stat, titleCase, useAsync } from "../components/ui";

const DECISION_LABEL: Record<string, string> = {
  new: "New", shortlisted: "Shortlisted", preparing_bid: "Preparing bid", submitted: "Bid submitted", won: "Won", lost: "Lost", no_bid: "No bid",
};
const STATUS_LABEL: Record<string, string> = { open: "Open", closing_soon: "Closing soon", deadline_unknown: "Deadline unknown", closed: "Closed" };
const statusTone = (s: string) => (s === "open" ? "good" : s === "closing_soon" ? "warn" : s === "closed" ? "bad" : undefined) as any;
const fitCls = (l: string) => (l === "Strong fit" ? "vh" : l === "Good fit" ? "h" : l === "Possible fit" ? "r" : "l");

export function FitBadge({ score, label }: { score: number; label: string }) {
  return <span className={`score ${fitCls(label)}`} title={`${score}/100 fit - a ranking aid, not a bid recommendation`}>{score}<small>{label.replace(" fit", "")}</small></span>;
}

function DaysLeft({ t }: { t: any }) {
  if (t.days_left === null || t.days_left === undefined) return <Badge>Not stated</Badge>;
  if (t.days_left < 0) return <Badge tone="bad">Closed</Badge>;
  if (t.days_left < 1) return <Badge tone="bad">Closes today</Badge>;
  return <Badge tone={t.days_left <= 7 ? "warn" : "good"}>{Math.floor(t.days_left)} days left</Badge>;
}

const DEFAULT_FILTERS = { status: ["open", "closing_soon", "deadline_unknown"], min_fit: "", q: "", city: "", decision: "", sort: "fit" };

export default function TendersPage() {
  const { can } = useAuth();
  const { id } = useParams();
  const nav = useNavigate();
  const [f, setF] = useState<any>(DEFAULT_FILTERS);
  const [data, setData] = useState<any>(null);
  const [users, setUsers] = useState<any[]>([]);
  const [refresh, setRefresh] = useState<any>(null);
  const [panel, setPanel] = useState<"" | "add" | "upload" | "prefs">("");
  const { err, busy, run } = useAsync();
  const params = () => ({ status: f.status, min_fit: f.min_fit, q: f.q, city: f.city, decision: f.decision ? [f.decision] : [], sort: f.sort });
  const load = () => api("/tenders", { params: params() }).then(setData);
  useEffect(() => { load(); }, [JSON.stringify(f)]);
  useEffect(() => { api("/workspace/users").then((r) => setUsers(r.users)).catch(() => setUsers([])); }, []);
  const set = (k: string, v: any) => setF({ ...f, [k]: v });
  const s = data?.summary;
  const blockedSources = (data?.sources || []).filter((x: any) => x.permission_status !== "approved");

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Open tenders</h1>
          <div className="muted">Public tenders for interior work, ranked by how well they fit your services, service area, value range and the time left to bid.</div>
        </div>
        <div className="row">
          {can("searches.run") && <button className="btn primary" disabled={busy} onClick={() => run(async () => { setRefresh(await api("/tenders/refresh", { method: "POST" })); await load(); })}>{busy ? "Checking sources…" : "↻ Check for new tenders"}</button>}
          {can("searches.run") && <button className="btn" onClick={() => setPanel(panel === "add" ? "" : "add")}>+ Add tender</button>}
          {can("searches.run") && <button className="btn" onClick={() => setPanel(panel === "upload" ? "" : "upload")}>Import CSV</button>}
          {can("leads.export") && <button className="btn" onClick={() => run(() => download("/tenders/export", params()))}>⤓ Export CSV</button>}
          {can("searches.edit") && <button className="btn" onClick={() => setPanel(panel === "prefs" ? "" : "prefs")}>Preferences</button>}
        </div>
      </div>
      {err && <Notice tone="bad">{err}</Notice>}

      {s && (
        <div className="grid g4" style={{ marginBottom: 14 }}>
          <Stat label="Open tenders" value={s.open + s.closing_soon} hint={`${s.closing_soon} closing within 7 days`} />
          <Stat label="Strong or good fit" value={s.good_fit} hint="Fit score 55 or more, still open" />
          <Stat label="Value of good-fit tenders" value={s.open_value || "—"} hint="Where the notice states a value" />
          <Stat label="In progress" value={s.in_progress} hint="Shortlisted, preparing or submitted" />
        </div>
      )}

      {refresh && (
        <Notice tone="info">
          Checked {refresh.sources.length} tender source(s) {ago(refresh.refreshed_at)}:{" "}
          {refresh.sources.map((x: any) => `${x.source} — ${x.status === "ok" ? `${x.fetched} notices (${Object.entries(x.outcomes).map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`).join(", ")})` : `${x.status}: ${x.reason}`}`).join(" · ")}
        </Notice>
      )}
      {!refresh && data?.refreshed_at && <div className="tiny" style={{ marginBottom: 8 }}>Last checked {ago(data.refreshed_at)} · sources are checked automatically every 12 hours.</div>}
      {blockedSources.length > 0 && (
        <div className="tiny" style={{ marginBottom: 10 }}>
          Not yet collecting: {blockedSources.map((x: any) => `${x.name} (${x.permission_status})`).join(", ")}. A platform admin connects and approves tender sources in the source registry.
        </div>
      )}

      {panel === "prefs" && data && <PrefsPanel prefs={data.prefs} onDone={() => { setPanel(""); load(); }} />}
      {panel === "add" && <AddTender onDone={(t) => { setPanel(""); load().then(() => nav(`/tenders/${t.id}`)); }} />}
      {panel === "upload" && <UploadTenders onDone={() => load()} />}

      <div className="card" style={{ marginBottom: 14 }}>
        <div className="grid g4" style={{ gap: 10 }}>
          <div>
            <label>Status</label>
            <div className="row" style={{ gap: 6, marginTop: 4 }}>
              {Object.entries(STATUS_LABEL).map(([k, v]) => (
                <button key={k} className={`chip ${f.status.includes(k) ? "on" : ""}`} onClick={() => set("status", f.status.includes(k) ? f.status.filter((x: string) => x !== k) : [...f.status, k])}>{v}</button>
              ))}
            </div>
          </div>
          <div><label>Search</label><input value={f.q} placeholder="Title, authority, reference no." onChange={(e) => set("q", e.target.value)} /></div>
          <div className="grid g2" style={{ gap: 10 }}>
            <div><label>Minimum fit</label><select value={f.min_fit} onChange={(e) => set("min_fit", e.target.value)}><option value="">Any</option><option value="75">Strong (75+)</option><option value="55">Good (55+)</option><option value="35">Possible (35+)</option></select></div>
            <div><label>City</label><select value={f.city} onChange={(e) => set("city", e.target.value)}><option value="">Any</option>{s?.cities.map((c: string) => <option key={c}>{c}</option>)}</select></div>
          </div>
          <div className="grid g2" style={{ gap: 10 }}>
            <div><label>Decision</label><select value={f.decision} onChange={(e) => set("decision", e.target.value)}><option value="">Any</option>{Object.entries(DECISION_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></div>
            <div><label>Sort</label><select value={f.sort} onChange={(e) => set("sort", e.target.value)}><option value="fit">Best fit</option><option value="deadline">Deadline soonest</option><option value="value">Highest value</option><option value="newest">Newest</option></select></div>
          </div>
        </div>
      </div>

      <div className={id ? "drawer-wrap" : ""}>
        <div className="card" style={{ padding: 0 }}>
          <table>
            <thead><tr><th style={{ width: 70 }}>Fit</th><th>Tender</th><th style={{ width: 170 }}>Location</th><th style={{ width: 130 }}>Value</th><th style={{ width: 150 }}>Deadline</th><th style={{ width: 120 }}>Decision</th></tr></thead>
            <tbody>
              {data?.items.map((t: any) => (
                <tr key={t.id} className={`click ${String(t.id) === id ? "sel" : ""}`} onClick={() => nav(`/tenders/${t.id}`)}>
                  <td><FitBadge score={t.fit_score} label={t.fit_label} /></td>
                  <td>
                    <div style={{ fontWeight: 600, marginBottom: 2 }}>{t.title}</div>
                    <div className="tiny">{t.authority || "Authority not stated"}{t.reference_no && <> · <span className="mono">{t.reference_no}</span></>}</div>
                    <div className="row" style={{ gap: 6, marginTop: 4 }}>
                      {t.work_type && <Badge tone="info">{t.work_type}</Badge>}
                      {t.review_reasons.map((r: string) => <Badge key={r} tone="warn">{r.split(" - ")[0]}</Badge>)}
                    </div>
                  </td>
                  <td>
                    <div>{t.locality || t.city || <span className="muted">Not stated</span>}{t.locality && t.city ? `, ${t.city}` : ""}</div>
                    <div className="tiny">{t.within_service_area ? `In your service area · ${t.distance_km} km` : t.distance_km != null ? `${t.distance_km} km from your area` : ""}</div>
                  </td>
                  <td><div>{t.value_display || <span className="muted">Not stated</span>}</div>{t.emd_display && <div className="tiny">EMD {t.emd_display}</div>}</td>
                  <td><DaysLeft t={t} />{t.deadline && <div className="tiny" style={{ marginTop: 3 }}>{fmtDate(t.deadline)}</div>}</td>
                  <td className="small">{DECISION_LABEL[t.decision]}{t.owner && <div className="tiny">{t.owner}</div>}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {data && data.items.length === 0 && <div className="empty">No tenders match these filters. Try including closed tenders or lowering the minimum fit.</div>}
        </div>
        {id && <TenderDetail id={id} users={users} onChange={load} onClose={() => nav("/tenders")} />}
      </div>
    </>
  );
}

function TenderDetail({ id, users, onChange, onClose }: { id: string; users: any[]; onChange: () => void; onClose: () => void }) {
  const { can } = useAuth();
  const [t, setT] = useState<any>(null);
  const [note, setNote] = useState("");
  const { err, busy, run } = useAsync();
  const load = () => api(`/tenders/${id}`).then(setT);
  useEffect(() => { setT(null); load(); }, [id]);
  if (!t) return <div className="card">Loading…</div>;
  const patch = (body: any) => run(async () => { setT(await api(`/tenders/${id}`, { method: "PATCH", body })); onChange(); });
  return (
    <div className="card sticky">
      <div className="row between" style={{ alignItems: "flex-start" }}>
        <div className="row" style={{ alignItems: "flex-start", flex: 1 }}>
          <FitBadge score={t.fit_score} label={t.fit_label} />
          <div style={{ flex: 1 }}><div style={{ fontWeight: 700 }}>{t.title}</div><div className="tiny">{t.authority || "Authority not stated"} · {t.source}</div></div>
        </div>
        <button className="btn sm" onClick={onClose} aria-label="Close">✕</button>
      </div>
      {err && <Notice tone="bad">{err}</Notice>}
      <div className="row" style={{ gap: 6, margin: "10px 0" }}>
        <Badge tone={statusTone(t.status)}>{STATUS_LABEL[t.status]}</Badge><DaysLeft t={t} />
        {t.document_url && <a className="btn sm" href={t.document_url} target="_blank" rel="noreferrer">Open notice on source ↗</a>}
      </div>
      <div className="kv">
        <div>Reference no.</div><div className="mono">{t.reference_no || "—"}</div>
        <div>Submission deadline</div><div>{t.deadline ? fmtDate(t.deadline) : "Not stated"}{t.deadline_text && <div className="tiny">From: “{t.deadline_text}”</div>}</div>
        <div>Estimated value</div><div>{t.value_display || "Not stated"}{t.value_text && <div className="tiny">From: “{t.value_text}”</div>}</div>
        <div>EMD</div><div>{t.emd_display || "Not stated"}{t.emd_text && <div className="tiny">From: “{t.emd_text}”</div>}</div>
        <div>Location</div><div>{[t.locality, t.city].filter(Boolean).join(", ") || "Not stated"}{t.pin && <> · PIN {t.pin} ({t.pin_status})</>}{t.distance_km != null && <div className="tiny">{t.within_service_area ? "Inside" : "Outside"} your service area · {t.distance_km} km from the nearest one</div>}</div>
        <div>Scope terms found</div><div>{t.matched_terms.map((m: string) => <Badge key={m}>{m}</Badge>)}</div>
        <div>Published</div><div>{fmtDate(t.published_at)}</div>
      </div>

      <h3 style={{ marginTop: 14 }}>Why this fit score</h3>
      <Notice tone="info">{t.fit_explanation}</Notice>
      {t.fit_factors.map((x: any) => (
        <div className="factor" key={x.key}>
          <div><div>{x.label}</div><div className="tiny">{x.detail}</div></div>
          <div className="track"><div className="cap" style={{ width: `${(x.max / 35) * 100}%` }} /><div className="fill" style={{ width: `${(x.points / 35) * 100}%` }} /></div>
          <div className="small" style={{ textAlign: "right" }}><b>{x.points}</b> / {x.max}</div>
        </div>
      ))}
      {t.review_reasons.length > 0 && <Notice tone="warn">Check before deciding: {t.review_reasons.join("; ")}.</Notice>}

      <h3 style={{ marginTop: 14 }}>Notice text</h3>
      <div className="small" style={{ whiteSpace: "pre-wrap", background: "#f7f8fa", padding: 10, borderRadius: 7 }}>{t.description}</div>

      {can("leads.review") && (
        <>
          <h3 style={{ marginTop: 14 }}>Bid decision</h3>
          <div className="row" style={{ gap: 6 }}>
            {Object.entries(DECISION_LABEL).map(([k, v]) => (
              <button key={k} disabled={busy} className={`btn sm ${t.decision === k ? "primary" : ""}`} onClick={() => patch({ decision: k })}>{v}</button>
            ))}
          </div>
          <div className="grid g2" style={{ gap: 8, marginTop: 10 }}>
            <div><label>Owner</label>
              <select value={t.owner_id || ""} onChange={(e) => patch(e.target.value ? { owner_id: +e.target.value } : { clear_owner: true })}>
                <option value="">Unassigned</option>{users.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
              </select>
            </div>
          </div>
          <h3 style={{ marginTop: 14 }}>Notes</h3>
          {t.notes.length === 0 && <div className="tiny">No notes yet.</div>}
          {t.notes.map((n: any, i: number) => <div key={i} className="small" style={{ marginBottom: 6 }}><b>{n.by}</b> <span className="tiny">{fmtDate(n.at)}</span><div>{n.text}</div></div>)}
          <div className="row" style={{ marginTop: 6 }}>
            <input style={{ flex: 1 }} value={note} placeholder="Add a note (eligibility, site visit, pre-bid query…)" onChange={(e) => setNote(e.target.value)} />
            <button className="btn sm" disabled={!note.trim() || busy} onClick={() => { patch({ note }); setNote(""); }}>Add</button>
          </div>
        </>
      )}
    </div>
  );
}

function PrefsPanel({ prefs, onDone }: { prefs: any; onDone: () => void }) {
  const [p, setP] = useState({ min_value: prefs.min_value ?? "", max_value: prefs.max_value ?? "", include_terms: (prefs.include_terms || []).join(", "), exclude_terms: (prefs.exclude_terms || []).join(", ") });
  const { err, busy, run } = useAsync();
  const list = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);
  return (
    <div className="card" style={{ marginBottom: 14 }}>
      <h2>Tender preferences</h2>
      <p className="small muted">Used for the contract-value part of the fit score and to widen or narrow which notices count as interior work. Service areas come from the business profile. Saving re-scores every tender.</p>
      {err && <Notice tone="bad">{err}</Notice>}
      <div className="grid g4" style={{ gap: 10 }}>
        <div><label>Minimum value (₹)</label><input type="number" value={p.min_value} onChange={(e) => setP({ ...p, min_value: e.target.value })} /></div>
        <div><label>Maximum value (₹)</label><input type="number" value={p.max_value} onChange={(e) => setP({ ...p, max_value: e.target.value })} /></div>
        <div><label>Extra scope terms</label><input value={p.include_terms} placeholder="e.g. acoustic, auditorium seating" onChange={(e) => setP({ ...p, include_terms: e.target.value })} /></div>
        <div><label>Exclude terms</label><input value={p.exclude_terms} placeholder="e.g. hospital equipment" onChange={(e) => setP({ ...p, exclude_terms: e.target.value })} /></div>
      </div>
      <div className="row" style={{ marginTop: 10 }}>
        <button className="btn primary" disabled={busy} onClick={() => run(async () => {
          await api("/tenders/preferences", { method: "PUT", body: { min_value: p.min_value === "" ? null : +p.min_value, max_value: p.max_value === "" ? null : +p.max_value, include_terms: list(p.include_terms), exclude_terms: list(p.exclude_terms) } });
          onDone();
        })}>Save and re-score</button>
        <button className="btn" onClick={onDone}>Cancel</button>
      </div>
    </div>
  );
}

function AddTender({ onDone }: { onDone: (t: any) => void }) {
  const [b, setB] = useState<any>({ title: "", authority: "", reference_no: "", location: "", deadline: "", estimated_value: "", emd: "", document_url: "", description: "" });
  const { err, busy, run } = useAsync();
  const fld = (k: string, label: string, type = "text", ph = "") => (
    <div><label>{label}</label><input type={type} value={b[k]} placeholder={ph} onChange={(e) => setB({ ...b, [k]: e.target.value })} /></div>
  );
  return (
    <div className="card" style={{ marginBottom: 14 }}>
      <h2>Add a tender</h2>
      <p className="small muted">For a notice you found yourself, e.g. on a portal or in a newspaper. It is scored like any other tender.</p>
      {err && <Notice tone="bad">{err}</Notice>}
      <div className="grid g3" style={{ gap: 10 }}>
        <div style={{ gridColumn: "1 / -1" }}>{fld("title", "Title *", "text", "e.g. Interior works for ward office")}</div>
        {fld("authority", "Authority / buyer")}{fld("reference_no", "Reference no.")}{fld("location", "Location", "text", "Locality, city")}
        {fld("deadline", "Submission deadline", "datetime-local")}{fld("estimated_value", "Estimated value (₹)", "number")}{fld("emd", "EMD (₹)", "number")}
        <div style={{ gridColumn: "1 / -1" }}>{fld("document_url", "Link to notice", "url", "https://")}</div>
        <div style={{ gridColumn: "1 / -1" }}><label>Scope / description</label><textarea value={b.description} onChange={(e) => setB({ ...b, description: e.target.value })} /></div>
      </div>
      <button className="btn primary" disabled={busy || b.title.length < 5} onClick={() => run(async () => {
        const body = { ...b, deadline: b.deadline ? new Date(b.deadline).toISOString() : null, estimated_value: b.estimated_value === "" ? null : +b.estimated_value, emd: b.emd === "" ? null : +b.emd };
        onDone(await api("/tenders", { body }));
      })}>Add tender</button>
    </div>
  );
}

function UploadTenders({ onDone }: { onDone: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [ok, setOk] = useState(false);
  const [res, setRes] = useState<any>(null);
  const { err, busy, run } = useAsync();
  return (
    <div className="card" style={{ marginBottom: 14 }}>
      <h2>Import tenders from CSV</h2>
      <p className="small muted">Columns: <span className="mono">ref, title, authority, reference_no, location, deadline, estimated_value, emd, url, description, published_at</span>. Use exports from portals whose terms allow it, or from a tender service you subscribe to.</p>
      {err && <Notice tone="bad">{err}</Notice>}
      <input type="file" accept=".csv" onChange={(e) => setFile(e.target.files?.[0] || null)} />
      <label className="check" style={{ marginTop: 8 }}><input type="checkbox" checked={ok} onChange={(e) => setOk(e.target.checked)} /> This file comes from a source whose terms allow us to use it this way.</label>
      <button className="btn primary" style={{ marginTop: 8 }} disabled={!file || !ok || busy} onClick={() => run(async () => {
        const fd = new FormData(); fd.append("file", file!); fd.append("rights_confirmed", "true");
        setRes(await api("/tenders/upload", { form: fd, method: "POST" })); onDone();
      })}>Import</button>
      {res && <Notice tone="good">{res.rows} rows: {Object.entries(res.counts).map(([k, v]) => `${titleCase(k)} ${v}`).join(", ")}</Notice>}
    </div>
  );
}
