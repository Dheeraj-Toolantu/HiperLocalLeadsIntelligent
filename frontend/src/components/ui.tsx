import { useState, type ReactNode } from "react";

export function ScoreBadge({ score, label }: { score: number; label: string }) {
  const cls = label === "Very high" ? "vh" : label === "High" ? "h" : label === "Researching" ? "r" : "l";
  return (
    <span className={`score ${cls}`} title={`${score}/100 ranking estimate — not a purchase probability`}>
      {score}
      <small>{label}</small>
    </span>
  );
}

export function Badge({ children, tone }: { children: ReactNode; tone?: "good" | "warn" | "bad" | "info" }) {
  return <span className={`badge ${tone || ""}`}>{children}</span>;
}

export const confTone = (c?: string | null) => (c === "high" ? "good" : c === "medium" ? "warn" : "bad") as "good" | "warn" | "bad";

export function Conf({ c, prefix }: { c?: string | null; prefix?: string }) {
  if (!c) return <Badge>n/a</Badge>;
  return <Badge tone={confTone(c)}>{prefix ? `${prefix}: ` : ""}{c} confidence</Badge>;
}

export function PinBadge({ pin, status, raw }: { pin?: string | null; status: string; raw?: string | null }) {
  if (status === "validated") return <Badge tone="good">PIN {pin} ✓ validated</Badge>;
  if (status === "unverified") return <Badge tone="warn">PIN {raw} unverified</Badge>;
  if (status === "conflict") return <Badge tone="bad">PIN {raw} conflicts</Badge>;
  return <Badge>PIN unknown</Badge>;
}

export function Stat({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) {
  return (
    <div className="card stat">
      <div className="label">{label}</div>
      <div className="value">{value}</div>
      {hint && <div className="hint">{hint}</div>}
    </div>
  );
}

/** Single-series horizontal bar chart (magnitude by category). Values are direct-labelled; table view available. */
export function Bars({ data, labelWidth = 150, title }: { data: { label: string; count: number }[]; labelWidth?: number; title?: string }) {
  const [table, setTable] = useState(false);
  const max = Math.max(1, ...data.map((d) => d.count));
  return (
    <div>
      <div className="row between" style={{ marginBottom: 8 }}>
        {title ? <h3 style={{ margin: 0 }}>{title}</h3> : <span />}
        <button className="btn sm" onClick={() => setTable(!table)} aria-pressed={table}>
          {table ? "Chart" : "Table"}
        </button>
      </div>
      {table ? (
        <table>
          <thead><tr><th>Category</th><th style={{ textAlign: "right" }}>Count</th></tr></thead>
          <tbody>{data.map((d) => <tr key={d.label}><td>{d.label}</td><td style={{ textAlign: "right" }}>{d.count}</td></tr>)}</tbody>
        </table>
      ) : data.length === 0 ? (
        <div className="empty small">No data yet</div>
      ) : (
        <div className="bars">
          {data.map((d) => (
            <div className="bar-row" key={d.label} style={{ gridTemplateColumns: `${labelWidth}px 1fr 40px` }} title={`${d.label}: ${d.count}`}>
              <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{d.label}</span>
              <div className="bar-track"><div className="bar-fill" style={{ width: `${(d.count / max) * 100}%` }} /></div>
              <span className="v">{d.count}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function Notice({ tone = "info", children }: { tone?: "info" | "warn" | "bad" | "good"; children: ReactNode }) {
  return <div className={`alert ${tone}`}>{children}</div>;
}

export function useAsync() {
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async <T,>(fn: () => Promise<T>): Promise<T | undefined> => {
    setErr(null);
    setBusy(true);
    try {
      return await fn();
    } catch (e: any) {
      setErr(e.message || String(e));
    } finally {
      setBusy(false);
    }
  };
  return { err, setErr, busy, run };
}

export const titleCase = (s: string) => s.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
