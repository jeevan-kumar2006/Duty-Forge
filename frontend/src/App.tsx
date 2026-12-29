import React, { useEffect, useState, useCallback } from 'react';
import {
  AuthProvider,
  useAuth,
  allowedWorkspacesForRole,
  defaultWorkspaceForRole,
  type WorkspaceKey,
} from './context/AuthContext';
import { I18nProvider } from './i18n';
import { api } from './api/client';
import { useSSE } from './hooks/useSSE';
import type { Station, StationBoard, NotificationItem } from './types/api';
import { LoginPage } from './pages/LoginPage';
import { AppShell } from './components/AppShell';
import { StationWorkspace } from './workspaces/station/StationWorkspace';
import { CommandWorkspace } from './workspaces/command/CommandWorkspace';
import { DistrictWorkspace } from './workspaces/district/DistrictWorkspace';
import { MyDutyWorkspace } from './workspaces/me/MyDutyWorkspace';
import { BalabalaBoard } from './board/BalabalaBoard';

const AuthenticatedApp: React.FC = () => {
  const { user } = useAuth();
  const [workspace, setWorkspace] = useState<WorkspaceKey>(() =>
    user ? defaultWorkspaceForRole(user.role, user) : 'me',
  );
  const [stations, setStations] = useState<Station[]>([]);
  const [stationId, setStationId] = useState<number>(user?.station_id ?? 1);
  const [boardDate, setBoardDate] = useState(() =>
    new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' }),
  );
  const [sharedBoard, setSharedBoard] = useState<StationBoard | null>(null);
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);

  useEffect(() => {
    if (user) {
      const allowed = allowedWorkspacesForRole(user.role, user);
      setWorkspace((prev) => (allowed.includes(prev) ? prev : defaultWorkspaceForRole(user.role, user)));
      if (user.station_id) setStationId(user.station_id);
    }
  }, [user]);

  const loadMeta = useCallback(async () => {
    const [st, nt] = await Promise.all([
      api.getStations().catch(() => []),
      api.getNotifications().catch(() => []),
    ]);
    setStations(st);
    setNotifications(nt);
    if (st.length > 0 && !st.some((s) => s.id === stationId)) {
      setStationId(st[0].id);
    }
  }, [stationId]);

  useEffect(() => {
    if (user) loadMeta();
  }, [user, loadMeta]);

  useEffect(() => {
    if (user && workspace === 'board') {
      api.getStationBoard(stationId, boardDate).then(setSharedBoard);
    }
  }, [user, workspace, stationId, boardDate]);

  useEffect(() => {
    if (!user) return;
    const timer = window.setInterval(() => {
      if (!document.hidden) api.getNotifications().then(setNotifications);
    }, 30000);
    return () => clearInterval(timer);
  }, [user]);

  useSSE(Boolean(user), () => {
    window.dispatchEvent(new Event('df:refresh'));
    api.getNotifications().then(setNotifications);
    if (workspace === 'board') {
      api.getStationBoard(stationId, boardDate).then(setSharedBoard);
    }
  });

  const handleMarkRead = async (id: string) => {
    await api.markNotificationRead(id);
    setNotifications((prev) => prev.map((n) => (n.id === id ? { ...n, read: true } : n)));
  };

  if (!user) return <LoginPage />;

  const allowed = allowedWorkspacesForRole(user.role, user);
  const activeWorkspace = allowed.includes(workspace) ? workspace : defaultWorkspaceForRole(user.role, user);

  return (
    <AppShell
      activeWorkspace={activeWorkspace}
      onSelectWorkspace={(w) => {
        if (allowed.includes(w)) setWorkspace(w);
      }}
      stations={stations}
      stationId={stationId}
      onStationChange={setStationId}
      notifications={notifications}
      onMarkRead={handleMarkRead}
    >
      {activeWorkspace === 'station' && <StationWorkspace stationId={stationId} />}
      {activeWorkspace === 'command' && (
        <CommandWorkspace
          stationId={stationId}
          stations={stations}
          onOpenBoard={() => setWorkspace('board')}
        />
      )}
      {activeWorkspace === 'district' && <DistrictWorkspace />}
      {activeWorkspace === 'me' && <MyDutyWorkspace />}
      {activeWorkspace === 'board' && sharedBoard && (
        <BalabalaBoard board={sharedBoard} onDateChange={setBoardDate} />
      )}
    </AppShell>
  );
};

const AppRoot: React.FC = () => {
  const { user } = useAuth();
  if (!user) return <LoginPage />;
  return <AuthenticatedApp key={user.id} />;
};

export const App: React.FC = () => (
  <I18nProvider>
    <AuthProvider>
      <AppRoot />
    </AuthProvider>
  </I18nProvider>
);

export default App;
