import { useEffect, useState } from "react";
import { api, fmtDate } from "../api";
import { Badge, Notice, useAsync } from "./ui";

export type ConnectorSpec = {
  key: string; label: string; source_type: string; needs_secret: boolean; secret_label: string; description: string;
  config_fields: { key: string; label: string; kind: string; help: string; required: boolean; placeholder: string }[];
  default_permitted_fields: string[]; terms_hint: string; default_retention_days: number; searchable: boolean; creatable: boolean;
};

let catalogue: Promise<ConnectorSpec[]> | null = null;
export const useConnectors = () => {
  const [list, setList] = useState<ConnectorSpec[]>([]);
  useEffect(() => {
    catalogue = catalogue || api("/sources/connectors").then((r) => r.connectors);
    catalogue.then(setList);
  }, []);
  return list;
};

const toInput = (kind: string, v: any) =>
  v === undefined || v === null ? "" : kind === "list" ? (v as string[]).join("\n") : kind === "json" ? JSON.stringify(v, null, 0) : String(v);

export function ConfigFields({ spec, value, onChange }: { spec: ConnectorSpec; value: Record<string, string>; onChange: (v: Record<string, string>) => void }) {
  if (!spec.config_fields.length) return null;
  return (
    <div className="grid g2" style={{ gap: 10 }}>
      {spec.config_fields.map((f) => {
        const set = (x: string) => onChange({ ...value, [f.key]: x });
        const v = value[f.key] ?? "";
        const wide = f.kind === "list" || f.kind === "json";
        return (
          <label key={f.key} className="field" style={wide ? { gridColumn: "1 / -1" } : undefined}>
            <span>{f.label}{f.required && " *"}</span>
            {f.kind.startsWith("select:") ? (
              <select value={v} onChange={(e) => set(e.target.value)}>
                <option value="">Default</option>
                {f.kind.slice(7).split(",").map((o) => <option key={o} value={o}>{o}</option>)}
              </select>
            ) : wide ? (
              <textarea rows={f.kind === "list" ? 3 : 2} value={v} placeholder={f.placeholder} onChange={(e) => set(e.target.value)} />
            ) : (
              <input type={f.kind === "number" ? "number" : "text"} value={v} placeholder={f.placeholder} onChange={(e) => set(e.target.value)} />
            )}
            {f.help && <span className="tiny">{f.help}</span>}
          </label>
        );
      })}
    </div>
  );
}

const FIELDS = ["text", "timestamp", "url", "author_ref"];

