import { useEffect, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ago, api, download, fmtDate } from "../api";
import { useAuth } from "../auth";
import { Badge, Conf, Notice, PinBadge, ScoreBadge, titleCase, useAsync } from "../components/ui";

const INTENTS: [string, string][] = [
  ["time_bound", "Time-bound requirement"], ["explicit", "Explicit requirement"], ["quote", "Budget / quotation"],
  ["comparison", "Comparison"], ["research", "General research"], ["weak", "Weak engagement"],
];
const OUTCOMES: [string, string][] = [
  ["qualified", "Qualified"], ["not_relevant", "Not relevant"], ["duplicate", "Duplicate"],
  ["already_contacted", "Already contacted"], ["needs_review", "Needs review"],
];
const WORKFLOW: [string, string][] = [
  ["new", "New"], ["reviewed", "Reviewed"], ["qualified", "Qualified"], ["not_relevant", "Not relevant"], ["assigned", "Assigned"],
  ["contacted", "Contacted (where permitted)"], ["converted", "Converted"], ["closed", "Closed"],
];
const LOC_TYPES: [string, string][] = [
  ["service", "Service / purchase area"], ["author_stated", "Author-stated"], ["business", "Business location"],
  ["mentioned", "Mentioned"], ["unknown", "Unknown / ambiguous"],
];

