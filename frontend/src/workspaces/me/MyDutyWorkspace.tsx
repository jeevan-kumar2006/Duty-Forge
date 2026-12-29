import { ResponseDesk } from '../../features/incidents/ResponseDesk';
import React, { useEffect, useState } from 'react';
import {
  Calendar,
  Clock,
  Users,
  Bell,
  Activity,
  Award,
  CheckCircle2,
} from 'lucide-react';
import type { MyDutyItem, LeaveBalance, PersonnelLedger, NotificationItem, LeaveRequest } from '../../types/api';
import { api } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import { useI18n } from '../../i18n';
import { Badge, Button, Card, StatTile } from '../../components/ui';

type Tab = 'duties' | 'leave' | 'ledger' | 'notifications';

export const MyDutyWorkspace: React.FC = () => {
  const { user } = useAuth();
  const { t } = useI18n();
  const [tab, setTab] = useState<Tab>('duties');
  const [duties, setDuties] = useState<MyDutyItem[]>([]);
  const [balances, setBalances] = useState<LeaveBalance[]>([]);
  const [ledger, setLedger] = useState<PersonnelLedger | null>(null);
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [myLeaves, setMyLeaves] = useState<LeaveRequest[]>([]);
  const [toast, setToast] = useState<string | null>(null);

  const [leaveForm, setLeaveForm] = useState({
    kind: 'CL' as LeaveRequest['kind'],
    from_date: '2026-08-04',
    to_date: '2026-08-04',
    reason: '',
  });

  const pid = user?.personnel_id ?? 'p-1823';

  useEffect(() => {
    Promise.all([
      api.getMyDuties(),
      api.getLeaveBalances(pid),
      api.getPersonnelLedger(pid),
      api.getNotifications(),
      api.getLeaves(),
    ]).then(([d, b, l, n, lv]) => {
      setDuties(d);
      setBalances(b);
      setLedger(l);
      setNotifications(n);
      setMyLeaves(lv);
    });
  }, [pid]);

  const handleApplyLeave = async (e: React.FormEvent) => {
    e.preventDefault();
    const created = await api.applyLeave({
      personnel_id: pid,
      ...leaveForm,
    });
    setMyLeaves((prev) => [created, ...prev]);
    setLeaveForm({ ...leaveForm, reason: '' });
    setToast('Leave request submitted (PENDING) and routed to SHO.');
    setTimeout(() => setToast(null), 3500);
  };

  const tabs: { key: Tab; label: string; icon: React.ReactNode }[] = [
    { key: 'duties', label: t('nav.myDuties'), icon: <Calendar className="w-3.5 h-3.5" /> },
    { key: 'leave', label: t('nav.myLeave'), icon: <Clock className="w-3.5 h-3.5" /> },
    { key: 'ledger', label: t('nav.myLedger'), icon: <Activity className="w-3.5 h-3.5" /> },
    { key: 'notifications', label: t('nav.notifications'), icon: <Bell className="w-3.5 h-3.5" /> },
  ];

  return (
    <div className="space-y-4">
      {user?.role === 'PERSONNEL' && <ResponseDesk key={user.id} />}
      {toast && (
        <div className="bg-emerald-50 border border-emerald-300 text-emerald-900 rounded-lg px-4 py-2 text-xs font-medium flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 text-emerald-600" />
          {toast}
        </div>
      )}

      <div className="flex flex-wrap gap-1.5 border-b border-slate-200 pb-2">
        {tabs.map((item) => (
          <button
            key={item.key}
            onClick={() => setTab(item.key)}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-semibold ${
              tab === item.key
                ? 'bg-navy-900 text-white'
                : 'bg-white border border-slate-200 text-slate-700 hover:bg-slate-50'
            }`}
          >
            {item.icon}
            {item.label}
          </button>
        ))}
      </div>

      {tab === 'duties' && (
        <Card title={t('me.dutiesHeading')} subtitle="Published personal schedule with partner assignments & T-2h reminders.">
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
            {duties.map((d) => (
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
                    {d.changed && <Badge tone="warning">UPDATED</Badge>}
                    <Badge tone={d.shift === 'NIGHT' ? 'navy' : 'neutral'}>{d.shift}</Badge>
                  </div>
                </div>
                <div className="text-sm font-bold mt-2">{d.tpl_name}</div>
                <div className={`text-xs mt-1 tabular-nums ${d.shift === 'NIGHT' ? 'text-navy-200' : 'text-slate-600'}`}>
                  {d.start_t} – {d.end_t} • {d.location}
                </div>
                <div className="mt-3 pt-2 border-t border-slate-200/30 flex items-center justify-between text-xs">
                  {d.partner_label ? (
                    <span className={`inline-flex items-center gap-1 font-medium ${d.shift === 'NIGHT' ? 'text-brass-300' : 'text-navy-800'}`}>
                      <Users className="w-3.5 h-3.5" />
                      {t('me.partner')}: {d.partner_label}
                    </span>
                  ) : (
                    <span className="opacity-60">Solo / Desk</span>
                  )}
                  <span className="font-mono font-semibold tabular-nums">{d.strain_su.toFixed(2)} SU</span>
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}

      {tab === 'leave' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          <div className="lg:col-span-5 space-y-4">
            <Card title={t('me.leaveBalance')}>
              <div className="grid grid-cols-2 gap-2.5">
                {balances.map((b) => (
                  <div key={b.kind} className="border border-slate-200 rounded-lg p-3 bg-slate-50">
                    <div className="text-[11px] font-bold text-slate-500">{b.kind}</div>
                    <div className="text-2xl font-bold text-navy-900 tabular-nums mt-0.5">{b.remaining}</div>
                    <div className="text-[10px] text-slate-500 tabular-nums">
                      Used {b.used} / {b.credit}
                    </div>
                  </div>
                ))}
              </div>
            </Card>
            <Card title={t('me.applyLeave')}>
              <form onSubmit={handleApplyLeave} className="space-y-3 text-xs">
                <div>
                  <label className="font-semibold text-slate-700 block mb-1">Leave Type</label>
                  <select
                    value={leaveForm.kind}
                    onChange={(e) => setLeaveForm((f) => ({ ...f, kind: e.target.value as LeaveRequest['kind'] }))}
                    className="w-full rounded border border-slate-300 px-2.5 py-1.5 bg-white"
                  >
                    <option value="CL">CL (Casual Leave)</option>
                    <option value="EL">EL (Earned Leave)</option>
                    <option value="C_OFF">C-OFF (Compensatory Off Escrow)</option>
                  </select>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="font-semibold text-slate-700 block mb-1">From</label>
                    <input
                      type="date"
                      value={leaveForm.from_date}
                      onChange={(e) => setLeaveForm((f) => ({ ...f, from_date: e.target.value }))}
                      className="w-full rounded border border-slate-300 px-2 py-1.5"
                    />
                  </div>
                  <div>
                    <label className="font-semibold text-slate-700 block mb-1">To</label>
                    <input
                      type="date"
                      value={leaveForm.to_date}
                      onChange={(e) => setLeaveForm((f) => ({ ...f, to_date: e.target.value }))}
                      className="w-full rounded border border-slate-300 px-2 py-1.5"
                    />
                  </div>
                </div>
                <div>
                  <label className="font-semibold text-slate-700 block mb-1">Reason</label>
                  <textarea
                    rows={2}
                    required
                    value={leaveForm.reason}
                    onChange={(e) => setLeaveForm((f) => ({ ...f, reason: e.target.value }))}
                    className="w-full rounded border border-slate-300 px-2.5 py-1.5"
                    placeholder="Reason for leave request..."
                  />
                </div>
                <Button type="submit" variant="primary" className="w-full">
                  Submit Leave Request
                </Button>
              </form>
            </Card>
          </div>
          <div className="lg:col-span-7">
            <Card title="Leave Request History">
              <div className="space-y-2.5">
                {myLeaves.map((lv) => (
                  <div key={lv.id} className="border border-slate-200 rounded-lg p-3 flex items-center justify-between gap-2 text-xs">
                    <div>
                      <div className="font-semibold text-navy-900">
                        {lv.kind} • {lv.from_date} → {lv.to_date} ({lv.days}d)
                      </div>
                      <div className="text-slate-500 mt-0.5">{lv.reason}</div>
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
                      {lv.state}
                    </Badge>
                  </div>
                ))}
              </div>
            </Card>
          </div>
        </div>
      )}

      {tab === 'ledger' && ledger && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            <StatTile label="My 28-Day Strain" value={`${ledger.su_28d.toFixed(1)} SU`} tone="navy" />
            <StatTile label={t('me.stationMedian')} value={`${ledger.station_median_su.toFixed(1)} SU`} />
            <StatTile label={t('me.nightsCount')} value={ledger.nights_28d} hint={`Consecutive: ${ledger.consec_nights}`} />
            <StatTile
              label={t('me.coffEscrow')}
              value={ledger.coff_credits.filter((c) => c.state === 'ESCROW').length}
              tone="success"
              icon={<Award className="w-4 h-4 text-emerald-600" />}
            />
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <Card title="C-OFF Escrow Credits">
              <div className="space-y-2">
                {ledger.coff_credits.map((c) => (
                  <div key={c.id} className="border border-slate-200 rounded-md p-3 flex items-center justify-between text-xs">
                    <div>
                      <div className="font-semibold text-navy-900">Earned {c.earned_on}</div>
                      <div className="text-slate-500 text-[11px]">{c.source_note}</div>
                      <div className="text-[10px] text-slate-400 mt-0.5">
                        {t('me.expires')}: {c.expires_on}
                      </div>
                    </div>
                    <Badge tone={c.state === 'ESCROW' ? 'success' : 'neutral'}>{c.state}</Badge>
                  </div>
                ))}
              </div>
            </Card>
            <Card title="Recent Strain History">
              <div className="divide-y divide-slate-100 text-xs">
                {ledger.history.map((h, i) => (
                  <div key={i} className="py-2 flex items-center justify-between">
                    <div>
                      <span className="font-mono text-slate-500 mr-2">{h.date}</span>
                      <span className="font-semibold text-navy-900">{h.duty}</span>
                      {h.is_night && <Badge tone="navy" className="ml-1.5 text-[9px]">NIGHT ×1.25</Badge>}
                    </div>
                    <span className="font-bold tabular-nums">{h.su.toFixed(2)} SU</span>
                  </div>
                ))}
              </div>
            </Card>
          </div>
        </div>
      )}

      {tab === 'notifications' && (
        <Card title={t('me.notifications')}>
          <div className="divide-y divide-slate-100">
            {notifications.map((n) => (
              <div key={n.id} className="py-3 flex items-start justify-between gap-3 text-xs">
                <div>
                  <div className="font-semibold text-navy-900 flex items-center gap-2">
                    {n.title}
                    <Badge tone={n.kind === 'DOMINO_ALERT' ? 'danger' : n.kind === 'SHORTAGE' ? 'warning' : 'info'}>
                      {n.kind}
                    </Badge>
                  </div>
                  <p className="text-slate-600 mt-0.5">{n.body}</p>
                </div>
                <span className="text-[11px] text-slate-400 whitespace-nowrap">{n.created_at}</span>
              </div>
            ))}
          </div>
        </Card>
      )}
    </div>
  );
};
