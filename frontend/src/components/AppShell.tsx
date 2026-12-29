import React, { useState } from 'react';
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
  Wifi,
  WifiOff,
  X,
  AlertCircle,
} from 'lucide-react';
import type { NotificationItem, Station } from '../types/api';
import { useAuth, type WorkspaceKey } from '../context/AuthContext';
import { useI18n } from '../i18n';
import type { SSEStatus } from '../hooks/useSSE';
import { Badge } from './ui';

interface AppShellProps {
  activeWorkspace: WorkspaceKey;
  onSelectWorkspace: (w: WorkspaceKey) => void;
  stations: Station[];
  stationId: number;
  onStationChange: (id: number) => void;
  sseStatus: SSEStatus;
  notifications: NotificationItem[];
  onMarkRead: (id: string) => void;
  children: React.ReactNode;
}

const WORKSPACE_ITEMS: { key: WorkspaceKey; icon: React.ReactNode; labelKey: string }[] = [
  { key: 'station', icon: <ClipboardList className="w-4 h-4" />, labelKey: 'nav.station' },
  { key: 'command', icon: <Shield className="w-4 h-4" />, labelKey: 'nav.command' },
  { key: 'district', icon: <Building2 className="w-4 h-4" />, labelKey: 'nav.district' },
  { key: 'board', icon: <LayoutDashboard className="w-4 h-4" />, labelKey: 'nav.board' },
  { key: 'me', icon: <UserCheck className="w-4 h-4" />, labelKey: 'nav.me' },
];

