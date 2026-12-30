import React, { useEffect, useState, useCallback, useRef } from 'react';
import {
  Calendar,
  Clock,
  Users,
  Bell,
  Activity,
  Award,
  CheckCircle2,
  AlertTriangle,
  ShieldAlert,
  Check,
  MapPin,
} from 'lucide-react';
import { ResponseDesk } from '../../features/incidents/ResponseDesk';
import type { MyDutyItem, LeaveBalance, PersonnelLedger, NotificationItem, LeaveRequest } from '../../types/api';
import { api } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import { useI18n } from '../../i18n';
import { Badge, Button, Card, StatTile, Tabs } from '../../components/ui';
import { todayIst } from '../../utils/date';

type Tab = 'duties' | 'emergencies' | 'leave' | 'ledger' | 'notifications';

const LEAVE_LABELS: Record<string, string> = {
  CL: 'Casual Leave (CL)',
  EL: 'Earned Leave (EL)',
  C_OFF: 'Compensatory Off (C-OFF)',
  COM_LEAVE: 'Commuted Leave',
  W_OFF: 'Weekly Off',
};

const STATE_LABELS: Record<string, string> = {
  PENDING: 'Pending',
  APPROVED: 'Approved',
  REJECTED: 'Rejected',
  CANCELLED: 'Cancelled',
};

const CREDIT_STATE_LABELS: Record<string, string> = {
  ESCROW: 'Available',
  REDEEMED: 'Used',
  EXPIRED: 'Expired',
};

function formatShortDate(iso: string): string {
  if (!iso) return '—';
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00` : iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString('en-IN', { weekday: 'short', day: '2-digit', month: 'short' });
}

function formatDateWithYear(iso: string): string {
  if (!iso) return '—';
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00` : iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' });
}

function formatTimestamp(ts: string): string {
  if (!ts) return '—';
  const d = new Date(ts.includes('T') ? ts : ts.replace(' ', 'T'));
  if (Number.isNaN(d.getTime())) return ts;
  return d.toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' });
}

function notificationCategoryBadge(kind: string): { label: string; tone: 'warning' | 'info' | 'success' | 'danger' | 'neutral' } {
  const k = kind.toUpperCase();
  if (k.startsWith('INCIDENT_')) return { label: 'Emergency', tone: 'danger' };
  if (k.startsWith('LEAVE_')) return { label: 'Leave', tone: k === 'LEAVE_REJECTED' ? 'warning' : 'success' };
  if (k === 'SHORTAGE' || k === 'DOMINO_ALERT') return { label: 'Shortage', tone: 'warning' };
  if (k === 'DUTY_CHANGED') return { label: 'Schedule Update', tone: 'warning' };
  if (k === 'REMINDER') return { label: 'Reminder', tone: 'info' };
  return { label: 'Roster', tone: 'info' };
}