export function AddSourceForm({ onDone, onCancel }: { onDone: (s: any) => void; onCancel: () => void }) {
  const specs = useConnectors().filter((s) => s.creatable);
  const [key, setKey] = useState("reddit_api");
  const spec = specs.find((s) => s.key === key);
  const [f, setF] = useState({ name: "", owner: "", access_method: "", purpose_restrictions: "", terms_note: "", retention_days: 30, rate_limit_per_hour: 60, quota_daily: 500, cost_per_1k_items: 0 });
  const [cfg, setCfg] = useState<Record<string, string>>({});
  const [secret, setSecret] = useState("");
  const [fields, setFields] = useState<string[]>([]);
  const [kind, setKind] = useState("signals");
  const [tenants, setTenants] = useState<any[]>([]);
  const [ownerTenant, setOwnerTenant] = useState("");
  useEffect(() => { api("/admin/overview").then((r) => setTenants(r.tenants)).catch(() => setTenants([])); }, []);
  const { err, busy, run } = useAsync();
  const tenderCapable = ["rss", "json_api", "webhook"].includes(key);
  useEffect(() => {
    if (!spec) return;
    setFields(spec.default_permitted_fields);
    setF((x) => ({ ...x, name: x.name || spec.label, retention_days: spec.default_retention_days, terms_note: spec.terms_hint }));
    setCfg({});
  }, [spec?.key]);
  if (!spec) return null;
  return (
    <div className="card" style={{ marginBottom: 14 }}>
      <h2>Add a source</h2>
      <p className="small muted">New sources start as <b>pending</b>. Nothing is collected until a reviewer records an approval with a legal or platform-policy reference. Use <b>Test connection</b> to check the setup first.</p>
      {err && <Notice tone="bad">{err}</Notice>}
      <div className="grid g2" style={{ gap: 10 }}>
        <label className="field"><span>Connector</span>
          <select value={key} onChange={(e) => { setKey(e.target.value); setF((x) => ({ ...x, name: "" })); }}>
            {specs.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}
          </select>
          <span className="tiny">{spec.description}</span>
        </label>
        <label className="field"><span>Name *</span><input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
        {key === "meta_graph" && (
          <label className="field"><span>Owning workspace *</span>
            <select value={ownerTenant} onChange={(e) => setOwnerTenant(e.target.value)}>
              <option value="">Choose…</option>
              {tenants.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </select>
            <span className="tiny">Only this workspace can use or see this Page's comments.</span>
          </label>
        )}
        {tenderCapable && (
          <label className="field"><span>Used for</span>
            <select value={kind} onChange={(e) => setKind(e.target.value)}>
              <option value="signals">Demand signals (lead inbox)</option>
              <option value="tenders">Tender notices (Open tenders page)</option>
            </select>
          </label>
        )}
        {spec.needs_secret && (
          <label className="field"><span>{spec.secret_label} *</span>
            <input type="password" autoComplete="new-password" value={secret} onChange={(e) => setSecret(e.target.value)} />
            <span className="tiny">Stored encrypted. It is never shown again.</span>
          </label>
        )}
        <label className="field"><span>Owner</span><input value={f.owner} onChange={(e) => setF({ ...f, owner: e.target.value })} /></label>
      </div>
      <div style={{ marginTop: 10 }}><ConfigFields spec={spec} value={cfg} onChange={setCfg} /></div>
      <div className="grid g2" style={{ gap: 10, marginTop: 10 }}>
        <label className="field"><span>Access method</span><input value={f.access_method} placeholder="e.g. Official API under developer terms" onChange={(e) => setF({ ...f, access_method: e.target.value })} /></label>
        <label className="field"><span>Purpose restrictions</span><input value={f.purpose_restrictions} onChange={(e) => setF({ ...f, purpose_restrictions: e.target.value })} /></label>
        <label className="field" style={{ gridColumn: "1 / -1" }}><span>Terms note</span><input value={f.terms_note} onChange={(e) => setF({ ...f, terms_note: e.target.value })} /></label>
        <label className="field"><span>Retention (days)</span><input type="number" value={f.retention_days} onChange={(e) => setF({ ...f, retention_days: +e.target.value })} /></label>
        <label className="field"><span>Requests per hour</span><input type="number" value={f.rate_limit_per_hour} onChange={(e) => setF({ ...f, rate_limit_per_hour: +e.target.value })} /></label>
        <label className="field"><span>Items per day</span><input type="number" value={f.quota_daily} onChange={(e) => setF({ ...f, quota_daily: +e.target.value })} /></label>
        <label className="field"><span>Cost per 1,000 items ($)</span><input type="number" step="0.1" value={f.cost_per_1k_items} onChange={(e) => setF({ ...f, cost_per_1k_items: +e.target.value })} /></label>
      </div>
      <div className="row" style={{ marginTop: 10 }}>
        <span className="small">Fields we may store:</span>
        {FIELDS.map((x) => (
          <label key={x} className="check"><input type="checkbox" checked={fields.includes(x)} onChange={(e) => setFields(e.target.checked ? [...fields, x] : fields.filter((y) => y !== x))} /> {x}</label>
        ))}
      </div>
      <div className="row" style={{ marginTop: 12 }}>
        <button className="btn primary" disabled={busy || !f.name || (spec.needs_secret && !secret) || (key === "meta_graph" && !ownerTenant)} onClick={() => run(async () => {
          onDone(await api("/sources", { body: { ...f, connector: key, config: cfg, secret, permitted_fields: fields, content_kind: tenderCapable ? kind : "signals", owner_tenant_id: ownerTenant ? +ownerTenant : null } }));
        })}>Create source (pending)</button>
        <button className="btn" onClick={onCancel}>Cancel</button>
      </div>
    </div>
  );
}

export function SourceSetup({ src, canManage, canTest, onSaved }: { src: any; canManage: boolean; canTest: boolean; onSaved: () => void }) {
  const spec = useConnectors().find((s) => s.key === src.connector);
  const [cfg, setCfg] = useState<Record<string, string>>({});
  const [secret, setSecret] = useState("");
  const [phrases, setPhrases] = useState("");
  const [test, setTest] = useState<any>(null);
  const [saved, setSaved] = useState(false);
  const { err, busy, run } = useAsync();
  useEffect(() => {
    if (!spec) return;
    const c: Record<string, string> = {};
    spec.config_fields.forEach((f) => (c[f.key] = toInput(f.kind, src.config?.[f.key])));
    setCfg(c); setTest(null); setSecret(""); setSaved(false);
  }, [src.id, spec?.key]);
  if (!spec || (!canManage && !canTest)) return null;
  const hook = `${window.location.origin}/api/sources/${src.id}/webhook`;
  return (
    <div style={{ marginTop: 14 }}>
      <h3>Connection</h3>
      {err && <Notice tone="bad">{err}</Notice>}
      <div className="small" style={{ marginBottom: 8 }}>
        <Badge>{spec.label}</Badge>{" "}
        {spec.needs_secret && (src.has_secret ? <Badge tone="good">{spec.secret_label} saved</Badge> : <Badge tone="warn">{spec.secret_label} missing</Badge>)}
        {src.requests_this_hour > 0 && <span className="tiny"> · {src.requests_this_hour} / {src.rate_limit_per_hour} requests this hour</span>}
      </div>
      {canManage && (
        <>
          <ConfigFields spec={spec} value={cfg} onChange={setCfg} />
          {spec.needs_secret && (
            <label className="field" style={{ marginTop: 10 }}><span>{src.has_secret ? `Replace ${spec.secret_label.toLowerCase()}` : spec.secret_label}</span>
              <input type="password" autoComplete="new-password" value={secret} placeholder={src.has_secret ? "•••••••• (unchanged)" : ""} onChange={(e) => setSecret(e.target.value)} />
            </label>
          )}
          <div className="row" style={{ marginTop: 8 }}>
            <button className="btn sm" disabled={busy} onClick={() => run(async () => {
              await api(`/sources/${src.id}`, { method: "PATCH", body: { config: cfg, ...(secret ? { secret } : {}) } });
              setSecret(""); setSaved(true); onSaved();
            })}>Save connection</button>
            {saved && <span className="tiny">Saved.</span>}
          </div>
        </>
      )}
      {src.connector === "webhook" && (
        <div className="small" style={{ marginTop: 10 }}>
          <b>Push endpoint</b>
          <div className="mono" style={{ wordBreak: "break-all" }}>POST {hook}</div>
          <div className="tiny">Header <span className="mono">X-LeadIntel-Signature: sha256=&lt;HMAC-SHA256 of the raw body with the signing secret&gt;</span>. Body: <span className="mono">{`{"items":[{"ref","text","published_at","url","author_ref"}]}`}</span>, up to 500 items. Items are accepted only while the source is approved.</div>
        </div>
      )}
      {canTest && spec.searchable && (
        <div style={{ marginTop: 12 }}>
          <div className="row">
            <input style={{ flex: 1 }} placeholder="Test phrases, comma-separated (default: your accepted keywords)" value={phrases} onChange={(e) => setPhrases(e.target.value)} />
            <button className="btn sm primary" disabled={busy} onClick={() => run(async () => {
              setTest(await api(`/sources/${src.id}/test`, { body: { phrases: phrases.split(",").map((x) => x.trim()).filter(Boolean) } }));
              onSaved();
            })}>{busy ? "Testing…" : "Test connection"}</button>
          </div>
          <div className="tiny" style={{ marginTop: 4 }}>A dry run: calls the source once and previews up to 5 items. Nothing is stored.</div>
          {test && (test.ok ? (
            <Notice tone="good">
              Connected: {test.fetched} item(s) in the last 7 days, {test.requests} request(s).{test.notes?.length ? ` ${test.notes.join(" ")}` : ""}
              {test.sample.length > 0 && (
                <ul className="small" style={{ margin: "8px 0 0", paddingLeft: 18 }}>
                  {test.sample.map((i: any) => <li key={i.ref}>{i.text} <span className="tiny">{fmtDate(i.published_at)}{i.url && <> · <a href={i.url} target="_blank" rel="noreferrer">open</a></>}</span></li>)}
                </ul>
              )}
            </Notice>
          ) : <Notice tone={test.blocked ? "warn" : "bad"}>{test.error}</Notice>)}
        </div>
      )}
    </div>
  );
}
