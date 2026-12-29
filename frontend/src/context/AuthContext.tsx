import React, { createContext, useContext, useState, useCallback, useEffect } from 'react';
import type { AuthUser, Role } from '../types/api';
import { api, saveTokens, clearTokens, onOfflineChange } from '../api/client';

export type WorkspaceKey = 'station' | 'command' | 'district' | 'me' | 'board';

export function allowedWorkspacesForRole(role: Role): WorkspaceKey[] {
  switch (role) {
    case 'SP':
    case 'DYSP':
    case 'DCRB':
    case 'SYSADMIN':
      return ['district', 'board'];
    case 'SHO':
      return ['command', 'station', 'board'];
    case 'ACTING_PSI':
      return ['station', 'me', 'board'];
    case 'SW':
    case 'ASW':
      return ['station', 'board'];
    case 'PERSONNEL':
    default:
      return ['me'];
  }
}

export function defaultWorkspaceForRole(role: Role): WorkspaceKey {
  switch (role) {
    case 'SW':
    case 'ASW':
    case 'ACTING_PSI':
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

interface AuthContextValue {
  user: AuthUser | null;
  offlineDemo: boolean;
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

  const login = useCallback(async (username: string, password: string) => {
    const res = await api.login(username, password);
    saveTokens(res.access_token, res.refresh_token);
    localStorage.setItem('df_user', JSON.stringify(res.user));
    setUser(res.user);
    return res.user;
  }, []);

  const logout = useCallback(async () => {
    await api.logout();
    clearTokens();
    setUser(null);
  }, []);

  return (
    <AuthContext.Provider value={{ user, offlineDemo, login, logout }}>
      {children}
    </AuthContext.Provider>
  );
};

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used within AuthProvider');
  return ctx;
}
