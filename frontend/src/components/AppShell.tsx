import React, { useEffect, useRef, useState } from 'react';
import {
  Bell,
  Building2,
  ClipboardList,
  Globe,
  LayoutDashboard,
  LogOut,
  Menu,
  Shield,
  UserCheck,
  X,
  AlertCircle,
  Radio,
} from 'lucide-react';
import type { NotificationItem, Station } from '../types/api';
import { ComposeNotice, ImportantNotice } from './Notices';
import type { SSEStatus } from '../hooks/useSSE';
import { useAuth, allowedWorkspacesForRole, type WorkspaceKey } from '../context/AuthContext';
import { useI18n } from '../i18n';
import { Badge } from './ui';

interface AppShellProps {
  activeWorkspace: WorkspaceKey;
  onSelectWorkspace: (w: WorkspaceKey) => void;
  stations: Station[];
  stationId: number;
  onStationChange: (id: number) => void;
  notifications: NotificationItem[];
  onMarkRead: (id: string) => void;
  syncStatus?: SSEStatus;
  lastSyncedAt?: string | null;
  smsLiveArmed?: boolean;
  children: React.ReactNode;
}

const WORKSPACE_ITEMS: { key: WorkspaceKey; icon: React.ReactNode; labelKey: string }[] = [
  { key: 'station', icon: <ClipboardList className="w-4 h-4" />, labelKey: 'nav.station' },
  { key: 'command', icon: <Shield className="w-4 h-4" />, labelKey: 'nav.command' },
  { key: 'district', icon: <Building2 className="w-4 h-4" />, labelKey: 'nav.district' },
  { key: 'board', icon: <LayoutDashboard className="w-4 h-4" />, labelKey: 'nav.board' },
  { key: 'me', icon: <UserCheck className="w-4 h-4" />, labelKey: 'nav.me' },
];

