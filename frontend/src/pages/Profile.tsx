import { useEffect, useState } from "react";
import { api } from "../api";
import { useAuth } from "../auth";
import { Badge, Notice, useAsync } from "../components/ui";

export default function ProfilePage() {
  const { can, me } = useAuth();
  const [p, setP] = useState<any>(null);
  const [industries, setIndustries] = useState<Record<string, string>>({});
  const [geo, setGeo] = useState<any>(null);
  const [saved, setSaved] = useState(false);
  const { err, busy, run } = useAsync();
  useEffect(() => {
    api("/workspace/profile").then((r) => { setP({ ...r.profile, offeringsText: r.profile.offerings.join(", ") }); setIndustries(r.industries); });
    api("/reference/geography").then(setGeo);
  }, []);
  if (!p) return <div className="empty">Loading…</div>;
  const edit = can("profile.edit");
  const cities = geo?.hierarchy?.[0]?.states?.[0]?.cities || [];
  const setArea = (i: number, k: string, v: any) => setP({ ...p, service_areas: p.service_areas.map((a: any, j: number) => (j === i ? { ...a, [k]: v } : a)) });
  const save = () => run(async () => {
    const r = await api("/workspace/profile", { method: "PUT", body: { ...p, offerings: p.offeringsText.split(",").map((s: string) => s.trim()).filter(Boolean) } });
    setP({ ...r.profile, offeringsText: r.profile.offerings.join(", ") });
    setSaved(true);
  });
  return (
    <>
      <div className="page-head"><div><h1>Business profile</h1><div className="muted">What you sell, who you serve and where you operate.</div></div></div>
      {err && <Notice tone="bad">{err}</Notice>}
      {saved && <Notice tone="good">Profile saved.</Notice>}
      <div className="grid g2">
        <div className="card">
          <div className="field"><label>Company name</label><input disabled={!edit} value={p.company_name} onChange={(e) => setP({ ...p, company_name: e.target.value })} /></div>
          <div className="field"><label>Industry</label>
            <select disabled={!edit} value={p.industry} onChange={(e) => setP({ ...p, industry: e.target.value })}>
              {Object.entries(industries).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </div>
          <div className="field"><label>Products / services (comma separated)</label><input disabled={!edit} value={p.offeringsText} onChange={(e) => setP({ ...p, offeringsText: e.target.value })} /></div>
          <div className="field"><label>Description</label><textarea disabled={!edit} value={p.description} onChange={(e) => setP({ ...p, description: e.target.value })} /></div>
          <div className="field"><label>Ideal customer</label><textarea disabled={!edit} value={p.ideal_customer} onChange={(e) => setP({ ...p, ideal_customer: e.target.value })} /></div>
          <div className="field"><label>Website</label><input disabled={!edit} value={p.website} onChange={(e) => setP({ ...p, website: e.target.value })} /></div>
        </div>
        <div className="card">
          <h2>Service areas</h2>
          {p.service_areas.map((a: any, i: number) => {
            const locs = cities.find((c: any) => c.city === a.city)?.localities || [];
            return (
              <div key={i} className="grid g2" style={{ gap: 8, borderBottom: "1px solid #eef0f3", paddingBottom: 10, marginBottom: 10 }}>
                <div><label>City</label><select disabled={!edit} value={a.city} onChange={(e) => setArea(i, "city", e.target.value)}><option value="">—</option>{cities.map((c: any) => <option key={c.city}>{c.city}</option>)}</select></div>
                <div><label>Locality</label><select disabled={!edit} value={a.locality} onChange={(e) => setArea(i, "locality", e.target.value)}><option value="">Whole city</option>{locs.map((l: any) => <option key={l.locality}>{l.locality}</option>)}</select></div>
                <div><label>PIN</label><input disabled={!edit} value={a.pin} maxLength={6} onChange={(e) => setArea(i, "pin", e.target.value)} />{a.pin_status && <Badge tone={a.pin_status === "validated" ? "good" : "warn"}>{a.pin_status}</Badge>}</div>
                <div><label>Radius (km)</label><input disabled={!edit} type="number" value={a.radius_km || ""} onChange={(e) => setArea(i, "radius_km", e.target.value ? +e.target.value : null)} /></div>
                {edit && <div><button className="btn sm danger" onClick={() => setP({ ...p, service_areas: p.service_areas.filter((_: any, j: number) => j !== i) })}>Remove</button></div>}
              </div>
            );
          })}
          {edit && <button className="btn" onClick={() => setP({ ...p, service_areas: [...p.service_areas, { country: "India", state: "Maharashtra", city: "Pune", locality: "", pin: "", radius_km: 10 }] })}>+ Add service area</button>}
          <div className="tiny" style={{ marginTop: 10 }}>PIN codes are validated against the approved reference dataset ({geo?.dataset} {geo?.version}).</div>
          {me?.tenant && (
            <div style={{ marginTop: 16 }}>
              <h3>Public enquiry form</h3>
              <p className="small">Share this first-party form so prospects can submit enquiries with clear notice and consent:</p>
              <a className="mono" href={`/enquiry/${me.tenant.slug}`} target="_blank" rel="noreferrer">{window.location.origin}/enquiry/{me.tenant.slug}</a>
            </div>
          )}
        </div>
      </div>
      {edit && <button className="btn primary" style={{ marginTop: 14 }} disabled={busy} onClick={save}>Save profile</button>}
    </>
  );
}
