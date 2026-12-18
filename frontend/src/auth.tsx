import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { api, getToken, setToken } from "./api";

export type Me = {
  user: { id: number; email: string; name: string; role: string; tenant_id: number | null };
  permissions: string[];
  tenant: { id: number; name: string; slug: string; plan: string } | null;
};

type Ctx = { me: Me | null; loading: boolean; login: (e: string, p: string) => Promise<void>; logout: () => void; can: (p: string) => boolean };
const AuthCtx = createContext<Ctx>(null as unknown as Ctx);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);
  const load = async () => {
    if (!getToken()) {
      setLoading(false);
      return;
    }
    try {
      setMe(await api<Me>("/auth/me"));
    } catch {
      setToken(null);
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => {
    load();
  }, []);
  const login = async (email: string, password: string) => {
    const r = await api<{ access_token: string }>("/auth/login", { body: { email, password } });
    setToken(r.access_token);
    setMe(await api<Me>("/auth/me"));
  };
  const logout = () => {
    setToken(null);
    setMe(null);
  };
  const can = (p: string) => !!me?.permissions.includes(p);
  return <AuthCtx.Provider value={{ me, loading, login, logout, can }}>{children}</AuthCtx.Provider>;
}

export const useAuth = () => useContext(AuthCtx);

export const ROLE_LABELS: Record<string, string> = {
  platform_admin: "Platform administrator",
  account_admin: "Business owner / account admin",
  researcher: "Sales / lead researcher",
  marketing: "Marketing user",
  compliance: "Compliance / support operator",
};
