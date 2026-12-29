import React, { useEffect, useState, useCallback } from 'react';
import { AuthProvider, useAuth, defaultWorkspaceForRole, type WorkspaceKey } from './context/AuthContext';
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
    user ? defaultWorkspaceForRole(user.role) : 'command',
  );
  const [stations, setStations] = useState<Station[]>([]);
  const [stationId, setStationId] = useState<number>(user?.station_id ?? 1);
  const [boardDate, setBoardDate] = useState('2026-07-28');
  const [sharedBoard, setSharedBoard] = useState<StationBoard | null>(null);
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [dominoAutoOpen, setDominoAutoOpen] = useState(false);

  useEffect(() => {
    if (user) {
      setWorkspace(defaultWorkspaceForRole(user.role));
      if (user.station_id) setStationId(user.station_id);
    }
  }, [user]);

  const loadMeta = useCallback(async () => {
    const [st, nt] = await Promise.all([api.getStations(), api.getNotifications()]);
    setStations(st);
    setNotifications(nt);
  }, []);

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
  const sseStatus = useSSE(Boolean(user), () => {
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

  return (
    <AppShell
      activeWorkspace={workspace}
      onSelectWorkspace={setWorkspace}
      stations={stations}
      stationId={stationId}
      onStationChange={setStationId}
      sseStatus={sseStatus}
      notifications={notifications}
      onMarkRead={handleMarkRead}
    >
      {workspace === 'station' && (
        <StationWorkspace
          stationId={stationId}
          onTriggerDomino={() => {
            setDominoAutoOpen(true);
            setWorkspace('command');
          }}
        />
      )}
      {workspace === 'command' && (
        <CommandWorkspace
          stationId={stationId}
          stations={stations}
          onOpenBoard={() => setWorkspace('board')}
          dominoAutoOpen={dominoAutoOpen}
          onDominoHandled={() => setDominoAutoOpen(false)}
        />
      )}
      {workspace === 'district' && <DistrictWorkspace />}
      {workspace === 'me' && <MyDutyWorkspace />}
      {workspace === 'board' && sharedBoard && (
        <BalabalaBoard
          board={sharedBoard}
          onDateChange={setBoardDate}
          onResolveDriftClick={() => setWorkspace('station')}
        />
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
