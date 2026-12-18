import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { Notice } from "../components/ui";

const W = 900, H = 640, PAD = 40;

export default function MapPage() {
  const nav = useNavigate();
  const [geo, setGeo] = useState<any>(null);
  const [city, setCity] = useState("Pune");
  const [center, setCenter] = useState("Wakad");
  const [radius, setRadius] = useState(10);
  const [minScore, setMinScore] = useState(0);
  const [data, setData] = useState<any>(null);
  const [hover, setHover] = useState<any>(null);
  const [table, setTable] = useState(false);
  useEffect(() => { api("/reference/geography").then(setGeo); }, []);
  useEffect(() => { api("/leads/map", { params: { city, min_score: minScore || undefined } }).then(setData); }, [city, minScore]);

  const refs = useMemo(() => (geo?.hierarchy?.[0]?.states?.[0]?.cities || []).find((c: any) => c.city === city)?.localities || [], [geo, city]);
  const bbox = useMemo(() => {
    const lats = refs.map((r: any) => r.lat), lngs = refs.map((r: any) => r.lng);
    return { minLat: Math.min(...lats) - 0.02, maxLat: Math.max(...lats) + 0.02, minLng: Math.min(...lngs) - 0.02, maxLng: Math.max(...lngs) + 0.02 };
  }, [refs]);
  if (!geo || !data) return <div className="empty">Loading map…</div>;
  const kmLat = 111, kmLng = 111 * Math.cos((((bbox.minLat + bbox.maxLat) / 2) * Math.PI) / 180);
  const spanX = (bbox.maxLng - bbox.minLng) * kmLng, spanY = (bbox.maxLat - bbox.minLat) * kmLat;
  const scale = Math.min((W - 2 * PAD) / spanX, (H - 2 * PAD) / spanY); // px per km
  const x = (lng: number) => PAD + (lng - bbox.minLng) * kmLng * scale;
  const y = (lat: number) => H - PAD - (lat - bbox.minLat) * kmLat * scale;
  const pts = data.points.filter((p: any) => p.city === city);
  const maxCount = Math.max(1, ...pts.map((p: any) => p.count));
  const c = refs.find((r: any) => r.locality === center);
  const dist = (p: any) => (c ? Math.hypot((p.lng - c.lng) * kmLng, (p.lat - c.lat) * kmLat) : 0);
  const inRadius = pts.filter((p: any) => !c || dist(p) <= radius);
  const shade = (s: number) => (s >= 60 ? "#1a5fb4" : s >= 40 ? "#4f8fdc" : "#9cc0ee");

  return (
    <>
      <div className="page-head">
        <div><h1>Hyperlocal demand map</h1><div className="muted">Leads plotted at validated locality centroids only — city-level and ambiguous locations are never placed on the map.</div></div>
        <div className="row">
          <select value={city} onChange={(e) => { setCity(e.target.value); setCenter(""); }} style={{ width: 120 }}>{geo.hierarchy[0].states[0].cities.map((c: any) => <option key={c.city}>{c.city}</option>)}</select>
          <select value={center} onChange={(e) => setCenter(e.target.value)} style={{ width: 180 }}><option value="">No radius centre</option>{refs.map((r: any) => <option key={r.locality}>{r.locality}</option>)}</select>
          <select value={radius} onChange={(e) => setRadius(+e.target.value)} style={{ width: 100 }} disabled={!center}><option value={5}>5 km</option><option value={10}>10 km</option><option value={20}>20 km</option></select>
          <select value={minScore} onChange={(e) => setMinScore(+e.target.value)} style={{ width: 150 }}><option value={0}>All scores</option><option value={40}>Score 40+</option><option value={60}>Score 60+</option></select>
          <button className="btn" onClick={() => setTable(!table)}>{table ? "Map view" : "Table view"}</button>
        </div>
      </div>
      <div className="grid" style={{ gridTemplateColumns: "minmax(0,1fr) 300px" }}>
        <div className="card" style={{ position: "relative" }}>
          {table ? (
            <table><thead><tr><th>Locality</th><th>Leads</th><th>High intent (60+)</th><th>Avg score</th>{c && <th>Distance</th>}</tr></thead>
              <tbody>{pts.map((p: any) => <tr key={p.locality}><td>{p.locality}</td><td>{p.count}</td><td>{p.high}</td><td>{p.avg_score}</td>{c && <td>{dist(p).toFixed(1)} km</td>}</tr>)}</tbody></table>
          ) : (
            <svg viewBox={`0 0 ${W} ${H}`} className="map-svg" role="img" aria-label="Demand by locality">
              {c && <circle cx={x(c.lng)} cy={y(c.lat)} r={radius * scale} fill="#257de0" fillOpacity={0.06} stroke="#257de0" strokeDasharray="6 5" strokeWidth={1.5} />}
              {refs.map((r: any) => (
                <g key={r.locality}>
                  <circle cx={x(r.lng)} cy={y(r.lat)} r={3} fill="#c4cad3" />
                  <text x={x(r.lng) + 6} y={y(r.lat) + 4} fontSize={11} fill="#8a919c">{r.locality}</text>
                </g>
              ))}
              {pts.map((p: any) => {
                const r = 8 + 18 * Math.sqrt(p.count / maxCount);
                const dim = c && dist(p) > radius;
                return (
                  <g key={p.locality} style={{ cursor: "pointer" }} opacity={dim ? 0.3 : 1}
                    onMouseEnter={() => setHover({ ...p, px: x(p.lng), py: y(p.lat) - r })} onMouseLeave={() => setHover(null)}
                    onClick={() => nav(`/leads?city=${city}`)}>
                    <circle cx={x(p.lng)} cy={y(p.lat)} r={r + 8} fill="transparent" />
                    <circle cx={x(p.lng)} cy={y(p.lat)} r={r} fill={shade(p.avg_score)} fillOpacity={0.85} stroke="#fff" strokeWidth={2} />
                    <text x={x(p.lng)} y={y(p.lat) + 4} textAnchor="middle" fontSize={12} fontWeight={700} fill="#fff">{p.count}</text>
                  </g>
                );
              })}
              {c && <circle cx={x(c.lng)} cy={y(c.lat)} r={4} fill="#191919" />}
              <g transform={`translate(${PAD},${H - 14})`}>
                <line x1={0} x2={5 * scale} y1={0} y2={0} stroke="#5c6370" strokeWidth={2} />
                <text x={5 * scale + 6} y={4} fontSize={11} fill="#5c6370">5 km</text>
              </g>
            </svg>
          )}
          {hover && !table && (
            <div className="tooltip" style={{ left: `${(hover.px / W) * 100}%`, top: `calc(${(hover.py / H) * 100}% + 16px)` }}>
              <b>{hover.locality}</b> · {hover.count} leads · {hover.high} high intent · avg {hover.avg_score}
            </div>
          )}
        </div>
        <div className="card">
          <h2>{c ? `Within ${radius} km of ${center}` : "All localities"}</h2>
          <div className="stat"><div className="value">{inRadius.reduce((a: number, p: any) => a + p.count, 0)}</div><div className="label">leads with validated locality</div></div>
          <div className="small" style={{ margin: "10px 0" }}>
            <div><span className="legend-dot" style={{ background: "#1a5fb4" }} />Avg score 60+</div>
            <div><span className="legend-dot" style={{ background: "#4f8fdc" }} />Avg score 40–59</div>
            <div><span className="legend-dot" style={{ background: "#9cc0ee" }} />Avg score &lt; 40</div>
            <div className="tiny" style={{ marginTop: 4 }}>Circle size = lead count.</div>
          </div>
          <Notice tone="warn">{data.city_only} lead(s) have city-level location only and {data.unlocated} are unlocated or ambiguous — they are excluded from radius views rather than guessed.</Notice>
          <table><tbody>{inRadius.slice(0, 12).map((p: any) => <tr key={p.locality}><td>{p.locality}</td><td style={{ textAlign: "right" }}>{p.count}</td>{c && <td className="tiny" style={{ textAlign: "right" }}>{dist(p).toFixed(1)} km</td>}</tr>)}</tbody></table>
          <div className="tiny" style={{ marginTop: 8 }}>Reference: {geo.dataset} ({geo.version}). Distances use locality centroids.</div>
        </div>
      </div>
    </>
  );
}
