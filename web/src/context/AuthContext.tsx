import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { api, AuthSession } from '../lib/api';

const STORAGE_KEY = 'ally_auth_session_v2';

interface AuthContextValue {
  session: AuthSession | null;
  token: string | null;
  isAdmin: boolean;
  sessionExpired: boolean;
  clearExpiredFlag: () => void;
  setSession: (s: AuthSession | null) => void;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

function isJwtExpired(token: string): boolean {
  try {
    const parts = token.split('.');
    if (parts.length !== 3) return true;
    const base64 = parts[1].replace(/-/g, '+').replace(/_/g, '/');
    const json = JSON.parse(atob(base64)) as { exp?: number };
    if (typeof json.exp !== 'number') return false;
    return Date.now() >= json.exp * 1000 - 5000;
  } catch {
    return true;
  }
}

function loadInitial(): { session: AuthSession | null; expired: boolean } {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return { session: null, expired: false };
    const parsed = JSON.parse(raw) as AuthSession;
    if (!parsed?.access_token) {
      localStorage.removeItem(STORAGE_KEY);
      return { session: null, expired: false };
    }
    if (isJwtExpired(parsed.access_token)) {
      localStorage.removeItem(STORAGE_KEY);
      return { session: null, expired: true };
    }
    return { session: parsed, expired: false };
  } catch {
    localStorage.removeItem(STORAGE_KEY);
    return { session: null, expired: false };
  }
}

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [initial] = useState(loadInitial);
  const [session, setSessionState] = useState<AuthSession | null>(initial.session);
  const [sessionExpired, setSessionExpired] = useState<boolean>(initial.expired);

  const setSession = useCallback((next: AuthSession | null) => {
    setSessionState(next);
    if (next) {
      setSessionExpired(false);
      localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    } else {
      localStorage.removeItem(STORAGE_KEY);
    }
  }, []);

  const clearExpiredFlag = useCallback(() => setSessionExpired(false), []);

  // Automatically clear stale session & trigger redirect when any API call returns 401
  useEffect(() => {
    const onUnauthorized = () => {
      localStorage.removeItem(STORAGE_KEY);
      setSessionState(null);
      setSessionExpired(true);
    };
    window.addEventListener('ally:unauthorized', onUnauthorized);
    return () => window.removeEventListener('ally:unauthorized', onUnauthorized);
  }, []);

  const logout = useCallback(async () => {
    await api.logout(session?.access_token ?? null);
    setSessionExpired(false);
    setSession(null);
  }, [session, setSession]);

  const isAdmin = useMemo(
    () => Boolean(session?.roles?.some((r) => r === 'hr_admin' || r === 'it_admin')),
    [session],
  );

  const value = useMemo(
    () => ({
      session,
      token: session?.access_token ?? null,
      isAdmin,
      sessionExpired,
      clearExpiredFlag,
      setSession,
      logout,
    }),
    [session, isAdmin, sessionExpired, clearExpiredFlag, setSession, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}