const ROLE_FIRST_ACTION: Record<string, { en: string; kn: string }> = {
  SP: {
    en: 'District Command — Review station staffing gaps, open incidents, and deployment reports.',
    kn: 'ಜಿಲ್ಲಾ ಕಮಾಂಡ್ — ಠಾಣಾ ಸಿಬ್ಬಂದಿ ಕೊರತೆ, ತುರ್ತು ಘಟನೆಗಳು ಮತ್ತು ವರದಿಗಳನ್ನು ಪರಿಶೀಲಿಸಿ.',
  },
  DYSP: {
    en: 'Subdivision Operations — Compare assigned stations and resolve subdivision shortages.',
    kn: 'ಉಪ-ವಿಭಾಗ ಕಾರ್ಯಾಚರಣೆ — ನಿಗದಿತ ಠಾಣೆಗಳನ್ನು ಹೋಲಿಸಿ ಮತ್ತು ಕೊರತೆಗಳನ್ನು ಪರಿಹರಿಸಿ.',
  },
  SHO: {
    en: 'Station Command — Manage requirements, review proposals, decide leave, and publish duties.',
    kn: 'ಠಾಣಾ ಕಮಾಂಡ್ — ಅವಶ್ಯಕತೆಗಳು, ಕರ್ತವ್ಯ ಪಟ್ಟಿ, ರಜೆ ಅನುಮೋದನೆ ಮತ್ತು ಪ್ರಕಟಣೆ ನಿರ್ವಹಿಸಿ.',
  },
  ACTING_PSI: {
    en: 'Delegated Command — Acting station authority active; all decisions are recorded under your grant.',
    kn: 'ಪ್ರಭಾರಿ ಕಮಾಂಡ್ — ಪ್ರಭಾರಿ ಅಧಿಕಾರ ಸಕ್ರಿಯವಾಗಿದೆ; ಎಲ್ಲಾ ನಿರ್ಧಾರಗಳು ಆಡಿಟ್‌ನಲ್ಲಿ ದಾಖಲಾಗುತ್ತವೆ.',
  },
  SW: {
    en: 'Station Administration — Record morning roll-call, maintain personnel, and prepare draft rosters.',
    kn: 'ಠಾಣಾ ಆಡಳಿತ — ಬೆಳಗಿನ ಹಾಜರಾತಿ ದಾಖಲಿಸಿ, ಸಿಬ್ಬಂದಿ ವಿವರ ಮತ್ತು ಕರಡು ಪಟ್ಟಿ ಸಿದ್ಧಪಡಿಸಿ.',
  },
  ASW: {
    en: 'Assigned Tasks — Enter authorized attendance and assist with station records.',
    kn: 'ನಿಗದಿತ ಕಾರ್ಯಗಳು — ಅಧಿಕೃತ ಹಾಜರಾತಿ ದಾಖಲಿಸಿ ಮತ್ತು ಠಾಣಾ ದಾಖಲೆಗಳಲ್ಲಿ ಸಹಾಯ ಮಾಡಿ.',
  },
  PERSONNEL: {
    en: 'My Duty — Check your next published shift, reporting location, leave balance, and acknowledgements.',
    kn: 'ನನ್ನ ಕರ್ತವ್ಯ — ಮುಂದಿನ ಪ್ರಕಟಿತ ಪಾಳಿ, ಸ್ಥಳ, ರಜೆ ಶಿಲ್ಕು ಮತ್ತು ದೃಢೀಕರಣ ಪರಿಶೀಲಿಸಿ.',
  },
  DCRB: {
    en: 'Analytics & Oversight — Review trends, repeat assignments, shortages, overrides, and audit exports (read-only).',
    kn: 'ವಿಶ್ಲೇಷಣೆ ಮತ್ತು ಮೇಲ್ವಿಚಾರಣೆ — ಕೊರತೆ, ಪುನರಾವರ್ತಿತ ಕರ್ತವ್ಯ, ಓವರ್‌ರೈಡ್ ಮತ್ತು ಆಡಿಟ್ ವರದಿಗಳನ್ನು ಪರಿಶೀಲಿಸಿ.',
  },
  SYSADMIN: {
    en: 'System Administration — Manage accounts, grants, rules configuration, and audit integrity.',
    kn: 'ಸಿಸ್ಟಮ್ ಆಡಳಿತ — ಖಾತೆಗಳು, ಅನುಮತಿಗಳು, ನಿಯಮಗಳು ಮತ್ತು ಆಡಿಟ್ ಸಮಗ್ರತೆಯನ್ನು ನಿರ್ವಹಿಸಿ.',
  },
};

