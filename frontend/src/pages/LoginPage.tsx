import React, { useState } from 'react';
import { Shield, Lock, Globe, ArrowRight, WifiOff, Server } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { useI18n } from '../i18n';
import { DEMO_USERS } from '../api/demoData';
import { ApiError } from '../api/client';
import { Badge, Button } from '../components/ui';

export const LoginPage: React.FC = () => {
  const { login, offlineDemo, setOfflineDemoMode } = useAuth();
  const { lang, toggleLang, t } = useI18n();
  const [username, setUsername] = useState('sho');
  const [password, setPassword] = useState('Demo@2026');
  const [error, setError] = useState<string | null>(null);
  const [networkFailed, setNetworkFailed] = useState(false);
  const [busy, setBusy] = useState(false);

  const attemptLogin = async (u: string, p: string) => {
    setError(null);
    setNetworkFailed(false);
    setBusy(true);
    try {
      await login(u, p);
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
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    await attemptLogin(username.trim(), password);
  };

  const quickLogin = async (u: string) => {
    setUsername(u);
    setPassword('Demo@2026');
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

      <div className="flex-1 flex items-center justify-center p-4">
        <div className="w-full max-w-4xl grid grid-cols-1 md:grid-cols-12 bg-white rounded-xl shadow-lg border border-slate-200 overflow-hidden">
          {/* Left Form */}
          <div className="md:col-span-6 p-7 flex flex-col justify-center">
            <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
              <Badge tone="navy">Shivamogga District Police</Badge>
              <Badge tone={offlineDemo ? 'warning' : 'success'}>
                {offlineDemo ? 'Labelled Offline Demo Mode' : 'Live Backend Mode'}
              </Badge>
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
                        Switch to Labelled Demo Mode
                      </Button>
                    </div>
                  )}
                </div>
              )}

              <Button type="submit" variant="primary" disabled={busy} className="w-full py-2.5 text-sm">
                <Lock className="w-4 h-4" />
                {busy ? t('login.signingIn') : t('login.signIn')}
              </Button>
            </form>

            <div className="mt-6 pt-4 border-t border-slate-100 flex items-center justify-between gap-2 text-xs text-slate-600">
              <span className="flex items-center gap-1.5">
                <Shield className="w-3.5 h-3.5 text-navy-700 shrink-0" />
                <span>Role-based station &amp; district access</span>
              </span>
              <button
                type="button"
                onClick={() => {
                  setOfflineDemoMode(!offlineDemo);
                  setError(null);
                  setNetworkFailed(false);
                }}
                className="inline-flex items-center gap-1 min-h-[32px] px-1 text-navy-800 hover:underline font-semibold"
              >
                {offlineDemo ? (
                  <>
                    <Server className="w-3 h-3" /> Use Live Backend
                  </>
                ) : (
                  <>
                    <WifiOff className="w-3 h-3" /> Try Offline Demo
                  </>
                )}
              </button>
            </div>
          </div>

          {/* Right Quick Role Switcher */}
          <div className="md:col-span-6 bg-navy-950 text-white p-7 flex flex-col justify-between">
            <div>
              <h2 className="text-sm font-bold text-brass-300 uppercase tracking-wider mb-4">
                {t('login.demoAccounts')}
              </h2>

              <div className="space-y-2">
                {DEMO_USERS.map((item) => (
                  <button
                    key={item.username}
                    onClick={() => quickLogin(item.username)}
                    disabled={busy}
                    className="w-full text-left bg-navy-900 hover:bg-navy-800 border border-navy-800 hover:border-brass-500/60 rounded-lg px-3.5 py-2.5 flex items-center justify-between gap-2 transition-colors group"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="text-xs font-bold uppercase px-1.5 py-0.5 rounded bg-brass-500/20 text-brass-200">
                          {item.user.role}
                        </span>
                        <span className="text-xs font-semibold text-white truncate">
                          {lang === 'kn' && item.user.name_kn ? item.user.name_kn : item.user.name_en}
                        </span>
                      </div>
                      <div className="text-xs font-mono text-navy-200 mt-0.5">
                        {item.username}
                      </div>
                    </div>
                    <ArrowRight className="w-4 h-4 text-navy-300 group-hover:text-brass-300 shrink-0" />
                  </button>
                ))}
              </div>
            </div>

            <div className="mt-5 text-xs text-navy-200 border-t border-navy-800 pt-3">
              Shivamogga District Police • Station &amp; District Duty Management
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
