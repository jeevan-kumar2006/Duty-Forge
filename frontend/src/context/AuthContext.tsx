import React, { createContext, useContext, useState, useCallback, useEffect } from 'react';
import type { AuthUser, Role } from '../types/api';
import { api, saveTokens, clearTokens, onOfflineChange, setDemoMode } from '../api/client';

export type WorkspaceKey = 'station' | 'command' | 'district' | 'me' | 'board';

const ROLE_WORKSPACES: Record<Role, WorkspaceKey[]> = {
  SP: ['district', 'board'],
  DYSP: ['district', 'board'],
  DCRB: ['district', 'board'],
  SYSADMIN: ['district', 'board'],
  SHO: ['command', 'station', 'board', 'me'],
  ACTING_PSI: ['command', 'station', 'board', 'me'],
  SW: ['station', 'board', 'me'],
  ASW: ['station', 'board', 'me'],
  PERSONNEL: ['me'],
};

export function allowedWorkspacesForRole(role: Role, user?: AuthUser | null): WorkspaceKey[] {
  const base = [...(ROLE_WORKSPACES[role] ?? ['me'])];
  // ACTING_PSI without an active delegation grant only keeps station view + personal duty
  if (role === 'ACTING_PSI' && user) {
    const expired = user.acting_until ? new Date(user.acting_until).getTime() < Date.now() : false;
    const hasGrant = Boolean(user.acting_for || (user.acting_station_ids && user.acting_station_ids.length > 0)) && !expired;
    if (!hasGrant) {
      return base.filter((w) => w !== 'command');
    }
  }
  // Keep My Duty personal self-service available when a personnel_id is linked (or for PERSONNEL)
  if (user && role !== 'PERSONNEL' && !user.personnel_id) {
    return base.filter((w) => w !== 'me');
  }
  return base;
}

export function defaultWorkspaceForRole(role: Role, user?: AuthUser | null): WorkspaceKey {
  if (role === 'ACTING_PSI') {
    const allowed = allowedWorkspacesForRole(role, user);
    return allowed.includes('command') ? 'command' : 'me';
  }
  switch (role) {
    case 'SW':
    case 'ASW':
      return 'station';
    case 'SHO':
      return 'command';
    case 'SP':
    case 'DYSP':
    case 'DCRB':
    case 'SYSADMIN':
      return 'district';
    case 'PERSONNEL':
    default:
      return 'me';
  }
}

export function hasCapability(user: AuthUser | null | undefined, cap: string): boolean {
  if (!user) return false;
  if (Array.isArray(user.capabilities) && user.capabilities.length > 0) {
    return user.capabilities.includes(cap);
  }
  // Fallback capability check for offline demo sessions
  if (user.role === 'SHO') return true;
  if (user.role === 'ACTING_PSI') return Boolean(user.acting_for);
  if (user.role === 'SP') return ['district:command', 'district:read', 'incidents:dispatch', 'reports:export', 'analytics:read', 'audit:read', 'roster:approve', 'roster:publish', 'leave:decide'].includes(cap);
  if (user.role === 'DYSP') return ['subdivision:ops', 'district:read', 'incidents:dispatch', 'reports:export', 'analytics:read', 'leave:decide'].includes(cap);
  if (user.role === 'DCRB') return ['analytics:read', 'district:read', 'reports:export', 'audit:read'].includes(cap);
  if (user.role === 'SYSADMIN') return ['sysadmin:manage', 'district:read', 'reports:export', 'audit:read', 'rules:write'].includes(cap);
  if (user.role === 'SW') return ['station:admin', 'attendance:write', 'requirements:write', 'roster:draft', 'roster:submit', 'self:duty'].includes(cap);
  if (user.role === 'ASW') return ['assigned:tasks', 'attendance:write', 'records:assist', 'self:duty'].includes(cap);
  return cap === 'self:duty';
}

interface AuthContextValue {
  user: AuthUser | null;
  offlineDemo: boolean;
  setOfflineDemoMode: (val: boolean) => void;
  login: (username: string, password: string) => Promise<AuthUser>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<AuthUser | null>(() => {
    try {
      const saved = localStorage.getItem('df_user');
      return saved ? (JSON.parse(saved) as AuthUser) : null;
    } catch {
      return null;
    }
  });
  const [offlineDemo, setOfflineDemo] = useState(false);

  useEffect(() => onOfflineChange(setOfflineDemo), []);

  useEffect(() => {
    const onExpired = () => {
      clearTokens();
      setUser(null);
    };
    window.addEventListener('df:auth-expired', onExpired);
    return () => window.removeEventListener('df:auth-expired', onExpired);
  }, []);

  const setOfflineDemoMode = useCallback((val: boolean) => {
    clearTokens();
    setUser(null);
    setDemoMode(val);
  }, []);

  const login = useCallback(async (username: string, password: string) => {
    clearTokens();
    const res = await api.login(username, password);
    saveTokens(res.access_token, res.refresh_token);
    localStorage.setItem('df_user', JSON.stringify(res.user));
    setUser(res.user);
    return res.user;
  }, []);

  const logout = useCallback(async () => {
    const token = localStorage.getItem('df_access_token');
    // Immediately clear local session and return to login screen so Sign Out never hangs on network/backend errors
    clearTokens();
    setUser(null);
    await api.logout(token);
  }, []);

  return (
    <AuthContext.Provider value={{ user, offlineDemo, setOfflineDemoMode, login, logout }}>
      {children}
    </AuthContext.Provider>
  );
};

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used within AuthProvider');
  return ctx;
}
