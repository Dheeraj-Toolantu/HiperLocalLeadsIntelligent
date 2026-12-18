import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api";
import { useAuth } from "../auth";
import { Notice, useAsync } from "../components/ui";

function AuthCard({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="auth">
      <div className="card">
        <div className="tiny" style={{ textTransform: "uppercase", letterSpacing: ".08em" }}>Customer Intent &amp; Hyperlocal Lead Intelligence</div>
        <h1 style={{ margin: "6px 0 14px" }}>{title}</h1>
        {children}
      </div>
    </div>
  );
}

export function LoginPage() {
  const { login } = useAuth();
  const nav = useNavigate();
  const [email, setEmail] = useState("owner@wakadinteriors.example.com");
  const [password, setPassword] = useState("Demo@12345");
  const { err, busy, run } = useAsync();
  return (
    <AuthCard title="Sign in">
      {err && <Notice tone="bad">{err}</Notice>}
      <form onSubmit={(e) => { e.preventDefault(); run(async () => { await login(email, password); nav("/"); }); }}>
        <div className="field"><label htmlFor="em">Work email</label><input id="em" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required /></div>
        <div className="field"><label htmlFor="pw">Password</label><input id="pw" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required /></div>
        <button className="btn primary" style={{ width: "100%", justifyContent: "center" }} disabled={busy}>Sign in</button>
      </form>
      <div className="row between small" style={{ marginTop: 12 }}>
        <Link to="/register">Create a business account</Link>
        <Link to="/forgot">Forgot password?</Link>
      </div>
      <div className="tiny" style={{ marginTop: 14 }}>
        Demo accounts (password Demo@12345): owner@, research@, marketing@, compliance@wakadinteriors.example.com · admin@platform.example.com
      </div>
    </AuthCard>
  );
}

export function RegisterPage() {
  const [f, setF] = useState({ company_name: "", name: "", email: "", password: "", industry: "interior_design" });
  const [done, setDone] = useState<{ message: string; dev_verification_token?: string } | null>(null);
  const { err, busy, run } = useAsync();
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  if (done)
    return (
      <AuthCard title="Verify your email">
        <Notice tone="good">{done.message}</Notice>
        {done.dev_verification_token && (
          <p className="small">Development mode (no mail server): <Link to={`/verify/${done.dev_verification_token}`}>open verification link</Link></p>
        )}
      </AuthCard>
    );
  return (
    <AuthCard title="Create business account">
      {err && <Notice tone="bad">{err}</Notice>}
      <form onSubmit={(e) => { e.preventDefault(); run(async () => setDone(await api("/auth/register", { body: f }))); }}>
        <div className="field"><label>Company name</label><input value={f.company_name} onChange={set("company_name")} required /></div>
        <div className="field"><label>Your name</label><input value={f.name} onChange={set("name")} required /></div>
        <div className="field"><label>Work email</label><input type="email" value={f.email} onChange={set("email")} required /></div>
        <div className="field"><label>Password (8+ characters, letters and digits)</label><input type="password" value={f.password} onChange={set("password")} required minLength={8} /></div>
        <div className="field">
          <label>Industry</label>
          <select value={f.industry} onChange={set("industry")}>
            <option value="interior_design">Interior design / home improvement</option>
            <option value="real_estate">Real estate</option>
            <option value="automotive">Automotive</option>
            <option value="education">Education / coaching</option>
            <option value="travel">Travel</option>
            <option value="b2b">B2B suppliers</option>
          </select>
        </div>
        <button className="btn primary" disabled={busy}>Create account</button>
      </form>
      <p className="small" style={{ marginTop: 12 }}><Link to="/login">Back to sign in</Link></p>
    </AuthCard>
  );
}

export function VerifyPage() {
  const { token } = useParams();
  const [msg, setMsg] = useState<string | null>(null);
  const { err, run } = useAsync();
  useEffect(() => { run(async () => setMsg((await api(`/auth/verify-email/${token}`, { method: "POST" })).message)); }, [token]);
  return (
    <AuthCard title="Email verification">
      {err && <Notice tone="bad">{err}</Notice>}
      {msg && <Notice tone="good">{msg}</Notice>}
      <Link to="/login">Go to sign in</Link>
    </AuthCard>
  );
}

export function ForgotPage() {
  const [email, setEmail] = useState("");
  const [res, setRes] = useState<any>(null);
  const { err, busy, run } = useAsync();
  return (
    <AuthCard title="Reset password">
      {err && <Notice tone="bad">{err}</Notice>}
      {res ? (
        <>
          <Notice tone="good">{res.message}</Notice>
          {res.dev_reset_token && <p className="small">Development mode: <Link to={`/reset/${res.dev_reset_token}`}>open reset link</Link></p>}
        </>
      ) : (
        <form onSubmit={(e) => { e.preventDefault(); run(async () => setRes(await api("/auth/forgot-password", { body: { email } }))); }}>
          <div className="field"><label>Email</label><input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required /></div>
          <button className="btn primary" disabled={busy}>Send reset link</button>
        </form>
      )}
      <p className="small" style={{ marginTop: 12 }}><Link to="/login">Back to sign in</Link></p>
    </AuthCard>
  );
}

export function ResetPage() {
  const { token } = useParams();
  const [pw, setPw] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const { err, busy, run } = useAsync();
  return (
    <AuthCard title="Set a new password">
      {err && <Notice tone="bad">{err}</Notice>}
      {msg ? <Notice tone="good">{msg}</Notice> : (
        <form onSubmit={(e) => { e.preventDefault(); run(async () => setMsg((await api("/auth/reset-password", { body: { token, password: pw } })).message)); }}>
          <div className="field"><label>New password</label><input type="password" value={pw} onChange={(e) => setPw(e.target.value)} minLength={8} required /></div>
          <button className="btn primary" disabled={busy}>Save password</button>
        </form>
      )}
      <p className="small" style={{ marginTop: 12 }}><Link to="/login">Go to sign in</Link></p>
    </AuthCard>
  );
}
