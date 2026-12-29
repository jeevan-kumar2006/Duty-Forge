import { ResponseDesk } from '../../features/incidents/ResponseDesk';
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
} from 'lucide-react';
import type { MyDutyItem, LeaveBalance, PersonnelLedger, NotificationItem, LeaveRequest } from '../../types/api';
import { api } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import { useI18n } from '../../i18n';
import { Badge, Button, Card, StatTile, Tabs } from '../../components/ui';
import { DEMO_MY_DUTIES } from '../../api/demoData';
import { addDaysIso, todayIst } from '../../utils/date';

type Tab = 'duties' | 'leave' | 'ledger' | 'notifications';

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

export const MyDutyWorkspace: React.FC<{
  notifications: NotificationItem[];
  onMarkRead: (id:string) => void;
}> = ({ notifications, onMarkRead }) => {
  const { user, offlineDemo } = useAuth();
  const { t, lang } = useI18n();
  const kn = lang === 'kn';
  const [tab, setTab] = useState<Tab>('duties');
  const [duties, setDuties] = useState<MyDutyItem[]>([]);
  const [balances, setBalances] = useState<LeaveBalance[]>([]);
  const [ledger, setLedger] = useState<PersonnelLedger | null>(null);
  const [preview, setPreview] = useState(false);
  const [dutyError, setDutyError] = useState(false);
  const requestId = useRef(0);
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
    const current = ++requestId.current;
    setLoading(true);
    try {
      const [d, b, l, lv] = await Promise.all([
        api.getMyDuties().catch(() => null),
        pid ? api.getLeaveBalances(pid).catch(() => []) : Promise.resolve([]),
        pid ? api.getPersonnelLedger(pid).catch(() => null) : Promise.resolve(null),
        api.getLeaves().catch(() => []),
      ]);
      if (current !== requestId.current) return;
      setDutyError(d === null);
      if (d !== null) setDuties(d);
      if (d?.length) setPreview(false);
      setBalances(b);
      setLedger(l);
      setMyLeaves(pid ? lv.filter((item) => item.personnel_id === pid) : lv);
    } finally {
      if (current === requestId.current) setLoading(false);
    }
  }, [pid]);

  useEffect(() => {
    loadAll();
    const onRefresh = () => { void loadAll(); };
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

  const tabs: { key: Tab; label: string; icon: React.ReactNode }[] = [
    { key: 'duties', label: t('nav.myDuties'), icon: <Calendar className="w-3.5 h-3.5" /> },
    { key: 'leave', label: t('nav.myLeave'), icon: <Clock className="w-3.5 h-3.5" /> },
    { key: 'ledger', label: t('nav.myLedger'), icon: <Activity className="w-3.5 h-3.5" /> },
    { key: 'notifications', label: t('nav.notifications'), icon: <Bell className="w-3.5 h-3.5" /> },
  ];

  const sample = offlineDemo || (preview && duties.length === 0 && !dutyError);
  const today = todayIst();
  const visibleDuties = sample
    ? DEMO_MY_DUTIES.map((d, i) => ({ ...d, date: addDaysIso(today, i) }))
    : duties;
  const recent = (ledger?.history ?? []).filter(h => h.date >= addDaysIso(today, -27) && h.date <= today);
  const availableCoff = ledger?.coff_credits.filter((c) => c.state === 'ESCROW' && c.expires_on >= today).length ?? 0;

  return (
    <div className="space-y-4">
      {user?.role === 'PERSONNEL' && <ResponseDesk key={user.id} />}
      {toast && (
        <div
          className={`rounded-lg px-4 py-2 text-xs font-medium flex items-center gap-2 border ${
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

      <div className="border-b border-slate-200 pb-2">
        <Tabs items={tabs} activeKey={tab} onChange={setTab} ariaLabel={t('nav.me')} />
      </div>

      {tab === 'duties' && (
        <Card title={t('me.dutiesHeading')} subtitle="Your upcoming published shifts, timings, and partner details.">
          {sample && <div className="mb-3 rounded-md bg-amber-50 text-amber-950 p-3 text-sm flex items-center justify-between gap-3">
            <span>{kn ? 'ಮಾದರಿ ವಾರ • ನಿಜವಾದ ಕರ್ತವ್ಯಗಳಲ್ಲ' : 'Sample week · These are fictional duties for demonstration only.'}</span>
            {!offlineDemo && <button className="underline" onClick={()=>setPreview(false)}>{kn ? 'ಮುಚ್ಚಿ' : 'Exit preview'}</button>}
          </div>}
          {dutyError ? (
            <div role="alert" className="py-4 text-sm text-red-800">Could not refresh duties. <button className="underline" onClick={()=>void loadAll()}>Retry</button></div>
          ) : visibleDuties.length === 0 ? (
            <div className="py-8 text-center text-sm text-slate-600">
              {loading ? 'Loading assigned duties...' : <>
                <p>{kn ? 'ಮುಂದಿನ ಏಳು ದಿನಗಳಿಗೆ ಕರ್ತವ್ಯ ಪ್ರಕಟವಾಗಿಲ್ಲ.' : 'No published duties for the next seven days.'}</p>
                <button className="mt-3 font-semibold text-teal-800 underline" onClick={()=>setPreview(true)}>
                  {kn ? 'ಮಾದರಿ ವಾರ ವೀಕ್ಷಿಸಿ' : 'Preview a sample week'}
                </button>
              </>}
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
              {visibleDuties.map((d) => (
                <div
                  key={d.id}
                  className={`border rounded-lg p-3.5 ${
                    d.shift === 'NIGHT'
                      ? 'bg-navy-950 text-white border-navy-800'
                      : d.tpl_name.includes('Off') || d.tpl_name.includes('Rest')
                        ? 'bg-emerald-50/50 border-emerald-200'
                        : 'bg-white border-slate-200'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2 text-xs">
                    <span className="font-mono font-semibold tabular-nums">{d.date}</span>
                    <div className="flex items-center gap-1">
                      {d.reminder_active && <Badge tone="brass">{t('me.reminder')}</Badge>}
                      {d.changed && <Badge tone="warning">Updated</Badge>}
                      <Badge tone={d.shift === 'NIGHT' ? 'navy' : 'neutral'}>
                        {d.shift === 'NIGHT' ? 'Night' : 'Day'}
                      </Badge>
                    </div>
                  </div>
                  <div className="text-sm font-bold mt-2">{d.tpl_name}</div>
                  <div className={`text-xs mt-1 tabular-nums ${d.shift === 'NIGHT' ? 'text-navy-200' : 'text-slate-600'}`}>
                    {d.start_t} – {d.end_t} • {d.location}
                  </div>
                  <div className="mt-3 pt-2 border-t border-slate-200/30 flex items-center justify-between gap-2 text-xs">
                    {d.partner_label ? (
                      <span className={`inline-flex items-center gap-1 font-medium ${d.shift === 'NIGHT' ? 'text-brass-300' : 'text-navy-800'}`}>
                        <Users className="w-3.5 h-3.5" />
                        {t('me.partner')}: {d.partner_label}
                      </span>
                    ) : (
                      <span className="opacity-70">Solo / Station Duty</span>
                    )}
                    <div className="flex items-center gap-2">
                      {sample ? <Badge tone="neutral">Demo</Badge> : d.acknowledged_at ? (
                        <Badge tone="success">Acknowledged</Badge>
                      ) : (
                        <Button size="sm" variant="primary" onClick={() => handleAcknowledgeDuty(d.id)}>
                          Acknowledge
                        </Button>
                      )}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </Card>
      )}

      {tab === 'leave' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          <div className="lg:col-span-5 space-y-4">
            <Card title={t('me.leaveBalance')}>
              {balances.length === 0 ? (
                <div className="py-4 text-xs text-slate-500">
                  {loading ? 'Loading leave balances...' : 'No leave balance records found for this year.'}
                </div>
              ) : (
                <div className="grid grid-cols-2 gap-2.5">
                  {balances.map((b) => (
                    <div key={b.kind} className="border border-slate-200 rounded-lg p-3 bg-slate-50">
                      <div className="text-[11px] font-semibold text-slate-600 truncate">
                        {LEAVE_LABELS[b.kind] ?? b.kind}
                      </div>
                      <div className="text-2xl font-bold text-navy-900 tabular-nums mt-0.5">
                        {b.remaining}
                        <span className="text-xs font-normal text-slate-500 ml-1">days</span>
                      </div>
                      <div className="text-[10px] text-slate-500 tabular-nums">
                        Used {b.used} of {b.credit}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </Card>
            <Card title={t('me.applyLeave')}>
              <form onSubmit={handleApplyLeave} className="space-y-3 text-xs">
                <div>
                  <label htmlFor="leave-kind" className="font-semibold text-slate-700 block mb-1">Leave Type</label>
                  <select
                    id="leave-kind"
                    value={leaveForm.kind}
                    onChange={(e) => setLeaveForm((f) => ({ ...f, kind: e.target.value as LeaveRequest['kind'] }))}
                    className="w-full rounded border border-slate-300 px-2.5 py-2 bg-white"
                  >
                    <option value="CL">Casual Leave (CL)</option>
                    <option value="EL">Earned Leave (EL)</option>
                    <option value="C_OFF">Compensatory Off (C-OFF)</option>
                  </select>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label htmlFor="leave-from" className="font-semibold text-slate-700 block mb-1">From</label>
                    <input
                      id="leave-from"
                      type="date"
                      value={leaveForm.from_date}
                      onChange={(e) => setLeaveForm((f) => ({ ...f, from_date: e.target.value }))}
                      className="w-full rounded border border-slate-300 px-2.5 py-2"
                      required
                    />
                  </div>
                  <div>
                    <label htmlFor="leave-to" className="font-semibold text-slate-700 block mb-1">To</label>
                    <input
                      id="leave-to"
                      type="date"
                      value={leaveForm.to_date}
                      onChange={(e) => setLeaveForm((f) => ({ ...f, to_date: e.target.value }))}
                      className="w-full rounded border border-slate-300 px-2.5 py-2"
                      required
                    />
                  </div>
                </div>
                <div>
                  <label htmlFor="leave-reason" className="font-semibold text-slate-700 block mb-1">Reason</label>
                  <textarea
                    id="leave-reason"
                    rows={2}
                    required
                    value={leaveForm.reason}
                    onChange={(e) => setLeaveForm((f) => ({ ...f, reason: e.target.value }))}
                    className="w-full rounded border border-slate-300 px-2.5 py-2"
                    placeholder="Reason for leave request..."
                  />
                </div>
                <Button type="submit" variant="primary" disabled={submitting} className="w-full">
                  {submitting ? 'Submitting...' : 'Submit Leave Request'}
                </Button>
              </form>
            </Card>
          </div>
          <div className="lg:col-span-7">
            <Card title="My Leave History">
              {myLeaves.length === 0 ? (
                <div className="py-8 text-center text-xs text-slate-500">
                  No leave requests submitted yet.
                </div>
              ) : (
                <div className="space-y-2.5">
                  {myLeaves.map((lv) => (
                    <div key={lv.id} className="border border-slate-200 rounded-lg p-3 flex items-center justify-between gap-2 text-xs">
                      <div className="min-w-0">
                        <div className="font-semibold text-navy-900 tabular-nums">
                          {LEAVE_LABELS[lv.kind] ?? lv.kind} • {lv.from_date} → {lv.to_date} ({lv.days}d)
                        </div>
                        <div className="text-slate-500 mt-0.5 break-words">{lv.reason || '—'}</div>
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
      )}

      {tab === 'ledger' && (
        !ledger ? (
          <Card title="My Workload">
            <div className="py-8 text-center text-xs text-slate-500">
              {loading ? 'Loading workload ledger...' : 'No duty load data available for this account.'}
            </div>
          </Card>
        ) : (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3">
              <StatTile
                label={kn ? 'ರಾತ್ರಿ ಪಾಳಿ' : 'Night shifts'}
                value={recent.reduce((sum, h) => sum + (h.nights ?? Number(h.is_night)), 0)}
                hint={kn ? 'ಕಳೆದ 28 ದಿನಗಳಲ್ಲಿ' : 'Recorded in the past 28 days'}
              />
              <StatTile
                label="Compensatory Offs"
                value={availableCoff}
                hint="Available to redeem"
                tone="success"
                icon={<Award className="w-4 h-4 text-emerald-600" />}
              />
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <Card title="Compensatory Off Credits">
                {ledger.coff_credits.length === 0 ? (
                  <div className="py-6 text-center text-xs text-slate-500">
                    No compensatory off credits recorded.
                  </div>
                ) : (
                  <div className="space-y-2">
                    {ledger.coff_credits.map((c) => (
                      <div key={c.id} className="border border-slate-200 rounded-md p-3 flex items-center justify-between gap-2 text-xs">
                        <div className="min-w-0">
                          <div className="font-semibold text-navy-900">Earned on {c.earned_on}</div>
                          <div className="text-slate-600 text-xs truncate">{c.source_note}</div>
                          <div className="text-xs text-slate-600 mt-0.5">
                            Valid until: {c.expires_on}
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
              <Card title="Recent Duty Log (28 Days)" bodyClassName="p-0">
                {recent.length === 0 ? (
                  <div className="py-6 text-center text-xs text-slate-500">
                    No recent duty entries found.
                  </div>
                ) : (
                  <div className="overflow-x-auto max-h-72 overflow-y-auto">
                    <table className="w-full text-xs text-left">
                      <thead className="bg-slate-50 text-slate-600 uppercase text-[10px] border-b border-slate-200">
                        <tr>
                          <th className="py-2 px-3">Date</th>
                          <th className="py-2 px-3">Duty / Shift</th>

                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 tabular-nums">
                        {recent.slice().reverse().map((h, i) => (
                          <tr key={i} className="hover:bg-slate-50">
                            <td className="py-2 px-3 font-mono text-slate-500 whitespace-nowrap">{h.date}</td>
                            <td className="py-2 px-3">
                              <span className="font-semibold text-navy-900">{h.duty}</span>
                              {h.is_night && (
                                <Badge tone="navy" className="ml-1.5">
                                  Night
                                </Badge>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </Card>
            </div>
          </div>
        )
      )}

      {tab === 'notifications' && (
        <Card title={t('me.notifications')}>
          {notifications.length === 0 ? (
            <div className="py-8 text-center text-xs text-slate-500">No notifications yet.</div>
          ) : (
            <div className="divide-y divide-slate-100">
              {notifications.map((n) => (
                <div key={n.id} className={`p-3 flex flex-wrap items-start justify-between gap-3 text-xs ${n.read ? "" : n.important ? "bg-red-50" : "bg-teal-50"}`}>
                  <div>
                    <div className="font-semibold text-navy-900 flex items-center gap-2">
                      {n.title}
                      <Badge tone={n.kind === 'SHORTAGE' ? 'warning' : 'info'}>
                        {n.kind.replace(/_/g, ' ')}
                      </Badge>
                    </div>
                    <p className="text-slate-600 mt-0.5 break-words">{n.body}</p>
                    {!n.read && <button onClick={()=>onMarkRead(n.id)} className="mt-2 text-teal-800 underline font-semibold">{kn ? 'ಓದಲಾಗಿದೆ' : 'Mark as read'}</button>}
                  </div>
                  <span className="text-xs text-slate-600 whitespace-nowrap">{n.created_at}</span>
                </div>
              ))}
            </div>
          )}
        </Card>
      )}
    </div>
  );
};
