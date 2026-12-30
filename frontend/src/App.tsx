import React, { lazy, Suspense, useRef, useEffect, useState, useCallback } from 'react';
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
  const { user, offlineDemo } = useAuth();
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
  const [smsLiveArmed, setSmsLiveArmed] = useState(false);
  const [smsToast, setSmsToast] = useState<string | null>(null);
  const canArmSms = Boolean(
    !offlineDemo && user && ['SYSADMIN', 'SP', 'DYSP', 'SHO', 'ACTING_PSI', 'SW'].includes(user.role),
  );

  useEffect(() => {
    if (user) {
      const allowed = allowedWorkspacesForRole(user.role, user);
      setWorkspace((prev) => (allowed.includes(prev) ? prev : defaultWorkspaceForRole(user.role, user)));
      if (user.station_id) setStationId(user.station_id);
    }
  }, [user]);

  const inboxRequest = useRef(0);
  const [inboxError, setInboxError] = useState('');
  const refreshInbox = useCallback(async () => {
    const current = ++inboxRequest.current;
    try {
      const rows = await api.getNotifications();
      if (current === inboxRequest.current) {
        setNotifications(rows);
        setInboxError('');
      }
    } catch {
      if (current === inboxRequest.current) setInboxError('Could not refresh notifications.');
    }
  }, []);

  useEffect(() => {
    void refreshInbox();
    window.addEventListener('df:refresh', refreshInbox);
    window.addEventListener('focus', refreshInbox);
    return () => {
      window.removeEventListener('df:refresh', refreshInbox);
      window.removeEventListener('focus', refreshInbox);
    };
  }, [refreshInbox]);

  const loadMeta = useCallback(async () => {
    const st = await api.getStations().catch(() => []);
    setStations(st);
    if (st.length > 0) {
      setStationId((prev) => (st.some((s) => s.id === prev) ? prev : st[0].id));
    }
  }, []);

  useEffect(() => {
    if (user) void loadMeta();
  }, [user, loadMeta]);

  useEffect(() => {
    if (!canArmSms) {
      setSmsLiveArmed(false);
      return;
    }
    let alive = true;
    api
      .getSmsMode()
      .then((res) => {
        if (alive) setSmsLiveArmed(Boolean(res.enabled));
      })
      .catch(() => {
        if (alive) setSmsLiveArmed(false);
      });
    return () => {
      alive = false;
    };
  }, [canArmSms, user?.id]);

  useEffect(() => {
    if (!canArmSms) return;
    let toastTimer: number | undefined;
    const onKeyDown = (e: KeyboardEvent) => {
      if (!e.shiftKey || (e.code !== 'Digit1' && e.code !== 'Digit0')) return;
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === 'INPUT' ||
          target.tagName === 'TEXTAREA' ||
          target.tagName === 'SELECT' ||
          target.isContentEditable)
      ) {
        return;
      }
      e.preventDefault();
      const enable = e.code === 'Digit1';
      void api
        .setSmsMode(enable)
        .then((res) => {
          const armed = Boolean(res.enabled);
          setSmsLiveArmed(armed);
          const msg = armed ? 'SMS Live Mode ON (Shift+0 to stop)' : 'SMS Live Mode OFF';
          setSmsToast(msg);
          if (toastTimer) window.clearTimeout(toastTimer);
          toastTimer = window.setTimeout(() => setSmsToast(null), 3500);
        })
        .catch((err) => {
          const detail = err instanceof Error && err.message ? err.message : 'Unable to toggle SMS Live Mode';
          setSmsToast(`SMS toggle failed: ${detail}`);
          if (toastTimer) window.clearTimeout(toastTimer);
          toastTimer = window.setTimeout(() => setSmsToast(null), 4000);
        });
    };
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      if (toastTimer) window.clearTimeout(toastTimer);
    };
  }, [canArmSms]);

  useEffect(() => {
    if (!user || workspace !== 'board') return;
    const loadBoard = () => {
      api.getStationBoard(stationId, boardDate).then(setSharedBoard);
    };
    loadBoard();
    window.addEventListener('df:refresh', loadBoard);
    return () => window.removeEventListener('df:refresh', loadBoard);
  }, [user, workspace, stationId, boardDate]);

  const { status: sseStatus, lastSyncedAt } = useSSE(Boolean(user), (event) => {
    if (event.topic === 'notification.created') { void refreshInbox(); return; }
    window.dispatchEvent(new Event('df:refresh'));
    if (workspace === 'board') {
      api.getStationBoard(stationId, boardDate).then(setSharedBoard);
    }
  });

  // Polling fallback ONLY when SSE is offline
  useEffect(() => {
    if (!user || sseStatus !== 'offline') return;
    const timer = window.setInterval(() => {
      if (!document.hidden) {
        window.dispatchEvent(new Event('df:refresh'));
      }
    }, 30000);
    return () => clearInterval(timer);
  }, [user, sseStatus]);

  const handleMarkRead = async (id: string) => {
    try {
      await api.markNotificationRead(id);
    } catch {
      setInboxError('Could not mark notification as read. Please try again.');
      return;
    }
    setInboxError('');
    setNotifications((prev) => prev.map((n) => (n.id === id ? { ...n, read: true } : n)));
    void refreshInbox();
  };

  const inbox = [...notifications].sort((a,b) => Number(a.read)-Number(b.read) || Number(!!b.important)-Number(!!a.important));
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
        notifications={inbox}
        onMarkRead={handleMarkRead}
        syncStatus={sseStatus}
        lastSyncedAt={lastSyncedAt}
        smsLiveArmed={smsLiveArmed}
        onSmsChange={canArmSms ? setSmsLiveArmed : undefined}
      >
        {inboxError && <p role="alert" className="text-sm text-rose-800">{inboxError} <button className="underline" onClick={refreshInbox}>Refresh inbox</button></p>}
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
      {smsToast && (
        <div
          role="status"
          className="no-print fixed bottom-4 right-4 z-[70] rounded-lg border border-navy-800 bg-navy-900 px-3.5 py-2 text-xs font-semibold text-white shadow-xl"
        >
          {smsToast}
        </div>
      )}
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
