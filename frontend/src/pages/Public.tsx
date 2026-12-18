import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api } from "../api";
import { Notice, useAsync } from "../components/ui";

function PublicShell({ title, sub, children }: { title: string; sub?: string; children: React.ReactNode }) {
  return (
    <div style={{ minHeight: "100vh", background: "#f5f6f8", padding: "40px 16px" }}>
      <div className="card" style={{ maxWidth: 620, margin: "0 auto" }}>
        <h1>{title}</h1>
        {sub && <p className="muted">{sub}</p>}
        {children}
      </div>
    </div>
  );
}

export function EnquiryPage() {
  const { slug } = useParams();
  const [cfg, setCfg] = useState<any>(null);
  const [f, setF] = useState<any>({ name: "", email: "", phone: "", requirement: "", city: "Pune", locality: "", pin: "", budget: "", timeline: "", consent: false, consent_channel: "email", website: "" });
  const [done, setDone] = useState<string | null>(null);
  const { err, busy, run } = useAsync();
  useEffect(() => { api(`/public/enquiry/${slug}`).then(setCfg).catch(() => setCfg({ error: true })); }, [slug]);
  if (!cfg) return null;
  if (cfg.error) return <PublicShell title="Not found">This enquiry form is not available.</PublicShell>;
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  if (done) return <PublicShell title="Thank you"><Notice tone="good">{done}</Notice></PublicShell>;
  return (
    <PublicShell title={`Enquire with ${cfg.company}`} sub={cfg.offerings.join(" · ")}>
      {err && <Notice tone="bad">{err}</Notice>}
      <form onSubmit={(e) => { e.preventDefault(); run(async () => { const b = { ...f, email: f.email || null, phone: f.phone || null }; setDone((await api(`/public/enquiry/${slug}`, { body: b })).message); }); }}>
        <div className="grid g2" style={{ gap: 10 }}>
          <div><label>Your name</label><input value={f.name} onChange={set("name")} required /></div>
          <div><label>Email</label><input type="email" value={f.email} onChange={set("email")} /></div>
          <div><label>Phone</label><input value={f.phone} onChange={set("phone")} /></div>
          <div><label>Preferred contact channel</label><select value={f.consent_channel} onChange={set("consent_channel")}><option value="email">Email</option><option value="phone">Phone call</option><option value="whatsapp">WhatsApp</option></select></div>
        </div>
        <div className="field" style={{ marginTop: 10 }}><label>What do you need?</label><textarea value={f.requirement} onChange={set("requirement")} required minLength={10} placeholder="e.g. Interior design for a 2BHK flat including modular kitchen" /></div>
        <div className="grid g3" style={{ gap: 10 }}>
          <div><label>City</label><input value={f.city} onChange={set("city")} /></div>
          <div><label>Locality</label><input value={f.locality} onChange={set("locality")} /></div>
          <div><label>PIN code</label><input value={f.pin} onChange={set("pin")} maxLength={6} /></div>
          <div><label>Budget (optional)</label><input value={f.budget} onChange={set("budget")} /></div>
          <div><label>Timeline (optional)</label><input value={f.timeline} onChange={set("timeline")} placeholder="e.g. next month" /></div>
        </div>
        <input value={f.website} onChange={set("website")} tabIndex={-1} autoComplete="off" style={{ position: "absolute", left: -9999 }} aria-hidden />
        <Notice tone="info">{cfg.notice}</Notice>
        <label className="check"><input type="checkbox" checked={f.consent} onChange={set("consent")} /> I agree that {cfg.company} may contact me about this enquiry via my preferred channel.</label>
        <button className="btn primary" style={{ marginTop: 12 }} disabled={busy}>Send enquiry</button>
        <p className="tiny" style={{ marginTop: 10 }}>Notice version {cfg.notice_version} · <a href="/opt-out">Opt out or request deletion</a></p>
      </form>
    </PublicShell>
  );
}

export function OptOutPage() {
  const [f, setF] = useState({ request_type: "opt_out", name: "", identifier_kind: "email", identifier: "", details: "" });
  const [done, setDone] = useState<any>(null);
  const { err, busy, run } = useAsync();
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  if (done) return <PublicShell title="Request received"><Notice tone="good">{done.message} Reference: <b>{done.reference}</b></Notice></PublicShell>;
  return (
    <PublicShell title="Opt-out & data requests" sub="Ask us to stop using your information, or request access, correction or deletion.">
      {err && <Notice tone="bad">{err}</Notice>}
      <form onSubmit={(e) => { e.preventDefault(); run(async () => setDone(await api("/public/opt-out", { body: f }))); }}>
        <div className="field"><label>Request type</label>
          <select value={f.request_type} onChange={set("request_type")}><option value="opt_out">Opt out of contact</option><option value="deletion">Delete my data</option><option value="access">Access my data</option><option value="correction">Correct my data</option><option value="complaint">Complaint</option></select></div>
        <div className="field"><label>Your name</label><input value={f.name} onChange={set("name")} /></div>
        <div className="grid g2" style={{ gap: 10 }}>
          <div><label>Identify yourself by</label><select value={f.identifier_kind} onChange={set("identifier_kind")}><option value="email">Email</option><option value="phone">Phone</option><option value="author_ref">Public username / handle</option><option value="source_url">Link to a post</option></select></div>
          <div><label>Value</label><input value={f.identifier} onChange={set("identifier")} required minLength={3} /></div>
        </div>
        <div className="field" style={{ marginTop: 10 }}><label>Details (optional)</label><textarea value={f.details} onChange={set("details")} /></div>
        <button className="btn primary" disabled={busy}>Submit request</button>
      </form>
    </PublicShell>
  );
}
