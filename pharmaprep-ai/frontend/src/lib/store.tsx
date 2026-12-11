import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { api, getToken, setToken } from './api';
import type { PublicConfig, Subscription, Toast, User } from './types';

interface AppContextValue {
  user: User | null;
  subscription: Subscription | null;
  config: PublicConfig | null;
  loading: boolean;
  toasts: Toast[];
  notify: (message: string, kind?: Toast['kind']) => void;
  dismiss: (id: string) => void;
  refresh: () => Promise<void>;
  login: (email: string, password: string) => Promise<void>;
  register: (payload: Record<string, string>) => Promise<void>;
  logout: () => Promise<void>;
}

const AppContext = createContext<AppContextValue>(null as any);
export const useApp = () => useContext(AppContext);

export function AppProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [subscription, setSubscription] = useState<Subscription | null>(null);
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [loading, setLoading] = useState(true);
  const [toasts, setToasts] = useState<Toast[]>([]);

  const notify = useCallback((message: string, kind: Toast['kind'] = 'info') => {
    const id = Math.random().toString(36).slice(2);
    setToasts((prev) => [...prev, { id, message, kind }]);
    setTimeout(() => setToasts((prev) => prev.filter((t) => t.id !== id)), 4200);
  }, []);
  const dismiss = useCallback((id: string) => setToasts((prev) => prev.filter((t) => t.id !== id)), []);

  const refresh = useCallback(async () => {
    try {
      const publicConfig = await api<PublicConfig>('/api/config/public');
      setConfig(publicConfig);
      if (getToken()) {
        try {
          const me = await api<{ user: User; subscription: Subscription | null }>('/api/auth/me');
          setUser(me.user);
          setSubscription(me.subscription);
        } catch {
          setToken(null);
          setUser(null);
          setSubscription(null);
        }
      }
    } catch {
      // Offline: keep whatever state we already have.
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  const login = useCallback(async (email: string, password: string) => {
    const data = await api<{ token: string; user: User }>('/api/auth/login', {
      method: 'POST', body: { email, password },
    });
    setToken(data.token);
    setUser(data.user);
    await refresh();
  }, [refresh]);

  const register = useCallback(async (payload: Record<string, string>) => {
    const data = await api<{ token: string; user: User }>('/api/auth/register', {
      method: 'POST', body: payload,
    });
    setToken(data.token);
    setUser(data.user);
    await refresh();
  }, [refresh]);

  const logout = useCallback(async () => {
    try { await api('/api/auth/logout', { method: 'POST' }); } catch { /* ignore */ }
    setToken(null);
    setUser(null);
    setSubscription(null);
  }, []);

  return (
    <AppContext.Provider value={{ user, subscription, config, loading, toasts, notify, dismiss,
                                  refresh, login, register, logout }}>
      {children}
    </AppContext.Provider>
  );
}
