import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, fmtDate } from "../api";
import { useAuth } from "../auth";
import { Badge, Notice, useAsync } from "../components/ui";

const EMPTY = {
  name: "", offering: "", source_ids: [] as number[], include_phrases: [] as string[], negative_phrases: [] as string[],
  date_range_days: 7, country: "India", state: "Maharashtra", city: "Pune", locality: "", pin: "", radius_km: null as number | null,
  location_types: [] as string[], min_score: 0, schedule_hours: null as number | null,
};

export default function SearchesPage() {
  const { can } = useAuth();
  const [searches, setSearches] = useState<any[]>([]);
  const [sources, setSources] = useState<any[]>([]);
  const [keywords, setKeywords] = useState<any[]>([]);
  const [geo, setGeo] = useState<any>(null);
  const [edit, setEdit] = useState<any>(null);
  const [lastRun, setLastRun] = useState<any>(null);
  const [pinCheck, setPinCheck] = useState<any>(null);
  const { err, busy, run } = useAsync();
  const load = () => api("/searches").then((r) => setSearches(r.searches));
  useEffect(() => {
    load();
    api("/sources").then((r) => setSources(r.sources.filter((x: any) => x.content_kind !== "tenders"))).catch(() => {});
    api("/keywords").then((r) => setKeywords(r.keywords));
    api("/reference/geography").then(setGeo);
  }, []);
  useEffect(() => {
    if (edit?.pin?.length === 6) api(`/reference/pin/${edit.pin}`).then(setPinCheck);
    else setPinCheck(null);
  }, [edit?.pin]);

  const accepted = keywords.filter((k) => k.status === "accepted");
  const startNew = () => setEdit({
    ...EMPTY, include_phrases: accepted.filter((k) => k.kind !== "negative").map((k) => k.phrase),
    negative_phrases: accepted.filter((k) => k.kind === "negative").map((k) => k.phrase),
    source_ids: sources.filter((s) => s.eligible && s.searchable).map((s) => s.id),
  });
  const save = () => run(async () => {
    const body = { ...edit, radius_km: edit.radius_km || null, schedule_hours: edit.schedule_hours || null };
    const s = edit.id ? await api(`/searches/${edit.id}`, { method: "PUT", body }) : await api("/searches", { body });
    setEdit(null);
    await load();
    return s;
  });
  const runSearch = (id: number) => run(async () => { setLastRun(await api(`/searches/${id}/run`, { method: "POST" })); await load(); });
  const cities = geo?.hierarchy?.[0]?.states?.[0]?.cities || [];
  const localities = cities.find((c: any) => c.city === edit?.city)?.localities || [];
  const toggle = (arr: any[], v: any) => (arr.includes(v) ? arr.filter((x) => x !== v) : [...arr, v]);

  return (
    <>
      <div className="page-head">
        <div><h1>Saved searches</h1><div className="muted">Combine sources, intent phrases, geography, date range and a minimum intent threshold.</div></div>
        {can("searches.edit") && <button className="btn primary" onClick={startNew}>+ New search</button>}
      </div>
      {err && <Notice tone="bad">{err}</Notice>}

      {lastRun && (
        <div className="card" style={{ marginBottom: 14 }}>
          <div className="row between"><h2>Run #{lastRun.id} completed in {lastRun.duration_ms} ms</h2><button className="btn sm" onClick={() => setLastRun(null)}>✕</button></div>
          <div className="row" style={{ marginBottom: 10 }}>
            {Object.entries(lastRun.stats).map(([k, v]) => <Badge key={k} tone={k === "stored" ? "good" : undefined}>{k.replace(/_/g, " ")}: {String(v)}</Badge>)}
          </div>
          <table>
            <thead><tr><th>Source</th><th>Status</th><th>Detail</th></tr></thead>
            <tbody>
              {lastRun.source_results.map((r: any) => (
                <tr key={r.source_id}>
                  <td>{r.source}</td>
                  <td><Badge tone={r.status === "ok" ? "good" : r.status === "skipped" ? "warn" : "bad"}>{r.status}</Badge></td>
                  <td className="small">{r.reason || (r.outcomes ? Object.entries(r.outcomes).map(([k, v]) => `${k.replace(/_/g, " ")}: ${v}`).join(" · ") : "")}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="tiny" style={{ marginTop: 6 }}>Sources that are unapproved, revoked, paused or over quota are skipped — the platform never bypasses access restrictions.</div>
        </div>
      )}

      {edit && (
        <div className="card" style={{ marginBottom: 14 }}>
          <h2>{edit.id ? "Edit search" : "New saved search"}</h2>
          <div className="grid g3" style={{ gap: 12 }}>
            <div><label>Search name</label><input value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} placeholder="e.g. Modular kitchens – Wakad" /></div>
            <div><label>Business offering</label><input value={edit.offering} onChange={(e) => setEdit({ ...edit, offering: e.target.value })} placeholder="Interior design and modular kitchens" /></div>
            <div><label>Date range</label>
              <select value={edit.date_range_days} onChange={(e) => setEdit({ ...edit, date_range_days: +e.target.value })}>
                <option value={1}>Last 24 hours</option><option value={3}>Last 3 days</option><option value={7}>Last 7 days</option><option value={14}>Last 14 days</option><option value={30}>Last 30 days</option>
              </select>
            </div>
            <div><label>Country / state</label><input value={`${edit.country} / ${edit.state}`} disabled /></div>
            <div><label>City</label>
              <select value={edit.city} onChange={(e) => setEdit({ ...edit, city: e.target.value, locality: "" })}>
                <option value="">Any</option>{cities.map((c: any) => <option key={c.city}>{c.city}</option>)}
              </select>
            </div>
            <div><label>Area / locality</label>
              <select value={edit.locality} onChange={(e) => setEdit({ ...edit, locality: e.target.value })}>
                <option value="">Whole city</option>{localities.map((l: any) => <option key={l.locality}>{l.locality}</option>)}
              </select>
            </div>
            <div><label>PIN code</label>
              <input value={edit.pin} maxLength={6} onChange={(e) => setEdit({ ...edit, pin: e.target.value.replace(/\D/g, "") })} placeholder="optional" />
              {pinCheck && <div className="tiny">{pinCheck.validated ? `✓ Validated: ${pinCheck.localities.map((l: any) => l.locality).join(", ")}` : "⚠ Not in approved postal dataset — will remain unverified"}</div>}
            </div>
            <div><label>Radius (around validated point)</label>
              <select value={edit.radius_km || ""} onChange={(e) => setEdit({ ...edit, radius_km: e.target.value ? +e.target.value : null })} disabled={!edit.locality && !pinCheck?.validated}>
                <option value="">None</option><option value={5}>5 km</option><option value={10}>10 km</option><option value={20}>20 km</option>
              </select>
            </div>
            <div><label>Minimum intent score: {edit.min_score}</label><input type="range" min={0} max={100} step={5} value={edit.min_score} onChange={(e) => setEdit({ ...edit, min_score: +e.target.value })} /></div>
            <div><label>Scheduled refresh</label>
              <select value={edit.schedule_hours || ""} onChange={(e) => setEdit({ ...edit, schedule_hours: e.target.value ? +e.target.value : null })}>
                <option value="">Manual only</option><option value={6}>Every 6 hours</option><option value={12}>Every 12 hours</option><option value={24}>Daily</option><option value={168}>Weekly</option>
              </select>
              <div className="tiny">Runs within source quotas and plan limits.</div>
            </div>
            <div style={{ gridColumn: "span 2" }}><label>Location relevance (empty = all)</label>
              <div className="chips">
                {[["service", "Service / purchase area"], ["author_stated", "Author-stated"], ["business", "Business"], ["mentioned", "Mentioned"]].map(([k, v]) => (
                  <button key={k} className={`chip ${edit.location_types.includes(k) ? "on" : ""}`} onClick={() => setEdit({ ...edit, location_types: toggle(edit.location_types, k) })}>{v}</button>
                ))}
              </div>
            </div>
          </div>
          <div style={{ marginTop: 14 }}>
            <label>Sources (only approved sources can be collected)</label>
            <div className="chips">
              {sources.filter((s) => s.searchable).map((s) => (
                <label key={s.id} className={`chip ${edit.source_ids.includes(s.id) ? "on" : ""}`} title={s.eligibility_reason} style={{ opacity: s.eligible ? 1 : 0.6 }}>
                  <input type="checkbox" checked={edit.source_ids.includes(s.id)} onChange={() => setEdit({ ...edit, source_ids: toggle(edit.source_ids, s.id) })} />
                  {s.name} {!s.eligible && <Badge tone="warn">{s.permission_status}</Badge>}
                </label>
              ))}
            </div>
          </div>
          <div className="grid g2" style={{ marginTop: 14 }}>
            <div><label>Intent phrases ({edit.include_phrases.length}) — from accepted keywords</label>
              <div className="chips">{accepted.filter((k) => k.kind !== "negative").map((k) => (
                <button key={k.id} className={`chip ${edit.include_phrases.includes(k.phrase) ? "on" : ""}`} onClick={() => setEdit({ ...edit, include_phrases: toggle(edit.include_phrases, k.phrase) })}>{k.phrase}</button>
              ))}</div>
            </div>
            <div><label>Negative phrases ({edit.negative_phrases.length})</label>
              <div className="chips">{accepted.filter((k) => k.kind === "negative").map((k) => (
                <button key={k.id} className={`chip ${edit.negative_phrases.includes(k.phrase) ? "on" : ""}`} onClick={() => setEdit({ ...edit, negative_phrases: toggle(edit.negative_phrases, k.phrase) })}>{k.phrase}</button>
              ))}</div>
              <div className="tiny" style={{ marginTop: 6 }}>Manage phrases in the <Link to="/keywords">keyword assistant</Link>.</div>
            </div>
          </div>
          <div className="row" style={{ marginTop: 14 }}>
            <button className="btn primary" disabled={busy || !edit.name} onClick={save}>Save search</button>
            <button className="btn" onClick={() => setEdit(null)}>Cancel</button>
          </div>
        </div>
      )}

      <div className="card" style={{ padding: 0 }}>
        <table>
          <thead><tr><th>Search</th><th>Geography</th><th>Sources</th><th>Threshold</th><th>Schedule</th><th>Last run</th><th>Leads</th><th></th></tr></thead>
          <tbody>
            {searches.map((s) => (
              <tr key={s.id}>
                <td><b>{s.name}</b><div className="tiny">{s.offering} · {s.include_phrases.length} phrases · {s.negative_phrases.length} exclusions · last {s.date_range_days} days</div></td>
                <td className="small">{[s.locality, s.city].filter(Boolean).join(", ") || "Any"}{s.pin && <div className="tiny">PIN {s.pin}</div>}{s.radius_km && <div className="tiny">+{s.radius_km} km radius</div>}</td>
                <td className="small">{s.source_ids.length}</td>
                <td>{s.min_score}+</td>
                <td className="small">{s.schedule_hours ? `Every ${s.schedule_hours} h` : "Manual"}{s.next_run_at && <div className="tiny">next {fmtDate(s.next_run_at)}</div>}</td>
                <td className="small">{fmtDate(s.last_run_at)}{s.last_run && <div className="tiny">{s.last_run.stats.fetched || 0} fetched · {s.last_run.stats.stored || 0} new</div>}</td>
                <td><Link to={`/leads?search_id=${s.id}&apply=1`}>{s.lead_count} →</Link></td>
                <td>
                  <div className="row" style={{ flexWrap: "nowrap" }}>
                    {can("searches.run") && <button className="btn sm primary" disabled={busy} onClick={() => runSearch(s.id)}>Run now</button>}
                    {can("searches.edit") && <button className="btn sm" onClick={() => setEdit({ ...s })}>Edit</button>}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {searches.length === 0 && <div className="empty">No saved searches yet.</div>}
      </div>
    </>
  );
}