export const MyDutyWorkspace: React.FC = () => {
  const { user } = useAuth();
  const { t } = useI18n();
  const [tab, setTab] = useState<Tab>('duties');
  const [duties, setDuties] = useState<MyDutyItem[]>([]);
  const [balances, setBalances] = useState<LeaveBalance[]>([]);
  const [ledger, setLedger] = useState<PersonnelLedger | null>(null);
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [myLeaves, setMyLeaves] = useState<LeaveRequest[]>([]);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [toast, setToast] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);

  const [leaveForm, setLeaveForm] = useState(() => {
    const today = todayIst();
    return {
      kind: 'CL' as LeaveRequest['kind'],
      from_date: today,
      to_date: today,
      reason: '',
    };
  });

  const pid = user?.personnel_id ?? null;
  const isPersonnel = user?.role === 'PERSONNEL';
  const toastTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    };
  }, []);

  const flash = (kind: 'ok' | 'err', text: string) => {
    setToast({ kind, text });
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    toastTimerRef.current = window.setTimeout(() => setToast(null), 4000);
  };

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [d, b, l, n, lv] = await Promise.all([
        api.getMyDuties().catch(() => []),
        pid ? api.getLeaveBalances(pid).catch(() => []) : Promise.resolve([]),
        pid ? api.getPersonnelLedger(pid).catch(() => null) : Promise.resolve(null),
        api.getNotifications().catch(() => []),
        api.getLeaves().catch(() => []),
      ]);
      setDuties(d);
      setBalances(b);
      setLedger(l);
      setNotifications(n);
      setMyLeaves(pid ? lv.filter((item) => item.personnel_id === pid) : lv);
    } finally {
      setLoading(false);
    }
  }, [pid]);

  useEffect(() => {
    void loadAll();
    const onRefresh = () => {
      void loadAll();
    };
    window.addEventListener('df:refresh', onRefresh);
    return () => window.removeEventListener('df:refresh', onRefresh);
  }, [loadAll]);

  const handleAcknowledgeDuty = async (dutyId: string) => {
    try {
      const res = await api.acknowledgeDuty(dutyId);
      setDuties((prev) =>
        prev.map((d) => (d.id === dutyId ? { ...d, acknowledged_at: res.acknowledged_at } : d)),
      );
      flash('ok', 'Duty assignment acknowledged.');
    } catch (err) {
      flash('err', err instanceof Error ? err.message : 'Unable to acknowledge duty.');
    }
  };

  const handleMarkRead = async (id: string) => {
    try {
      await api.markNotificationRead(id);
      setNotifications((prev) => prev.map((n) => (n.id === id ? { ...n, read: true } : n)));
      window.dispatchEvent(new Event('df:refresh'));
    } catch {
      // ignore transient error
    }
  };

  const handleMarkAllRead = async () => {
    const unreadItems = notifications.filter((n) => !n.read);
    if (unreadItems.length === 0) return;
    await Promise.all(unreadItems.map((n) => api.markNotificationRead(n.id).catch(() => undefined)));
    setNotifications((prev) => prev.map((n) => ({ ...n, read: true })));
    window.dispatchEvent(new Event('df:refresh'));
    flash('ok', 'All alerts marked as read.');
  };

  const handleApplyLeave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!pid) {
      flash('err', 'No personnel profile linked to this account.');
      return;
    }
    if (leaveForm.to_date < leaveForm.from_date) {
      flash('err', 'End date must be on or after the start date.');
      return;
    }
    setSubmitting(true);
    try {
      await api.applyLeave({
        personnel_id: pid,
        ...leaveForm,
      });
      setLeaveForm((f) => ({ ...f, reason: '' }));
      await loadAll();
      flash('ok', 'Leave request submitted and routed to SHO for approval.');
    } catch (err) {
      flash('err', err instanceof Error ? err.message : 'Unable to submit leave request.');
    } finally {
      setSubmitting(false);
    }
  };

  const unreadCount = notifications.filter((n) => !n.read).length;
  const incidentAlerts = notifications.filter(
    (n) => !n.read && String(n.kind).toUpperCase().startsWith('INCIDENT_'),
  ).length;

  const tabs: { key: Tab; label: string; icon: React.ReactNode; badge?: number }[] = [
    { key: 'duties', label: t('nav.myDuties'), icon: <Calendar className="w-3.5 h-3.5" />, badge: duties.length || undefined },
    ...(isPersonnel
      ? [{ key: 'emergencies' as Tab, label: 'Emergencies', icon: <ShieldAlert className="w-3.5 h-3.5" />, badge: incidentAlerts || undefined }]
      : []),
    { key: 'leave', label: t('nav.myLeave'), icon: <Clock className="w-3.5 h-3.5" /> },
    { key: 'ledger', label: t('nav.myLedger'), icon: <Activity className="w-3.5 h-3.5" /> },
    { key: 'notifications', label: t('nav.notifications'), icon: <Bell className="w-3.5 h-3.5" />, badge: unreadCount || undefined },
  ];

  const totalShifts28d = ledger?.history.length ?? 0;
  const actualHours28d = ledger?.hours_28d;
  const escrowCoff = ledger?.coff_credits.filter((c) => c.state === 'ESCROW').length ?? 0;
  const balanceCoff = balances.find((b) => b.kind === 'C_OFF')?.remaining ?? 0;
  const availableCoff = Math.max(escrowCoff, balanceCoff);

  const unackCount = duties.filter((d) => !d.acknowledged_at).length;
  const nightDutyCount = duties.filter((d) => d.shift === 'NIGHT').length;

  return (
    <div className="space-y-4">
      {toast && (
        <div
          className={`rounded-lg px-4 py-2.5 text-xs font-medium flex items-center gap-2 border ${
            toast.kind === 'ok'
              ? 'bg-emerald-50 border-emerald-300 text-emerald-900'
              : 'bg-rose-50 border-rose-300 text-rose-900'
          }`}
        >
          {toast.kind === 'ok' ? (
            <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
          ) : (
            <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0" />
          )}
          {toast.text}
        </div>
      )}

      {/* Compact emergency alert banner when personnel has an active dispatch and isn't already on Emergencies tab */}
      {isPersonnel && incidentAlerts > 0 && tab !== 'emergencies' && (
        <div className="rounded-xl border border-amber-300 bg-amber-50/90 px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs text-amber-950">
          <div className="flex items-center gap-2 font-medium">
            <ShieldAlert className="w-4 h-4 text-amber-700 shrink-0" />
            <span>You have {incidentAlerts} active emergency dispatch alert{incidentAlerts > 1 ? 's' : ''}.</span>
          </div>
          <Button size="sm" variant="primary" onClick={() => setTab('emergencies')}>
            Open Emergency Responses
          </Button>
        </div>
      )}

      {/* Clean horizontal tab bar */}
      <div className="border-b border-slate-200 pb-2.5 overflow-x-auto">
        <Tabs items={tabs} activeKey={tab} onChange={setTab} ariaLabel={t('nav.me')} />
      </div>

      {/* Tab 1: My Duties (7 Days) */}
      {tab === 'duties' && (
        <div className="space-y-4">
          <div className="grid grid-cols-3 gap-3">
            <StatTile
              label="Next 7 Days"
              value={duties.length}
              hint={duties.length === 1 ? 'Scheduled shift' : 'Scheduled shifts'}
              tone="navy"
            />
            <StatTile
              label="Pending Confirmation"
              value={unackCount}
              hint={unackCount > 0 ? 'Tap Acknowledge below' : 'All shifts confirmed'}
              tone={unackCount > 0 ? 'warning' : 'success'}
            />
            <StatTile
              label="Night Shifts"
              value={nightDutyCount}
              hint="In upcoming 7 days"
            />
          </div>

          <Card
            title={t('me.dutiesHeading')}
            subtitle="Published shifts for the next 7 days, including reporting times and partner details."
          >
            {duties.length === 0 ? (
              <div className="py-10 px-4 text-center space-y-1.5">
                <Calendar className="w-7 h-7 text-slate-300 mx-auto" />
                <div className="text-sm font-semibold text-slate-700">
                  {loading ? 'Loading assigned duties…' : 'No upcoming duties scheduled yet'}
                </div>
                {!loading && (
                  <p className="text-xs text-slate-500 max-w-md mx-auto">
                    Your next 7 days of shifts will appear here automatically as soon as your station SHO publishes the weekly roster.
                  </p>
                )}
              </div>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
                {duties.map((d) => {
                  const isNight = d.shift === 'NIGHT';
                  return (
                    <div
                      key={d.id}
                      className={`rounded-xl border p-4 flex flex-col justify-between gap-3 transition-shadow hover:shadow-sm ${
                        isNight
                          ? 'bg-navy-950 text-white border-navy-800'
                          : d.tpl_name.includes('Off') || d.tpl_name.includes('Rest')
                            ? 'bg-emerald-50/60 border-emerald-200'
                            : 'bg-white border-slate-200'
                      }`}
                    >
                      <div>
                        <div className="flex items-center justify-between gap-2 text-xs">
                          <span className={`font-semibold tabular-nums ${isNight ? 'text-navy-100' : 'text-slate-700'}`}>
                            {formatShortDate(d.date)}
                          </span>
                          <div className="flex items-center gap-1">
                            {d.reminder_active && <Badge tone="brass">{t('me.reminder')}</Badge>}
                            {d.changed && <Badge tone="warning">Updated</Badge>}
                            <Badge tone={isNight ? 'navy' : 'neutral'}>
                              {isNight ? 'Night' : 'Day'}
                            </Badge>
                          </div>
                        </div>

                        <div className="text-sm font-bold mt-2">{d.tpl_name}</div>
                        <div className={`text-xs mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 tabular-nums ${isNight ? 'text-navy-200' : 'text-slate-600'}`}>
                          <span className="inline-flex items-center gap-1">
                            <Clock className="w-3.5 h-3.5 shrink-0 opacity-75" />
                            {d.start_t} – {d.end_t}
                          </span>
                          {d.location && (
                            <span className="inline-flex items-center gap-1">
                              <MapPin className="w-3.5 h-3.5 shrink-0 opacity-75" />
                              {d.location}
                            </span>
                          )}
                        </div>
                      </div>

                      <div className={`pt-2.5 border-t flex items-center justify-between gap-2 text-xs ${isNight ? 'border-navy-800' : 'border-slate-100'}`}>
                        {d.partner_label ? (
                          <span className={`inline-flex items-center gap-1 font-medium truncate ${isNight ? 'text-brass-300' : 'text-navy-800'}`}>
                            <Users className="w-3.5 h-3.5 shrink-0" />
                            <span className="truncate">{t('me.partner')}: {d.partner_label}</span>
                          </span>
                        ) : (
                          <span className={isNight ? 'text-navy-300' : 'text-slate-500'}>Solo / Station Duty</span>
                        )}

                        <div className="flex items-center gap-2 shrink-0">
                          {d.acknowledged_at ? (
                            <Badge tone="success">Confirmed</Badge>
                          ) : (
                            <Button size="sm" variant="primary" onClick={() => void handleAcknowledgeDuty(d.id)}>
                              Acknowledge
                            </Button>
                          )}
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </Card>
        </div>
      )}

      {/* Tab 2: Emergencies (PERSONNEL only) */}
      {tab === 'emergencies' && isPersonnel && <ResponseDesk key={user.id} />}

      {/* Tab 3: Leave & Balance */}
      {tab === 'leave' && (
        <div className="space-y-4">
          {/* Full-width balanced 3-column Leave Balance strip */}
          <Card title={t('me.leaveBalance')} subtitle="Remaining leave credits for the current year.">
            {balances.length === 0 ? (
              <div className="py-4 text-xs text-slate-500">
                {loading ? 'Loading leave balances…' : 'No leave balance records found for this year.'}
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                {balances.map((b) => (
                  <div
                    key={b.kind}
                    className="rounded-lg border border-slate-200 bg-slate-50/70 px-4 py-3 flex items-center justify-between gap-3"
                  >
                    <div className="min-w-0">
                      <div className="text-xs font-semibold text-slate-700 truncate">
                        {LEAVE_LABELS[b.kind] ?? b.kind}
                      </div>
                      <div className="text-[11px] text-slate-500 tabular-nums mt-0.5">
                        Used {b.used} of {b.credit} days
                      </div>
                    </div>
                    <div className="text-right shrink-0">
                      <span className="text-2xl font-bold text-navy-900 tabular-nums">{b.remaining}</span>
                      <span className="text-xs text-slate-500 ml-1">d</span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Card>

          {/* Balanced side-by-side Apply Leave + Leave History (above the fold, items-start) */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
            <div className="lg:col-span-5">
              <Card title={t('me.applyLeave')} subtitle="Requests are routed directly to your SHO for review.">
                <form onSubmit={handleApplyLeave} className="space-y-3 text-xs">
                  <div>
                    <label htmlFor="leave-kind" className="font-semibold text-slate-700 block mb-1">
                      Leave Type
                    </label>
                    <select
                      id="leave-kind"
                      value={leaveForm.kind}
                      onChange={(e) => setLeaveForm((f) => ({ ...f, kind: e.target.value as LeaveRequest['kind'] }))}
                      className="w-full rounded-md border border-slate-300 px-2.5 py-2 bg-white"
                    >
                      <option value="CL">Casual Leave (CL)</option>
                      <option value="EL">Earned Leave (EL)</option>
                      <option value="C_OFF">Compensatory Off (C-OFF)</option>
                    </select>
                  </div>
                  <div className="grid grid-cols-2 gap-2.5">
                    <div>
                      <label htmlFor="leave-from" className="font-semibold text-slate-700 block mb-1">
                        From
                      </label>
                      <input
                        id="leave-from"
                        type="date"
                        value={leaveForm.from_date}
                        onChange={(e) => setLeaveForm((f) => ({ ...f, from_date: e.target.value }))}
                        className="w-full rounded-md border border-slate-300 px-2.5 py-2 tabular-nums"
                        required
                      />
                    </div>
                    <div>
                      <label htmlFor="leave-to" className="font-semibold text-slate-700 block mb-1">
                        To
                      </label>
                      <input
                        id="leave-to"
                        type="date"
                        value={leaveForm.to_date}
                        onChange={(e) => setLeaveForm((f) => ({ ...f, to_date: e.target.value }))}
                        className="w-full rounded-md border border-slate-300 px-2.5 py-2 tabular-nums"
                        required
                      />
                    </div>
                  </div>
                  <div>
                    <label htmlFor="leave-reason" className="font-semibold text-slate-700 block mb-1">
                      Reason
                    </label>
                    <textarea
                      id="leave-reason"
                      rows={2}
                      required
                      value={leaveForm.reason}
                      onChange={(e) => setLeaveForm((f) => ({ ...f, reason: e.target.value }))}
                      className="w-full rounded-md border border-slate-300 px-2.5 py-2"
                      placeholder="Brief reason for leave request…"
                    />
                  </div>
                  <Button type="submit" variant="primary" disabled={submitting} className="w-full">
                    {submitting ? 'Submitting…' : 'Submit Leave Request'}
                  </Button>
                </form>
              </Card>
            </div>

            <div className="lg:col-span-7">
              <Card
                title="My Leave History"
                subtitle={myLeaves.length > 0 ? `${myLeaves.length} request${myLeaves.length > 1 ? 's' : ''} recorded` : undefined}
              >
                {myLeaves.length === 0 ? (
                  <div className="py-8 text-center text-xs text-slate-500">
                    No leave requests submitted yet.
                  </div>
                ) : (
                  <div className="divide-y divide-slate-100">
                    {myLeaves.map((lv) => (
                      <div key={lv.id} className="py-3 first:pt-0 last:pb-0 flex items-start justify-between gap-3 text-xs">
                        <div className="min-w-0">
                          <div className="font-semibold text-navy-900">
                            {LEAVE_LABELS[lv.kind] ?? lv.kind}
                          </div>
                          <div className="text-slate-600 tabular-nums mt-0.5">
                            {formatDateWithYear(lv.from_date)} → {formatDateWithYear(lv.to_date)} ({lv.days}d)
                          </div>
                          {lv.reason && (
                            <div className="text-slate-500 mt-0.5 break-words">{lv.reason}</div>
                          )}
                        </div>
                        <Badge
                          tone={
                            lv.state === 'APPROVED'
                              ? 'success'
                              : lv.state === 'REJECTED'
                                ? 'danger'
                                : 'warning'
                          }
                        >
                          {STATE_LABELS[lv.state] ?? lv.state}
                        </Badge>
                      </div>
                    ))}
                  </div>
                )}
              </Card>
            </div>
          </div>
        </div>
      )}

      {/* Tab 4: My Workload */}
      {tab === 'ledger' &&
        (!ledger ? (
          <Card title="My Workload">
            <div className="py-8 text-center text-xs text-slate-500">
              {loading ? 'Loading workload ledger…' : 'No duty load data available for this account.'}
            </div>
          </Card>
        ) : (
          <div className="space-y-4">
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
              <StatTile
                label="28-Day Duty Load"
                value={`${ledger.su_28d.toFixed(1)} pts`}
                hint={
                  actualHours28d != null && actualHours28d > 0
                    ? `${totalShifts28d} shifts · ${actualHours28d.toFixed(1)} hrs`
                    : `${totalShifts28d} shifts logged`
                }
                tone="navy"
              />
              <StatTile
                label="Station Average"
                value={`${ledger.station_median_su.toFixed(1)} pts`}
                hint={ledger.su_28d <= ledger.station_median_su ? 'At or below average' : 'Above station average'}
              />
              <StatTile
                label="Night Shifts (28d)"
                value={ledger.nights_28d}
                hint={`Consecutive nights: ${ledger.consec_nights}`}
              />
              <StatTile
                label="Compensatory Offs"
                value={availableCoff}
                hint="Available to redeem"
                tone="success"
                icon={<Award className="w-4 h-4 text-emerald-600" />}
              />
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
              <div className="lg:col-span-4">
                <Card title="Compensatory Off Credits">
                  {ledger.coff_credits.length === 0 ? (
                    <div className="py-5 text-center text-xs text-slate-500 space-y-1">
                      <div>
                        {balanceCoff > 0
                          ? `${balanceCoff} C-OFF day${balanceCoff > 1 ? 's' : ''} available in your leave balance.`
                          : 'No compensatory off credits recorded.'}
                      </div>
                      <p className="text-[11px] text-slate-400">
                        Holiday or extended-shift credits appear here once earned.
                      </p>
                    </div>
                  ) : (
                    <div className="space-y-2">
                      {ledger.coff_credits.map((c) => (
                        <div key={c.id} className="border border-slate-200 rounded-lg p-3 flex items-center justify-between gap-2 text-xs">
                          <div className="min-w-0">
                            <div className="font-semibold text-navy-900">Earned {formatDateWithYear(c.earned_on)}</div>
                            {c.source_note && <div className="text-slate-600 text-[11px] truncate">{c.source_note}</div>}
                            <div className="text-[11px] text-slate-500 mt-0.5">
                              Valid until {formatDateWithYear(c.expires_on)}
                            </div>
                          </div>
                          <Badge tone={c.state === 'ESCROW' ? 'success' : 'neutral'}>
                            {CREDIT_STATE_LABELS[c.state] ?? c.state}
                          </Badge>
                        </div>
                      ))}
                    </div>
                  )}
                </Card>
              </div>

              <div className="lg:col-span-8">
                <Card
                  title="Recent Duty Log (28 Days)"
                  subtitle={`${ledger.history.length} shift${ledger.history.length === 1 ? '' : 's'} logged`}
                  bodyClassName="p-0"
                >
                  {ledger.history.length === 0 ? (
                    <div className="py-8 text-center text-xs text-slate-500">
                      No recent duty entries found.
                    </div>
                  ) : (
                    <div className="overflow-x-auto max-h-80 overflow-y-auto">
                      <table className="w-full text-xs text-left">
                        <thead className="sticky top-0 z-10 bg-slate-50 text-slate-600 uppercase text-[10px] border-b border-slate-200">
                          <tr>
                            <th className="py-2.5 px-4">Date</th>
                            <th className="py-2.5 px-4">Duty / Shift</th>
                            <th className="py-2.5 px-4 text-right">Load</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 tabular-nums">
                          {ledger.history.map((h, i) => {
                            const dutyMentionsNight = /night/i.test(h.duty);
                            return (
                              <tr key={`${h.date}-${i}`} className="hover:bg-slate-50/80">
                                <td className="py-2.5 px-4 text-slate-600 whitespace-nowrap">
                                  {formatDateWithYear(h.date)}
                                </td>
                                <td className="py-2.5 px-4">
                                  <span className="font-semibold text-navy-900">{h.duty}</span>
                                  {h.is_night && !dutyMentionsNight && (
                                    <Badge tone="navy" className="ml-2">
                                      Night
                                    </Badge>
                                  )}
                                </td>
                                <td className="py-2.5 px-4 text-right font-semibold text-navy-900 whitespace-nowrap">
                                  {h.su.toFixed(1)} pts
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}
                </Card>
              </div>
            </div>
          </div>
        ))}

      {/* Tab 5: Alerts / Notifications */}
      {tab === 'notifications' && (
        <Card
          title={t('me.notifications')}
          subtitle={unreadCount > 0 ? `${unreadCount} unread alert${unreadCount > 1 ? 's' : ''}` : 'All caught up'}
          actions={
            unreadCount > 0 ? (
              <Button size="sm" variant="secondary" onClick={() => void handleMarkAllRead()}>
                <Check className="w-3.5 h-3.5" />
                Mark all read
              </Button>
            ) : undefined
          }
        >
          {notifications.length === 0 ? (
            <div className="py-8 text-center text-xs text-slate-500">No alerts yet.</div>
          ) : (
            <div className="divide-y divide-slate-100">
              {notifications.map((n) => {
                const cat = notificationCategoryBadge(n.kind);
                return (
                  <div
                    key={n.id}
                    className={`py-3 px-2 -mx-2 rounded-lg flex items-start justify-between gap-3 text-xs transition-colors ${
                      n.read ? 'opacity-80' : 'bg-sky-50/50'
                    }`}
                  >
                    <div className="flex items-start gap-2.5 min-w-0">
                      <span
                        className={`mt-1.5 w-2 h-2 rounded-full shrink-0 ${
                          n.read ? 'bg-slate-300' : 'bg-sky-600'
                        }`}
                        aria-hidden="true"
                      />
                      <div className="min-w-0">
                        <div className="font-semibold text-navy-900 flex flex-wrap items-center gap-2">
                          <span>{n.title}</span>
                          <Badge tone={cat.tone}>{cat.label}</Badge>
                        </div>
                        {n.body && <p className="text-slate-600 mt-0.5 break-words">{n.body}</p>}
                      </div>
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                      <span className="text-[11px] text-slate-500 tabular-nums whitespace-nowrap">
                        {formatTimestamp(n.created_at)}
                      </span>
                      {!n.read && (
                        <Button size="sm" variant="ghost" onClick={() => void handleMarkRead(n.id)}>
                          Mark read
                        </Button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </Card>
      )}
    </div>
  );
};