export const AppShell: React.FC<AppShellProps> = ({
  activeWorkspace,
  onSelectWorkspace,
  stations,
  stationId,
  onStationChange,
  sseStatus,
  notifications,
  onMarkRead,
  children,
}) => {
  const { user, offlineDemo, logout } = useAuth();
  const { lang, toggleLang, t } = useI18n();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);

  const unread = notifications.filter((n) => !n.read).length;

  return (
    <div className="min-h-screen flex bg-slate-50 text-slate-900">
      {/* Sidebar */}
      <aside
        className={`no-print fixed lg:static inset-y-0 left-0 z-40 w-60 bg-navy-950 text-navy-100 flex flex-col border-r border-navy-800 transition-transform lg:translate-x-0 ${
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
              <div className="text-[10px] text-brass-300 tracking-wide">SHIVAMOGGA POLICE</div>
            </div>
          </div>
          <button
            className="lg:hidden text-navy-300 hover:text-white"
            onClick={() => setSidebarOpen(false)}
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <nav className="flex-1 px-2.5 py-4 space-y-1">
          <div className="px-2.5 pb-1.5 text-[10px] uppercase tracking-wider text-navy-400 font-semibold">
            Workspaces
          </div>
          {WORKSPACE_ITEMS.map((item) => {
            const active = activeWorkspace === item.key;
            return (
              <button
                key={item.key}
                onClick={() => {
                  onSelectWorkspace(item.key);
                  setSidebarOpen(false);
                }}
                className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-md text-xs font-medium transition-colors text-left ${
                  active
                    ? 'bg-navy-800 text-white border-l-2 border-brass-400'
                    : 'text-navy-200 hover:bg-navy-900 hover:text-white'
                }`}
              >
                <span className={active ? 'text-brass-400' : 'text-navy-400'}>{item.icon}</span>
                <span className="truncate">{t(item.labelKey)}</span>
              </button>
            );
          })}
        </nav>

        <div className="p-3 border-t border-navy-800 text-[11px] space-y-2">
          <div className="bg-navy-900 rounded-md p-2.5 border border-navy-800">
            <div className="font-semibold text-white truncate">
              {lang === 'kn' && user?.name_kn ? user.name_kn : user?.name_en}
            </div>
            <div className="text-[10px] text-brass-300 mt-0.5">
              {user ? t(`roles.${user.role}`) : ''}
            </div>
            {user?.acting_for_name && (
              <div className="text-[10px] text-amber-300 mt-1">
                acting_for: {user.acting_for_name}
              </div>
            )}
          </div>
          <button
            onClick={logout}
            className="w-full flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-md text-xs text-navy-200 hover:bg-navy-900 hover:text-white border border-navy-800"
          >
            <LogOut className="w-3.5 h-3.5" />
            {t('app.logout')}
          </button>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Top Bar */}
        <header className="no-print sticky top-0 z-30 h-14 bg-white border-b border-slate-200 px-4 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <button
              className="lg:hidden p-1.5 rounded hover:bg-slate-100 text-slate-600"
              onClick={() => setSidebarOpen(true)}
            >
              <Menu className="w-5 h-5" />
            </button>
            <div className="hidden sm:flex items-center gap-2 text-xs text-slate-500">
              <span className="font-semibold text-navy-900">{t('app.department')}</span>
              <span>/</span>
              <span className="text-slate-700 font-medium">{t(`nav.${activeWorkspace}`)}</span>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {/* Station Selector */}
            <select
              value={stationId}
              onChange={(e) => onStationChange(Number(e.target.value))}
              className="rounded-md border border-slate-300 bg-slate-50 px-2.5 py-1 text-xs font-medium text-navy-900 max-w-[190px]"
              aria-label="Station"
            >
              {stations.map((s) => (
                <option key={s.id} value={s.id}>
                  {lang === 'kn' ? s.name_kn : s.name_en}
                </option>
              ))}
            </select>

            {/* SSE Live Pill */}
            <span
              className={`hidden md:inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[10px] font-semibold border ${
                sseStatus === 'connected'
                  ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
                  : sseStatus === 'reconnecting'
                    ? 'bg-amber-50 text-amber-800 border-amber-200'
                    : 'bg-slate-100 text-slate-600 border-slate-200'
              }`}
            >
              {sseStatus === 'connected' ? (
                <Wifi className="w-3 h-3" />
              ) : (
                <WifiOff className="w-3 h-3" />
              )}
              {sseStatus === 'connected'
                ? t('app.liveConnected')
                : sseStatus === 'reconnecting'
                  ? t('app.reconnecting')
                  : t('app.disconnected')}
            </span>

            {/* Bilingual Toggle */}
            <button
              onClick={toggleLang}
              className="inline-flex items-center gap-1 rounded-md border border-slate-300 bg-white hover:bg-slate-50 px-2.5 py-1 text-xs font-semibold text-navy-900"
              title="Toggle Kannada / English"
            >
              <Globe className="w-3.5 h-3.5 text-brass-600" />
              {lang === 'en' ? 'ಕನ್ನಡ' : 'ENG'}
            </button>

            {/* Notifications Bell */}
            <div className="relative">
              <button
                onClick={() => setNotifOpen((o) => !o)}
                className="relative p-1.5 rounded-md border border-slate-200 hover:bg-slate-50 text-slate-700"
                aria-label="Notifications"
              >
                <Bell className="w-4 h-4" />
                {unread > 0 && (
                  <span className="absolute -top-1 -right-1 w-4 h-4 rounded-full bg-rose-600 text-white text-[9px] font-bold flex items-center justify-center tabular-nums">
                    {unread}
                  </span>
                )}
              </button>

              {notifOpen && (
                <div className="absolute right-0 mt-2 w-80 bg-white border border-slate-200 rounded-lg shadow-xl z-50 overflow-hidden">
                  <div className="px-3 py-2 bg-slate-50 border-b border-slate-200 flex items-center justify-between">
                    <span className="text-xs font-bold text-navy-900">{t('nav.notifications')}</span>
                    <Badge tone="neutral">{unread} unread</Badge>
                  </div>
                  <div className="max-h-72 overflow-y-auto divide-y divide-slate-100">
                    {notifications.map((n) => (
                      <button
                        key={n.id}
                        onClick={() => onMarkRead(n.id)}
                        className={`w-full text-left px-3 py-2.5 hover:bg-slate-50 ${
                          n.read ? 'opacity-70' : 'bg-sky-50/40'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-semibold text-navy-900">{n.title}</span>
                          <span className="text-[10px] text-slate-400">{n.created_at}</span>
                        </div>
                        <p className="text-[11px] text-slate-600 mt-0.5">{n.body}</p>
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </div>
        </header>

        {/* Offline Demo Indicator */}
        {offlineDemo && (
          <div className="no-print bg-amber-50 border-b border-amber-200 px-4 py-1.5 flex items-center justify-between text-xs text-amber-900">
            <span className="flex items-center gap-1.5 font-medium">
              <AlertCircle className="w-3.5 h-3.5 text-amber-600 shrink-0" />
              <strong>{t('app.offlineDemo')}:</strong> {t('app.offlineHint')}
            </span>
            <Badge tone="warning">{t('app.syntheticBadge')}</Badge>
          </div>
        )}

        {/* Workspace Content */}
        <main className="flex-1 p-4 md:p-5 max-w-[1600px] w-full mx-auto">{children}</main>
      </div>
    </div>
  );
};
