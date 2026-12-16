import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { onUnauthorized } from "../api/client";
import { aiApi, authApi } from "../api/endpoints";
import type { PublicConfig, User, UserSettings } from "../api/types";
import { aiClient } from "../ai/aiClient";

interface AuthState {
  user: User | null;
  settings: UserSettings | null;
  config: PublicConfig | null;
  loading: boolean;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  setUser: (user: User) => void;
  updateSettings: (patch: Partial<UserSettings>) => Promise<UserSettings>;
  refreshConfig: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

function applyTheme(theme: UserSettings["theme"] | undefined) {
  const prefersDark = window.matchMedia?.("(prefers-color-scheme: dark)").matches;
  const resolved = theme === "system" ? (prefersDark ? "dark" : "light") : theme || "light";
  document.documentElement.setAttribute("data-bs-theme", resolved);
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [settings, setSettings] = useState<UserSettings | null>(null);
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [loading, setLoading] = useState(true);

  const refreshConfig = useCallback(async () => {
    try {
      setConfig(await aiApi.config());
    } catch {
      /* keep previous config */
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    authApi.csrf()
      .then(async (data) => {
        if (cancelled) return;
        if (data.authenticated && data.user && data.settings) {
          setUser(data.user);
          setSettings(data.settings);
          applyTheme(data.settings.theme);
          await refreshConfig();
          aiClient.connect();
        }
      })
      .catch(() => undefined)
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [refreshConfig]);

  useEffect(() => onUnauthorized(() => {
    setUser(null);
    aiClient.disconnect();
  }), []);

  const login = useCallback(async (username: string, password: string) => {
    await authApi.csrf();
    const data = await authApi.login(username, password);
    setUser(data.user);
    setSettings(data.settings);
    applyTheme(data.settings.theme);
    await refreshConfig();
    aiClient.disconnect();
    aiClient.connect();
  }, [refreshConfig]);

  const logout = useCallback(async () => {
    try {
      await authApi.logout();
    } finally {
      aiClient.disconnect();
      setUser(null);
      setSettings(null);
      applyTheme("light");
      await authApi.csrf().catch(() => undefined);
    }
  }, []);

  const updateSettings = useCallback(async (patch: Partial<UserSettings>) => {
    const updated = await authApi.updateSettings(patch);
    setSettings(updated);
    applyTheme(updated.theme);
    return updated;
  }, []);

  const value = useMemo(() => ({ user, settings, config, loading, login, logout, setUser, updateSettings, refreshConfig }),
    [user, settings, config, loading, login, logout, updateSettings, refreshConfig]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
