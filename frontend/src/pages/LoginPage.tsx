import React, { useState } from 'react';
import {
  Shield,
  Lock,
  Globe,
  ArrowRight,
  WifiOff,
  Server,
  Sparkles,
  Users,
  Building2,
  ClipboardList,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { useI18n } from '../i18n';
import { ApiError } from '../api/client';
import { Badge, Button, Modal } from '../components/ui';

interface DemoRoleOption {
  username: string;
  badge: string;
  badgeTone: 'navy' | 'brass' | 'info' | 'success' | 'neutral';
  titleEn: string;
  titleKn: string;
  summary: string;
}

const DEMO_GROUPS: {
  key: string;
  headingEn: string;
  headingKn: string;
  icon: React.ReactNode;
  roles: DemoRoleOption[];
}[] = [
  {
    key: 'constables',
    headingEn: 'Field Constables — Multi-PC Weekly Roster Demo',
    headingKn: 'ಕ್ಷೇತ್ರ ಕಾನ್‌ಸ್ಟೇಬಲ್‌ಗಳು — ವಾರದ ಪಟ್ಟಿ ಡೆಮೊ',
    icon: <Users className="w-3.5 h-3.5 text-navy-700" />,
    roles: [
      {
        username: 'pc1074',
        badge: 'PC-1074',
        badgeTone: 'info',
        titleEn: 'Vinay Gowda',
        titleKn: 'ವಿನಯ್ ಗೌಡ',
        summary: 'CCTNS & Crime · 7-day duties, emergencies, leave & workload',
      },
      {
        username: 'pc1073',
        badge: 'PC-1073',
        badgeTone: 'info',
        titleEn: 'Pradeep Naik',
        titleKn: 'ಪ್ರದೀಪ್ ನಾಯಕ್',
        summary: 'Crime Squad · Night beat rotation, sentry & duty swaps',
      },
      {
        username: 'pc1129',
        badge: 'PC-1129',
        badgeTone: 'info',
        titleEn: 'Kiran Shetty',
        titleKn: 'ಕಿರಣ್ ಶೆಟ್ಟಿ',
        summary: 'ERSS Driver · Paired ERSS-112 patrol & mobile beats',
      },
      {
        username: 'pc1582',
        badge: 'WPC-1582',
        badgeTone: 'success',
        titleEn: 'Anitha Hegde',
        titleKn: 'ಅನಿತಾ ಹೆಗ್ಡೆ',
        summary: 'Women Patrol · Akka Pade, CCTNS & day sector duties',
      },
    ],
  },
  {
    key: 'station',
    headingEn: 'Station Command & Administration',
    headingKn: 'ಠಾಣಾ ಕಮಾಂಡ್ ಮತ್ತು ಆಡಳಿತ',
    icon: <ClipboardList className="w-3.5 h-3.5 text-brass-600" />,
    roles: [
      {
        username: 'sho',
        badge: 'SHO',
        badgeTone: 'navy',
        titleEn: 'PI / SHO — Vinobanagar',
        titleKn: 'PI / ಠಾಣಾಧಿಕಾರಿ — ವಿನೋಬನಗರ',
        summary: 'Roster Studio, 7-day publish, per-officer explanations, swaps & leave',
      },
      {
        username: 'acting_psi',
        badge: 'ACTING PSI',
        badgeTone: 'brass',
        titleEn: 'Acting PSI-1 (IO) — Vinobanagar',
        titleKn: 'ಪ್ರಭಾರ PSI-1 (IO) — ವಿನೋಬನಗರ',
        summary: 'Delegated SHO command under time-bound grant with audit trail',
      },
      {
        username: 'sw',
        badge: 'SW',
        badgeTone: 'neutral',
        titleEn: 'Station Writer — HC-06',
        titleKn: 'ಠಾಣಾ ಬರಹಗಾರರು — HC-06',
        summary: 'Morning roll call, staff directory, requirements & draft rosters',
      },
      {
        username: 'asw',
        badge: 'ASW',
        badgeTone: 'neutral',
        titleEn: 'Assistant Writer — PC-1266',
        titleKn: 'ಸಹಾಯಕ ಬರಹಗಾರರು — PC-1266',
        summary: 'Attendance entry & station records support',
      },
    ],
  },
  {
    key: 'district',
    headingEn: 'District Command & Oversight',
    headingKn: 'ಜಿಲ್ಲಾ ಕಮಾಂಡ್ ಮತ್ತು ಮೇಲ್ವಿಚಾರಣೆ',
    icon: <Building2 className="w-3.5 h-3.5 text-navy-700" />,
    roles: [
      {
        username: 'sp',
        badge: 'SP',
        badgeTone: 'navy',
        titleEn: 'SP — Shivamogga District',
        titleKn: 'SP — ಶಿವಮೊಗ್ಗ ಜಿಲ್ಲೆ',
        summary: 'Strength Grid, Live Map & Emergencies, Special Deployment',
      },
      {
        username: 'dysp',
        badge: 'DYSP',
        badgeTone: 'navy',
        titleEn: 'DySP — Urban Sub-Division',
        titleKn: 'DySP — ನಗರ ಉಪ-ವಿಭಾಗ',
        summary: 'Sub-division station comparison & incident dispatch',
      },
      {
        username: 'dcrb',
        badge: 'DCRB',
        badgeTone: 'neutral',
        titleEn: 'DCRB Officer — District HQ',
        titleKn: 'DCRB ಅಧಿಕಾರಿ — ಜಿಲ್ಲಾ ಕೇಂದ್ರ',
        summary: 'Read-only district analytics, strength & board oversight',
      },
      {
        username: 'sysadmin',
        badge: 'SYSADMIN',
        badgeTone: 'neutral',
        titleEn: 'System Administrator',
        titleKn: 'ಸಿಸ್ಟಮ್ ಆಡಳಿತಾಧಿಕಾರಿ',
        summary: 'District configuration, governance & audit integrity',
      },
    ],
  },
];

export const LoginPage: React.FC = () => {
  const { login, offlineDemo, setOfflineDemoMode } = useAuth();
  const { lang, toggleLang, t } = useI18n();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [networkFailed, setNetworkFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [demoOpen, setDemoOpen] = useState(false);
  const [demoBusyUser, setDemoBusyUser] = useState<string | null>(null);

  const attemptLogin = async (u: string, p: string) => {
    setError(null);
    setNetworkFailed(false);
    setBusy(true);
    try {
      await login(u, p);
      setDemoOpen(false);
    } catch (err) {
      if (err instanceof ApiError && err.isNetworkError) {
        setNetworkFailed(true);
        setError(err.message);
      } else if (err instanceof ApiError && err.status === 401) {
        setError(t('login.invalidCreds'));
      } else {
        setError(err instanceof Error ? err.message : t('login.invalidCreds'));
      }
    } finally {
      setBusy(false);
      setDemoBusyUser(null);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    await attemptLogin(username.trim(), password);
  };

  const handleDemoSelect = async (u: string) => {
    setDemoBusyUser(u);
    await attemptLogin(u, 'Demo@2026');
  };

  return (
    <div className="min-h-screen bg-slate-100 flex flex-col">
      {/* Top Civic Ribbon */}
      <div className="bg-navy-950 text-white border-b-2 border-brass-500 px-6 py-3 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-lg bg-brass-500 text-navy-950 flex items-center justify-center font-black">
            DF
          </div>
          <div>
            <div className="text-sm font-bold tracking-wide">{t('app.title')}</div>
            <div className="text-xs text-brass-200">{t('app.department')}</div>
          </div>
        </div>
        <button
          type="button"
          onClick={toggleLang}
          className="inline-flex items-center gap-1.5 rounded border border-navy-700 bg-navy-900 hover:bg-navy-800 px-3 min-h-[36px] text-xs font-medium text-white"
        >
          <Globe className="w-3.5 h-3.5 text-brass-400" />
          {lang === 'en' ? 'ಕನ್ನಡ' : 'ENG'}
        </button>
      </div>

      {/* Centered Production Login Card + Demo Trigger Below */}
      <div className="flex-1 flex flex-col items-center justify-center p-4">
        <div className="w-full max-w-md bg-white rounded-xl shadow-lg border border-slate-200 p-7">
          <div className="flex items-center justify-between gap-2 mb-3">
            <Badge tone="navy">Shivamogga District Police</Badge>
            {offlineDemo && <Badge tone="warning">Offline Demo Mode</Badge>}
          </div>
          <h1 className="text-xl font-bold text-navy-900">{t('login.heading')}</h1>
          <p className="text-sm text-slate-600 mt-1 mb-6">{t('login.subheading')}</p>

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label htmlFor="login-username" className="block text-xs font-semibold text-slate-700 mb-1">
                {t('login.username')}
              </label>
              <input
                id="login-username"
                type="text"
                autoComplete="username"
                placeholder="Enter official username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-navy-700 focus-visible:outline-2 focus-visible:outline-navy-700"
                required
              />
            </div>
            <div>
              <label htmlFor="login-password" className="block text-xs font-semibold text-slate-700 mb-1">
                {t('login.password')}
              </label>
              <input
                id="login-password"
                type="password"
                autoComplete="current-password"
                placeholder="Enter password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-navy-700 focus-visible:outline-2 focus-visible:outline-navy-700"
                required
              />
            </div>

            {error && (
              <div role="alert" className="text-xs text-rose-700 bg-rose-50 border border-rose-200 rounded-md px-3 py-2 space-y-2">
                <div>{error}</div>
                {networkFailed && !offlineDemo && (
                  <div className="flex flex-wrap gap-2 pt-1">
                    <Button type="button" size="sm" onClick={() => attemptLogin(username.trim(), password)}>
                      Retry Live Connection
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="secondary"
                      onClick={() => {
                        setOfflineDemoMode(true);
                        setError(null);
                        setNetworkFailed(false);
                      }}
                    >
                      <WifiOff className="w-3.5 h-3.5" />
                      Use Offline Demo
                    </Button>
                  </div>
                )}
              </div>
            )}

            <Button type="submit" variant="primary" disabled={busy} className="w-full py-2.5 text-sm">
              <Lock className="w-4 h-4" />
              {busy && !demoBusyUser ? t('login.signingIn') : t('login.signIn')}
            </Button>
          </form>

          <div className="mt-6 pt-4 border-t border-slate-100 flex items-center justify-center gap-1.5 text-xs text-slate-500">
            <Shield className="w-3.5 h-3.5 text-navy-700 shrink-0" />
            <span>Authorized role-based station &amp; district access</span>
          </div>
        </div>

        {/* Single Subtle Demo Button Below Login Card */}
        <div className="mt-4 flex flex-col items-center gap-1.5">
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={() => {
              setError(null);
              setDemoOpen(true);
            }}
            className="shadow-sm border-slate-300 text-navy-900 hover:border-navy-400"
          >
            <Sparkles className="w-3.5 h-3.5 text-brass-600" />
            Demo
          </Button>
        </div>
      </div>

      {/* Multi-Role Demo Picker Popup */}
      <Modal
        open={demoOpen}
        onClose={() => !busy && setDemoOpen(false)}
        widthClass="max-w-3xl"
        title={
          <span className="inline-flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-brass-600" />
            {lang === 'kn' ? 'ಡೆಮೊ ಪಾತ್ರ ಆಯ್ಕೆ' : 'Interactive Role Demo'}
          </span>
        }
        subtitle="Select any role below to sign in immediately. Open multiple browser tabs with SHO and different PCs to demonstrate real-time weekly roster updates."
        footer={
          <div className="w-full flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
            <button
              type="button"
              onClick={() => {
                setOfflineDemoMode(!offlineDemo);
                setError(null);
                setNetworkFailed(false);
              }}
              className="inline-flex items-center gap-1.5 text-navy-800 hover:underline font-medium"
            >
              {offlineDemo ? (
                <>
                  <Server className="w-3.5 h-3.5" /> Switch to Live Backend
                </>
              ) : (
                <>
                  <WifiOff className="w-3.5 h-3.5" /> Switch to Offline Demo Mode
                </>
              )}
            </button>
            <Button type="button" variant="secondary" size="sm" onClick={() => setDemoOpen(false)} disabled={busy}>
              Close
            </Button>
          </div>
        }
      >
        <div className="space-y-5">
          {error && (
            <div role="alert" className="text-xs text-rose-700 bg-rose-50 border border-rose-200 rounded-md px-3 py-2">
              {error}
            </div>
          )}

          {DEMO_GROUPS.map((group) => (
            <div key={group.key} className="space-y-2">
              <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wide text-slate-600">
                {group.icon}
                <span>{lang === 'kn' ? group.headingKn : group.headingEn}</span>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                {group.roles.map((r) => {
                  const isLoading = demoBusyUser === r.username;
                  return (
                    <button
                      key={r.username}
                      type="button"
                      disabled={busy}
                      onClick={() => void handleDemoSelect(r.username)}
                      className="text-left rounded-lg border border-slate-200 bg-white hover:border-navy-500 hover:bg-navy-50/40 px-3.5 py-3 flex items-center justify-between gap-2.5 transition-colors group disabled:opacity-60"
                    >
                      <div className="min-w-0 space-y-1">
                        <div className="flex items-center gap-2">
                          <Badge tone={r.badgeTone}>{r.badge}</Badge>
                          <span className="text-xs font-bold text-navy-950 truncate">
                            {lang === 'kn' ? r.titleKn : r.titleEn}
                          </span>
                        </div>
                        <p className="text-[11px] text-slate-600 leading-snug">{r.summary}</p>
                      </div>
                      <ArrowRight
                        className={`w-4 h-4 shrink-0 text-slate-400 group-hover:text-navy-800 ${
                          isLoading ? 'animate-pulse text-navy-700' : ''
                        }`}
                      />
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      </Modal>
    </div>
  );
};
