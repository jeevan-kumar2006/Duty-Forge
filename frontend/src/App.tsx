import React, { lazy, Suspense, useEffect, useState, useCallback } from 'react';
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
import { EntityInspectorProvider } from './context/EntityInspectorContext';
import { EntityDetailDrawer } from './components/EntityDetailDrawer';

const StationWorkspace = lazy(() =>
  import('./workspaces/station/StationWorkspace').then((m) => ({ default: m.StationWorkspace })),
);
const CommandWorkspace = lazy(() =>
  import('./workspaces/command/CommandWorkspace').then((m) => ({ default: m.CommandWorkspace })),
);
const DistrictWorkspace = lazy(() =>
  import('./workspaces/district/DistrictWorkspace').then((m) => ({ default: m.DistrictWorkspace })),
);
const MyDutyWorkspace = lazy(() =>
  import('./workspaces/me/MyDutyWorkspace').then((m) => ({ default: m.MyDutyWorkspace })),
);
const BalabalaBoard = lazy(() =>
  import('./board/BalabalaBoard').then((m) => ({ default: m.BalabalaBoard })),
);

const WorkspaceFallback: React.FC = () => (
  <div role="status" className="p-6 text-sm text-slate-600">
    Loading workspace…
  </div>
);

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
    if (st.length > 0) {
      setStationId((prev) => (st.some((s) => s.id === prev) ? prev : st[0].id));
    }
  }, []);

  useEffect(() => {
    if (user) void loadMeta();
  }, [user, loadMeta]);

  useEffect(() => {
    if (user && workspace === 'board') {
      api.getStationBoard(stationId, boardDate).then(setSharedBoard);
    }
  }, [user, workspace, stationId, boardDate]);

  const { status: sseStatus, lastSyncedAt } = useSSE(Boolean(user), () => {
    window.dispatchEvent(new Event('df:refresh'));
    api.getNotifications().then(setNotifications);
    if (workspace === 'board') {
      api.getStationBoard(stationId, boardDate).then(setSharedBoard);
    }
  });

  // Polling fallback ONLY when SSE is offline
  useEffect(() => {
    if (!user || sseStatus !== 'offline') return;
    const timer = window.setInterval(() => {
      if (!document.hidden) {
        api.getNotifications().then(setNotifications);
        window.dispatchEvent(new Event('df:refresh'));
      }
    }, 30000);
    return () => clearInterval(timer);
  }, [user, sseStatus]);

  const handleMarkRead = async (id: string) => {
    await api.markNotificationRead(id);
    setNotifications((prev) => prev.map((n) => (n.id === id ? { ...n, read: true } : n)));
  };

  if (!user) return <LoginPage />;

  const allowed = allowedWorkspacesForRole(user.role, user);
  const activeWorkspace = allowed.includes(workspace) ? workspace : defaultWorkspaceForRole(user.role, user);

  const handleOpenStationBoard = useCallback(
    (targetStationId: number) => {
      setStationId(targetStationId);
      if (allowed.includes('board')) {
        setWorkspace('board');
      }
    },
    [allowed],
  );

  return (
    <EntityInspectorProvider stations={stations} onOpenStationBoard={handleOpenStationBoard}>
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
        syncStatus={sseStatus}
        lastSyncedAt={lastSyncedAt}
      >
        <Suspense fallback={<WorkspaceFallback />}>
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
        </Suspense>
      </AppShell>
      <EntityDetailDrawer />
    </EntityInspectorProvider>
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