export default function LeadsPage() {
  const { id } = useParams();
  const [sp] = useSearchParams();
  const nav = useNavigate();
  const { can } = useAuth();
  const [geo, setGeo] = useState<any>(null);
  const [searches, setSearches] = useState<any[]>([]);
  const [sources, setSources] = useState<any[]>([]);
  const [users, setUsers] = useState<any[]>([]);
  const [f, setF] = useState<any>({
    search_id: sp.get("search_id") || "", apply_search_filters: sp.get("apply") === "1", q: "", intent: [] as string[],
    min_score: "", review_outcome: "", workflow_status: "", owner_id: "", source_id: "", city: "", locality: "", pin: "",
    radius_km: "", location_type: "", include_unlocated: true, include_duplicates: false, include_suppressed: true,
    needs_review: "", sort: "score", date_from: "",
  });
  const [page, setPage] = useState(1);
  const [data, setData] = useState<any>(null);
  const [pinCheck, setPinCheck] = useState<any>(null);
  const [exportMsg, setExportMsg] = useState<string | null>(null);
  const { err, run } = useAsync();

  useEffect(() => {
    api("/reference/geography").then(setGeo);
    api("/searches").then((r) => setSearches(r.searches));
    api("/sources").then((r) => setSources(r.sources)).catch(() => {});
    api("/workspace/users").then((r) => setUsers(r.users));
  }, []);

  const params = () => ({
    ...f, intent: f.intent, review_outcome: f.review_outcome ? [f.review_outcome] : [],
    workflow_status: f.workflow_status ? [f.workflow_status] : [], location_type: f.location_type ? [f.location_type] : [],
    needs_review: f.needs_review === "" ? undefined : f.needs_review,
    date_from: f.date_from ? new Date(Date.now() - +f.date_from * 864e5).toISOString().slice(0, 19) : undefined,
  });
  const load = () => run(async () => setData(await api("/leads", { params: { ...params(), page, page_size: 20 } })));
  useEffect(() => { load(); }, [f, page]);
  useEffect(() => {
    if (f.pin.length === 6) api(`/reference/pin/${f.pin}`).then(setPinCheck);
    else setPinCheck(null);
  }, [f.pin]);

  const set = (k: string, v: any) => { setPage(1); setF({ ...f, [k]: v }); };
  const cities = geo?.hierarchy?.[0]?.states?.[0]?.cities || [];
  const localities = cities.find((c: any) => c.city === f.city)?.localities || [];
  const doExport = (fmt: string, mode: string) =>
    run(async () => {
      const r = await download("/leads/export/file", { ...params(), fmt, mode });
      setExportMsg(`${mode === "outreach" ? "Outreach-ready" : "Research"} export: ${r.rows} rows` + (mode === "outreach" ? `, ${r.excluded} excluded (suppressed, opted-out or no permitted contact route)` : ""));
    });

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Lead inbox</h1>
          <div className="muted">Evidence-first review of permitted public and voluntarily submitted demand signals.</div>
        </div>
        {can("leads.export") && (
          <div className="row">
            <button className="btn" onClick={() => doExport("csv", "research")}>⤓ CSV (research)</button>
            <button className="btn" onClick={() => doExport("xlsx", "research")}>⤓ XLSX (research)</button>
            <button className="btn primary" onClick={() => doExport("xlsx", "outreach")}>⤓ Outreach-ready XLSX</button>
          </div>
        )}
      </div>
      {exportMsg && <Notice tone="good">{exportMsg}</Notice>}
      {err && <Notice tone="bad">{err}</Notice>}

      <div className="card" style={{ marginBottom: 14 }}>
        <div className="grid g4" style={{ gap: 10 }}>
          <div><label>Saved search</label>
            <select value={f.search_id} onChange={(e) => set("search_id", e.target.value)}>
              <option value="">All leads (incl. inbound enquiries)</option>
              {searches.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
          </div>
          <div><label>Search text</label><input placeholder="evidence, locality, product…" value={f.q} onChange={(e) => set("q", e.target.value)} /></div>
          <div><label>Minimum score</label>
            <select value={f.min_score} onChange={(e) => set("min_score", e.target.value)}>
              <option value="">Any</option><option value="80">80+ Very high</option><option value="60">60+ High</option><option value="40">40+ Researching</option><option value="70">70+ (Appendix A)</option>
            </select>
          </div>
          <div><label>Published</label>
            <select value={f.date_from} onChange={(e) => set("date_from", e.target.value)}>
              <option value="">Any time</option><option value="1">Last 24 hours</option><option value="3">Last 3 days</option><option value="7">Last 7 days</option><option value="30">Last 30 days</option>
            </select>
          </div>
          <div><label>City</label>
            <select value={f.city} onChange={(e) => setF({ ...f, city: e.target.value, locality: "" })}>
              <option value="">Any city</option>
              {cities.map((c: any) => <option key={c.city}>{c.city}</option>)}
            </select>
          </div>
          <div><label>Area / locality</label>
            <select value={f.locality} onChange={(e) => set("locality", e.target.value)} disabled={!f.city}>
              <option value="">{f.city ? "Any locality" : "Select a city first"}</option>
              {localities.map((l: any) => <option key={l.locality} value={l.locality}>{l.locality}</option>)}
            </select>
          </div>
          <div><label>PIN code</label>
            <input value={f.pin} maxLength={6} placeholder="e.g. 411057" onChange={(e) => set("pin", e.target.value.replace(/\D/g, ""))} />
            {pinCheck && <div className="tiny">{pinCheck.validated ? `✓ ${pinCheck.localities.map((l: any) => l.locality).join(", ")}` : "Not in approved reference dataset"}</div>}
          </div>
          <div><label>Radius around locality/PIN</label>
            <select value={f.radius_km} onChange={(e) => set("radius_km", e.target.value)} disabled={!f.locality && !(pinCheck?.validated)}>
              <option value="">Exact area</option><option value="5">5 km</option><option value="10">10 km</option><option value="20">20 km</option>
            </select>
          </div>
          <div><label>Location relevance</label>
            <select value={f.location_type} onChange={(e) => set("location_type", e.target.value)}>
              <option value="">Any</option>
              {LOC_TYPES.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </div>
          <div><label>Review outcome</label>
            <select value={f.review_outcome} onChange={(e) => set("review_outcome", e.target.value)}>
              <option value="">Any</option><option value="none">Not reviewed</option>
              {OUTCOMES.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </div>
          <div><label>Workflow status</label>
            <select value={f.workflow_status} onChange={(e) => set("workflow_status", e.target.value)}>
              <option value="">Any</option>{WORKFLOW.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </div>
          <div><label>Source</label>
            <select value={f.source_id} onChange={(e) => set("source_id", e.target.value)}>
              <option value="">Any source</option>{sources.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
          </div>
        </div>
        <div className="row" style={{ marginTop: 10 }}>
          <span className="small muted">Intent:</span>
          <div className="chips">
            {INTENTS.map(([k, v]) => (
              <button key={k} className={`chip ${f.intent.includes(k) ? "on" : ""}`}
                onClick={() => set("intent", f.intent.includes(k) ? f.intent.filter((x: string) => x !== k) : [...f.intent, k])}>{v}</button>
            ))}
          </div>
        </div>
        <div className="row" style={{ marginTop: 10 }}>
          <label className="check"><input type="checkbox" checked={f.include_unlocated} onChange={(e) => set("include_unlocated", e.target.checked)} /> Include unlocated / ambiguous</label>
          <label className="check"><input type="checkbox" checked={f.include_duplicates} onChange={(e) => set("include_duplicates", e.target.checked)} /> Show likely duplicates</label>
          <label className="check"><input type="checkbox" checked={f.include_suppressed} onChange={(e) => set("include_suppressed", e.target.checked)} /> Show suppressed</label>
          <label className="check"><input type="checkbox" checked={f.needs_review === true} onChange={(e) => set("needs_review", e.target.checked ? true : "")} /> Needs human review only</label>
          {f.search_id && <label className="check"><input type="checkbox" checked={f.apply_search_filters} onChange={(e) => set("apply_search_filters", e.target.checked)} /> Apply saved search's geography &amp; threshold</label>}
          <span style={{ flex: 1 }} />
          <select value={f.sort} onChange={(e) => set("sort", e.target.value)} style={{ width: 170 }}>
            <option value="score">Sort: highest score</option><option value="recent">Sort: most recent</option>
          </select>
        </div>
        {data?.meta?.radius?.error && <Notice tone="warn">{data.meta.radius.error}</Notice>}
      </div>

      <div className={id ? "drawer-wrap" : ""}>
        <div className="card" style={{ padding: 0 }}>
          <table>
            <thead><tr><th style={{ width: 70 }}>Score</th><th>Evidence &amp; requirement</th><th style={{ width: 200 }}>Location</th><th style={{ width: 160 }}>Source &amp; time</th><th style={{ width: 130 }}>Status</th></tr></thead>
            <tbody>
              {data?.items.map((l: any) => (
                <tr key={l.id} className={`click ${String(l.id) === id ? "sel" : ""}`} onClick={() => nav(`/leads/${l.id}${window.location.search}`)}>
                  <td><ScoreBadge score={l.score} label={l.score_label} /></td>
                  <td>
                    <div style={{ marginBottom: 4 }}>“{l.evidence.length > 150 ? l.evidence.slice(0, 150) + "…" : l.evidence}”</div>
                    <div className="row" style={{ gap: 6 }}>
                      <Badge tone="info">{l.intent_label}</Badge>
                      {l.product_service && <Badge>{l.product_service}</Badge>}
                      {l.budget && <Badge>Budget {l.budget}</Badge>}
                      {l.timeline && <Badge>⏱ {l.timeline}</Badge>}
                      {l.needs_human_review && <Badge tone="warn">Needs review</Badge>}
                      {l.is_duplicate && <Badge tone="warn">Likely duplicate</Badge>}
                      {l.contactability.suppressed && <Badge tone="bad">Suppressed</Badge>}
                    </div>
                  </td>
                  <td>
                    <div>{l.locality || l.city || <span className="muted">Unlocated</span>}{l.locality && l.city ? `, ${l.city}` : ""}</div>
                    <div className="tiny">{l.location_type_label} · {l.location_confidence}</div>
                    <div style={{ marginTop: 3 }}><PinBadge pin={l.pin} status={l.pin_status} raw={l.pin_raw} /></div>
                  </td>
                  <td>
                    <div className="small">{l.source.name}</div>
                    <div className="tiny">Published {ago(l.source_published_at)}</div>
                  </td>
                  <td>
                    <div className="small">{l.workflow_status_label}</div>
                    {l.owner && <div className="tiny">Owner: {l.owner.name}</div>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {data && data.items.length === 0 && <div className="empty">No leads match these filters.</div>}
          {data && (
            <div className="pager" style={{ padding: "0 12px 12px" }}>
              <span className="small muted">{data.total} leads</span>
              <button className="btn sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>‹ Prev</button>
              <span className="small">Page {page} / {Math.max(1, Math.ceil(data.total / 20))}</span>
              <button className="btn sm" disabled={page * 20 >= data.total} onClick={() => setPage(page + 1)}>Next ›</button>
            </div>
          )}
        </div>
        {id && <LeadDetail id={id} users={users} onChange={load} onClose={() => nav(`/leads${window.location.search}`)} />}
      </div>
    </>
  );
}

function LeadDetail({ id, users, onChange, onClose }: { id: string; users: any[]; onChange: () => void; onClose: () => void }) {
  const { can } = useAuth();
  const [l, setL] = useState<any>(null);
  const [note, setNote] = useState("");
  const [tab, setTab] = useState("evidence");
  const { err, run } = useAsync();
  const load = () => api(`/leads/${id}`).then(setL);
  useEffect(() => { setL(null); load(); }, [id]);
  if (!l) return <div className="card">Loading…</div>;
  const act = (fn: () => Promise<any>) => run(async () => { await fn(); await load(); onChange(); });
  const ex = l.extraction || {};
  const maxPts = Math.max(...l.score_factors.map((x: any) => x.weight), 1);
  return (
    <div className="card sticky">
      <div className="row between">
        <div className="row"><ScoreBadge score={l.score} label={l.score_label} /><div><div style={{ fontWeight: 700 }}>Lead #{l.id}</div><div className="tiny">{l.intent_label} · overall <b>{l.confidence}</b> confidence</div></div></div>
        <button className="btn sm" onClick={onClose} aria-label="Close">✕</button>
      </div>
      {err && <Notice tone="bad">{err}</Notice>}
      <div className="tabs" style={{ marginTop: 12 }}>
        {[["evidence", "Evidence"], ["score", "Score"], ["location", "Location"], ["manage", "Manage"], ["history", "History"]].map(([k, v]) => (
          <button key={k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{v}</button>
        ))}
      </div>

      {tab === "evidence" && (
        <div className="stack">
          {l.deidentified ? <Notice tone="warn">This record has been de-identified.</Notice> : <div className="evidence">“{l.evidence}”</div>}
          {!l.deidentified && l.extraction?.source_context && (
            <div className="small muted">
              {l.extraction.source_context.own_channel ? "Comment on your " : "From "}{l.extraction.source_context.channel}
              {l.extraction.source_context.post && <> post: <i>“{l.extraction.source_context.post}”</i></>}
            </div>
          )}
          <div className="kv">
            <div>Source</div><div>{l.source.name} <span className="tiny">({titleCase(l.source.type)})</span></div>
            <div>Source reference</div><div>{l.source_url ? <a href={l.source_url} target="_blank" rel="noreferrer">Open source ↗</a> : <span className="mono">{l.source_ref}</span>}{!l.source_url && <span className="tiny"> (URL not permitted/available)</span>}</div>
            <div>Public reference</div><div>{l.author_ref ? <span className="mono">@{l.author_ref}</span> : <span className="muted">Not stored (not permitted by source)</span>}</div>
            <div>Published</div><div>{fmtDate(l.source_published_at)} <span className="tiny">({ago(l.source_published_at)})</span></div>
            <div>Retrieved</div><div>{fmtDate(l.retrieved_at)}</div>
            <div>Signal type</div><div>{titleCase(l.signal_type)}</div>
          </div>
          <div>
            <h3>Requirement summary <Badge>Machine-generated</Badge></h3>
            <p>{l.requirement_summary}</p>
          </div>
          <table>
            <thead><tr><th>Extracted field</th><th>Value</th><th>Evidence</th><th>Confidence</th></tr></thead>
            <tbody>
              <tr><td>Intent</td><td>{l.intent_label}</td><td className="small">{ex.intent?.evidence ? `“${ex.intent.evidence}”` : "—"}</td><td><Conf c={l.intent_confidence} /></td></tr>
              <tr><td>Product / service</td><td>{l.product_service || "—"}</td><td className="small">{ex.product_service?.evidence || "—"}</td><td><Conf c={ex.product_service?.confidence} /></td></tr>
              <tr><td>Budget</td><td>{l.budget || <span className="muted">null — not stated</span>}</td><td className="small">{ex.budget?.evidence ? `“${ex.budget.evidence}”` : "—"}</td><td>{l.budget ? <Conf c="high" /> : "—"}</td></tr>
              <tr><td>Timeline</td><td>{l.timeline || <span className="muted">null — not stated</span>}</td><td className="small">{ex.timeline?.evidence ? `“${ex.timeline.evidence}”` : "—"}</td><td>{l.timeline ? <Conf c="high" /> : "—"}</td></tr>
              <tr><td>Details</td><td colSpan={3}>{(l.requirement_details || []).map((d: any) => <Badge key={d.value}>{d.value}</Badge>)}{!l.requirement_details?.length && "—"}</td></tr>
            </tbody>
          </table>
          <div className="tiny">Matched phrases: {l.matched_keywords.join(", ") || "—"} · Extractor {l.model_version}</div>
          {l.review_reasons?.length > 0 && <Notice tone="warn">Routed for human review: {l.review_reasons.join("; ")}</Notice>}
          {l.duplicate_parent && <Notice tone="warn">Likely duplicate of <a href={`/leads/${l.duplicate_parent}`}>lead #{l.duplicate_parent}</a>.</Notice>}
          {l.related?.length > 0 && <div className="small">Related public signals from the same public reference: {l.related.map((r: any) => <a key={r.id} href={`/leads/${r.id}`} style={{ marginRight: 8 }}>#{r.id}</a>)}</div>}
        </div>
      )}

      {tab === "score" && (
        <div>
          <Notice tone="info">{l.score_explanation}</Notice>
          {l.score_factors.map((x: any) => (
            <div className="factor" key={x.factor} title={x.explanation}>
              <div><div>{x.label}</div><div className="tiny">{x.explanation}</div></div>
              <div className="track"><div className="cap" style={{ width: `${(x.weight / maxPts) * 100}%` }} /><div className="fill" style={{ width: `${(x.points / maxPts) * 100}%` }} /></div>
              <div className="small" style={{ textAlign: "right" }}><b>{x.points}</b> / {x.weight}</div>
            </div>
          ))}
          <div className="tiny">Light bar = factor weight; dark bar = points earned. Scoring {l.scoring_version}. Likes, views and engagement never outweigh an explicit stated need; sensitive attributes are not used.</div>
        </div>
      )}

      {tab === "location" && (
        <div className="stack">
          <div className="kv">
            <div>Relevant location</div><div>{[l.locality, l.city, l.state, l.country].filter(Boolean).join(", ") || <span className="muted">Unlocated — not guessed</span>}</div>
            <div>Location type</div><div><Badge tone="info">{l.location_type_label}</Badge></div>
            <div>Confidence</div><div><Conf c={l.location_confidence} /></div>
            <div>PIN code</div><div><PinBadge pin={l.pin} status={l.pin_status} raw={l.pin_raw} /></div>
            <div>Radius-ready</div><div>{l.coords_reliable ? "Yes — locality centroid from reference dataset" : "No — location quality insufficient"}</div>
          </div>
          {l.location_evidence && <div className="evidence small">“{l.location_evidence}”</div>}
          <div className="small"><b>Provenance:</b> {l.location_provenance}</div>
          <div className="small"><b>PIN provenance:</b> {l.pin_provenance}</div>
          {l.other_locations?.length > 0 && (
            <table>
              <thead><tr><th>Place mentioned</th><th>Resolved</th><th>Classified as</th></tr></thead>
              <tbody>{l.other_locations.map((o: any, i: number) => <tr key={i}><td>{o.text}</td><td>{o.resolved}{o.ambiguous && <Badge tone="warn">ambiguous</Badge>}</td><td>{o.type_label}</td></tr>)}</tbody>
            </table>
          )}
          <div className="tiny">The author's own location is never silently assumed to be the service area.</div>
        </div>
      )}

      {tab === "manage" && (
        <div className="stack">
          <div>
            <h3>Contactability &amp; consent</h3>
            <div className="kv">
              <div>Summary</div><div><Badge tone={l.contactability.outreach_eligible ? "good" : "warn"}>{l.contactability.summary}</Badge></div>
              <div>Public business contact</div><div>{l.contactability.public_business_contact}</div>
              <div>Volunteered contact</div><div>{l.contactability.volunteered_contact}</div>
              <div>Consent</div><div>{l.contactability.consent}{l.consent && <span className="tiny"> — {l.consent.source}, {l.consent.channel}, {l.consent.purpose}, {fmtDate(l.consent.timestamp)}</span>}</div>
              <div>Opt-out / suppression</div><div>{l.contactability.opt_out} / {l.contactability.suppressed ? "suppressed" : "not suppressed"}</div>
              {l.volunteered_contact && <><div>Contact (consented)</div><div>{Object.entries(l.volunteered_contact).map(([k, v]) => <div key={k}>{k}: {String(v)}</div>)}</div></>}
            </div>
            {!l.contactability.outreach_eligible && <div className="tiny" style={{ marginTop: 6 }}>No marketing consent is implied by a public post. Use only a permitted contact route if one exists.</div>}
          </div>
          {can("leads.review") && (
            <div>
              <h3>Review outcome <span className="tiny">current: {l.review_outcome_label}</span></h3>
              <div className="row">
                {OUTCOMES.map(([k, v]) => (
                  <button key={k} className={`btn sm ${k === "qualified" ? "good" : k === "not_relevant" ? "danger" : ""}`} disabled={l.review_outcome === k}
                    onClick={() => act(() => api(`/leads/${l.id}/review`, { body: { outcome: k } }))}>{v}</button>
                ))}
              </div>
            </div>
          )}
          {(can("leads.assign") || can("leads.handoff")) && (
            <div className="grid g2" style={{ gap: 10 }}>
              <div><label>Workflow status</label>
                <select value={l.workflow_status} onChange={(e) => act(() => api(`/leads/${l.id}`, { method: "PATCH", body: { workflow_status: e.target.value } }))}>
                  {WORKFLOW.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </select>
              </div>
              {can("leads.assign") && (
                <div><label>Owner</label>
                  <select value={l.owner?.id || ""} onChange={(e) => act(() => api(`/leads/${l.id}`, { method: "PATCH", body: e.target.value ? { owner_id: +e.target.value } : { clear_owner: true } }))}>
                    <option value="">Unassigned</option>
                    {users.filter((u) => u.active).map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
                  </select>
                </div>
              )}
              {can("leads.assign") && (
                <>
                  <div><label>Next action</label><input defaultValue={l.next_action || ""} onBlur={(e) => e.target.value !== (l.next_action || "") && act(() => api(`/leads/${l.id}`, { method: "PATCH", body: { next_action: e.target.value } }))} /></div>
                  <div><label>Next action date</label><input type="date" defaultValue={l.next_action_date?.slice(0, 10) || ""} onChange={(e) => e.target.value && act(() => api(`/leads/${l.id}`, { method: "PATCH", body: { next_action_date: e.target.value + "T09:00:00" } }))} /></div>
                </>
              )}
            </div>
          )}
          {can("leads.review") && (
            <div>
              <h3>Notes</h3>
              <div className="row" style={{ flexWrap: "nowrap" }}>
                <input value={note} placeholder="Add an internal note…" onChange={(e) => setNote(e.target.value)} />
                <button className="btn" disabled={!note.trim()} onClick={() => act(async () => { await api(`/leads/${l.id}/notes`, { body: { text: note } }); setNote(""); })}>Add</button>
              </div>
            </div>
          )}
          {l.notes.map((n: any) => <div key={n.id} className="small" style={{ borderBottom: "1px solid #eef0f3", padding: "6px 0" }}><b>{n.user}</b> <span className="tiny">{fmtDate(n.created_at)}</span><div>{n.text}</div></div>)}
        </div>
      )}

      {tab === "history" && (
        <table>
          <thead><tr><th>When</th><th>Who</th><th>Action</th></tr></thead>
          <tbody>{l.history.map((h: any, i: number) => <tr key={i}><td className="small">{fmtDate(h.at)}</td><td className="small">{h.user || "system"}</td><td className="small">{h.action}{h.details && Object.keys(h.details).length > 0 && <div className="tiny mono">{JSON.stringify(h.details)}</div>}</td></tr>)}</tbody>
        </table>
      )}
    </div>
  );
}
