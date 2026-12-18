import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { ROLE_LABELS, useAuth } from "../auth";

export default function Layout() {
  const { me, logout, can } = useAuth();
  const nav = useNavigate();
  if (!me) return null;
  const tenant = !!me.tenant;
  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">Customer Intent &amp; Hyperlocal Lead Intelligence</div>
        <div className="brand-sub">{me.tenant ? me.tenant.name : "Platform console"}</div>
        <nav className="nav">
          {tenant && (
            <>
              <div className="nav-section">Discover</div>
              {can("dashboard.view") && <NavLink to="/dashboard">▦ Dashboard</NavLink>}
              {can("leads.view") && <NavLink to="/leads">☰ Lead inbox</NavLink>}
              {(can("searches.edit") || can("leads.view")) && <NavLink to="/searches">⌕ Saved searches</NavLink>}
              {can("dashboard.view") && <NavLink to="/map">◎ Demand map</NavLink>}
              {can("leads.view") && <NavLink to="/tenders">▤ Open tenders</NavLink>}
              <div className="nav-section">Configure</div>
              <NavLink to="/profile">◧ Business profile</NavLink>
              <NavLink to="/keywords">✎ Keyword assistant</NavLink>
              {can("sources.view") && <NavLink to="/sources">⛁ Sources &amp; health</NavLink>}
              {can("dashboard.view") && <NavLink to="/tuning">↻ Feedback &amp; tuning</NavLink>}
              {(can("compliance.view") || can("suppression.view")) && (
                <>
                  <div className="nav-section">Governance</div>
                  <NavLink to="/compliance">⚖ Compliance</NavLink>
                </>
              )}
              <NavLink to="/settings">⚙ Team &amp; plan</NavLink>
            </>
          )}
          {can("platform.manage") && (
            <>
              <div className="nav-section">Platform</div>
              <NavLink to="/admin">⌘ Admin console</NavLink>
              <NavLink to="/sources">⛁ Source registry</NavLink>
              <NavLink to="/audit">≡ Audit log</NavLink>
            </>
          )}
        </nav>
        <div className="sidebar-foot">
          <div style={{ color: "#fff" }}>{me.user.name}</div>
          <div style={{ color: "#8fa0b8", fontSize: 11 }}>{ROLE_LABELS[me.user.role]}</div>
          <button className="btn sm" style={{ marginTop: 8 }} onClick={() => { logout(); nav("/login"); }}>
            Sign out
          </button>
        </div>
      </aside>
      <main className="main">
        <Outlet />
      </main>
    </div>
  );
}