export const AppShell: React.FC<AppShellProps> = ({
  activeWorkspace,
  onSelectWorkspace,
  stations,
  stationId,
  onStationChange,
  notifications,
  onMarkRead,
  syncStatus = 'offline',
  lastSyncedAt = null,
  smsLiveArmed = false,
  children,
}) => {
  const { user, offlineDemo, logout } = useAuth();
  const { lang, toggleLang, t } = useI18n();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const notifRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!notifOpen) return;
    const onPointerDown = (e: PointerEvent) => {
      if (notifRef.current && !notifRef.current.contains(e.target as Node)) {
        setNotifOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !notifRef.current?.querySelector('dialog[open]')) setNotifOpen(false);
    };
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [notifOpen]);

  useEffect(() => {
    if (!sidebarOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setSidebarOpen(false);
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [sidebarOpen]);

  const unread = notifications.filter((n) => !n.read).length;
  const allowedWorkspaces = user ? allowedWorkspacesForRole(user.role, user) : [];
  const visibleWorkspaceItems = WORKSPACE_ITEMS.filter((item) =>
    allowedWorkspaces.includes(item.key),
  );
  const showStationSelector = user?.role !== 'PERSONNEL' && stations.length > 0;

  return (
    <div className="min-h-screen flex bg-slate-50 text-slate-900">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-navy-900 focus:px-3 focus:py-2 focus:text-xs focus:font-semibold focus:text-white focus:shadow-lg"
      >
        Skip to main content
      </a>

      {/* Mobile Sidebar Backdrop */}
      {sidebarOpen && (
        <div
          className="no-print fixed inset-0 z-30 bg-slate-900/50 lg:hidden"
          aria-hidden="true"
          onClick={() => setSidebarOpen(false)}
        />
      )}

      {/* Sidebar */}
      <aside
        aria-label="Primary navigation"
        className={`no-print fixed lg:sticky lg:top-0 lg:h-screen inset-y-0 left-0 z-40 w-60 bg-navy-950 text-navy-100 flex flex-col border-r border-navy-800 transition-transform lg:translate-x-0 ${
          sidebarOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="px-4 py-4 border-b border-navy-800 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-brass-500 text-navy-950 flex items-center justify-center font-black text-sm shadow">
              DF
            </div>
            <div>
              <div className="text-sm font-bold text-white leading-tight">Duty Forge</div>
              <div className="text-xs text-brass-200 tracking-wide">SHIVAMOGGA POLICE</div>
            </div>
          </div>
          <button
            type="button"
            aria-label="Close navigation menu"
            className="lg:hidden min-w-[40px] min-h-[40px] inline-flex items-center justify-center rounded-md text-navy-200 hover:text-white hover:bg-navy-900"
            onClick={() => setSidebarOpen(false)}
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <nav className="flex-1 overflow-y-auto px-2.5 py-4 space-y-1">
          <div className="px-2.5 pb-1.5 text-xs uppercase tracking-wider text-navy-300 font-semibold">
            Workspaces
          </div>
          {visibleWorkspaceItems.map((item) => {
            const active = activeWorkspace === item.key;
            return (
              <button
                key={item.key}
                type="button"
                aria-current={active ? 'page' : undefined}
                onClick={() => {
                  onSelectWorkspace(item.key);
                  setSidebarOpen(false);
                }}
                className={`w-full flex items-center gap-2.5 px-3 min-h-[40px] rounded-md text-xs font-medium transition-colors text-left ${
                  active
                    ? 'bg-navy-800 text-white ring-1 ring-brass-400/60'
                    : 'text-navy-100 hover:bg-navy-900 hover:text-white'
                }`}
              >
                <span className={active ? 'text-brass-300' : 'text-navy-300'}>{item.icon}</span>
                <span className="truncate">{t(item.labelKey)}</span>
              </button>
            );
          })}
        </nav>

        <div className="p-3 border-t border-navy-800 text-xs space-y-2">
          <div className="bg-navy-900 rounded-md p-2.5 border border-navy-800">
            <div className="font-semibold text-white truncate">
              {lang === 'kn' && user?.name_kn ? user.name_kn : user?.name_en}
            </div>
            <div className="text-xs text-brass-200 mt-0.5">
              {user ? t(`roles.${user.role}`) : ''}
            </div>
            {(user?.acting_for_name || user?.acting_for) && (
              <div className="text-xs text-amber-200 mt-1 space-y-0.5">
                <div>Acting for: {user.acting_for_name ?? user.acting_for}</div>
                {user.acting_until && (
                  <div className="text-xs text-amber-100 tabular-nums">
                    Expires: {new Date(user.acting_until).toLocaleString('en-IN', { dateStyle: 'short', timeStyle: 'short' })}
                  </div>
                )}
              </div>
            )}
          </div>
          <button
            type="button"
            onClick={() => {
              setSidebarOpen(false);
              void logout();
            }}
            className="w-full flex items-center justify-center gap-1.5 px-3 min-h-[38px] rounded-md text-xs text-navy-100 hover:bg-navy-900 hover:text-white border border-navy-800 cursor-pointer"
          >
            <LogOut className="w-3.5 h-3.5" />
            {t('app.logout')}
          </button>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Top Bar */}
        <header className="no-print sticky top-0 z-30 min-h-[56px] py-1.5 bg-white border-b border-slate-200 px-3 sm:px-4 flex items-center justify-between gap-2 sm:gap-3">
          <div className="flex items-center gap-2 sm:gap-3 min-w-0">
            <button
              type="button"
              aria-label="Open navigation menu"
              aria-expanded={sidebarOpen}
              className="lg:hidden min-w-[40px] min-h-[40px] inline-flex items-center justify-center rounded-md hover:bg-slate-100 text-slate-700"
              onClick={() => setSidebarOpen(true)}
            >
              <Menu className="w-5 h-5" />
            </button>
            <div className="hidden sm:flex items-center gap-2 text-xs text-slate-600">
              <span className="font-semibold text-navy-900">{t('app.department')}</span>
              <span aria-hidden="true">/</span>
              <span className="text-slate-700 font-medium">{t(`nav.${activeWorkspace}`)}</span>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {/* SMS LIVE Badge — shown ONLY while explicitly armed */}
            {smsLiveArmed && (
              <Badge tone="danger" className="animate-pulse font-bold tracking-wide">
                SMS LIVE
              </Badge>
            )}

            {/* Live Sync Indicator */}
            <div
              className="hidden md:inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[11px] font-medium text-slate-700"
              title={lastSyncedAt ? `Last synced at ${lastSyncedAt}` : 'Real-time sync status'}
            >
              <Radio
                className={`w-3 h-3 ${
                  syncStatus === 'connected'
                    ? 'text-emerald-600'
                    : syncStatus === 'syncing'
                      ? 'text-sky-600 animate-pulse'
                      : syncStatus === 'reconnecting'
                        ? 'text-amber-600 animate-pulse'
                        : 'text-slate-400'
                }`}
              />
              <span>
                {syncStatus === 'connected'
                  ? t('app.liveConnected')
                  : syncStatus === 'syncing'
                    ? t('app.syncing')
                    : syncStatus === 'reconnecting'
                      ? t('app.reconnecting')
                      : t('app.disconnected')}
              </span>
              {lastSyncedAt && (
                <span className="text-[10px] text-slate-500 tabular-nums">· {lastSyncedAt}</span>
              )}
            </div>

            {/* Station Selector (hidden for PERSONNEL) */}
            {showStationSelector && (
              <select
                value={stationId}
                onChange={(e) => onStationChange(Number(e.target.value))}
                className="rounded-md border border-slate-300 bg-slate-50 px-2.5 min-h-[38px] text-xs font-medium text-navy-900 max-w-[165px] sm:max-w-[200px]"
                aria-label={t('app.station')}
              >
                {stations.map((s) => (
                  <option key={s.id} value={s.id}>
                    {lang === 'kn' ? s.name_kn : s.name_en}
                  </option>
                ))}
              </select>
            )}

            {/* Bilingual Toggle */}
            <button
              type="button"
              onClick={toggleLang}
              className="inline-flex items-center gap-1 rounded-md border border-slate-300 bg-white hover:bg-slate-50 px-2.5 min-h-[38px] text-xs font-semibold text-navy-900"
              title="Toggle Kannada / English"
            >
              <Globe className="w-3.5 h-3.5 text-brass-600" />
              {lang === 'en' ? 'ಕನ್ನಡ' : 'ENG'}
            </button>

            {/* Notifications Bell */}
            <div className="relative" ref={notifRef}>
              <button
                type="button"
                onClick={() => setNotifOpen((o) => !o)}
                className="relative min-w-[38px] min-h-[38px] inline-flex items-center justify-center rounded-md border border-slate-200 hover:bg-slate-50 text-slate-700"
                aria-label={`${t('nav.notifications')}${unread > 0 ? ` (${unread} unread)` : ''}`}
                aria-expanded={notifOpen}
                aria-haspopup="true"
              >
                <Bell className="w-4 h-4" />
                {unread > 0 && (
                  <span className="absolute -top-1 -right-1 min-w-[18px] h-[18px] px-1 rounded-full bg-rose-700 text-white text-xs font-bold flex items-center justify-center tabular-nums leading-none">
                    {unread}
                  </span>
                )}
              </button>

              {notifOpen && (
                <div
                  role="region"
                  aria-label={t('nav.notifications')}
                  className="absolute right-0 mt-2 w-[min(20rem,calc(100vw-1rem))] bg-white border border-slate-200 rounded-lg shadow-xl z-50 overflow-hidden"
                >
                  <div className="px-3 py-2 bg-slate-50 border-b border-slate-200 flex items-center justify-between">
                    <span className="text-xs font-bold text-navy-900">{t('nav.notifications')}</span>
                    {!offlineDemo && user && (['SP','DYSP','SHO'].includes(user.role) ||
                      (user.role === 'ACTING_PSI' && allowedWorkspaces.includes('command'))) && <ComposeNotice />}
                    <Badge tone="neutral">{unread} unread</Badge>
                  </div>
                  <div className="max-h-72 overflow-y-auto divide-y divide-slate-100">
                    {notifications.length === 0 ? (
                      <div className="px-3 py-4 text-xs text-slate-600 text-center">No notifications.</div>
                    ) : (
                      notifications.map((n) => (
                        <button
                          key={n.id}
                          type="button"
                          onClick={() => onMarkRead(n.id)}
                          className={`w-full break-words text-left px-3 py-2.5 hover:bg-slate-50 ${
                            n.read ? 'opacity-75' : n.important ? 'bg-red-50 border-l-4 border-red-700' : 'bg-navy-50/50 border-l-4 border-teal-700'
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-xs font-semibold text-navy-900">{n.title}</span>
                            <span className="text-xs text-slate-600 tabular-nums shrink-0">{n.created_at}</span>
                          </div>
                          <p className="text-xs text-slate-700 mt-0.5">{n.body}</p>
                        </button>
                      ))
                    )}
                  </div>
                </div>
              )}
            </div>
          </div>
        </header>

        <ImportantNotice items={notifications} read={onMarkRead} />
        {/* Offline Demo Indicator */}
        {offlineDemo && (
          <div className="no-print bg-amber-50 border-b border-amber-200 px-4 py-1.5 flex flex-wrap items-center justify-between gap-2 text-xs text-amber-950">
            <span className="flex items-center gap-1.5 font-medium">
              <AlertCircle className="w-3.5 h-3.5 text-amber-700 shrink-0" />
              <strong>{t('app.offlineDemo')}:</strong> {t('app.offlineHint')}
            </span>
            <Badge tone="warning">{t('app.syntheticBadge')}</Badge>
          </div>
        )}

        {/* Role First-Action Context Bar */}
        {user && (activeWorkspace === 'me' || ROLE_FIRST_ACTION[user.role]) && (
          <div className="no-print bg-slate-100/80 border-b border-slate-200 px-4 py-1.5 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-700">
            <span className="font-medium">
              {(() => {
                const ctx = activeWorkspace === 'me' ? ROLE_FIRST_ACTION.PERSONNEL : ROLE_FIRST_ACTION[user.role];
                return lang === 'kn' ? ctx.kn : ctx.en;
              })()}
            </span>
            {user.role === 'ACTING_PSI' && activeWorkspace !== 'me' && user.acting_until && (
              <Badge tone="warning">
                Grant expires {new Date(user.acting_until).toLocaleString('en-IN', { dateStyle: 'short', timeStyle: 'short' })}
              </Badge>
            )}
          </div>
        )}

        {/* Workspace Content */}
        <main id="main-content" tabIndex={-1} className="flex-1 p-4 md:p-5 max-w-[1600px] w-full mx-auto outline-none">
          {children}
        </main>
      </div>
    </div>
  );
};
