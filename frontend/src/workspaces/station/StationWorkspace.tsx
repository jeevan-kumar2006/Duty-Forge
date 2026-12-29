import { ResponseDesk } from '../../features/incidents/ResponseDesk';
import React, { useState, useEffect, useCallback } from 'react';
import {
  Users,
  Upload,
  Plus,
  ClipboardCheck,
  AlertTriangle,
  CheckCircle2,
  Send,
  CalendarClock,
  Pin,
  ShieldAlert,
  LayoutDashboard,
} from 'lucide-react';
import type {
  StationBoard,
  Personnel,
  BroadcastItem,
  DutyStatus,
  Rank,
  Gender,
  Cadre,
} from '../../types/api';
import { api } from '../../api/client';
import { useI18n } from '../../i18n';
import { useAuth } from '../../context/AuthContext';
import { BalabalaBoard } from '../../board/BalabalaBoard';
import { Badge, Button, Card, Modal } from '../../components/ui';

type Tab = 'board' | 'personnel' | 'rollcall' | 'status' | 'drift' | 'broadcasts';

interface StationWorkspaceProps {
  stationId: number;
  initialTab?: Tab;
  onTriggerDomino?: () => void;
}

export const StationWorkspace: React.FC<StationWorkspaceProps> = ({
  stationId,
  initialTab = 'board',
  onTriggerDomino,
}) => {
  const { lang, t } = useI18n();
  const { user } = useAuth();
  const [tab, setTab] = useState<Tab>(initialTab);
  const [date, setDate] = useState('2026-07-28');
  const [board, setBoard] = useState<StationBoard | null>(null);
  const [personnel, setPersonnel] = useState<Personnel[]>([]);
  const [broadcasts, setBroadcasts] = useState<BroadcastItem[]>([]);
  const [search, setSearch] = useState('');
  const [rankFilter, setRankFilter] = useState<string>('ALL');
  const [toast, setToast] = useState<string | null>(null);

  // Add personnel modal
  const [addOpen, setAddOpen] = useState(false);
  const [csvOpen, setCsvOpen] = useState(false);
  const [csvText, setCsvText] = useState(
    'belt_no,official_id,name_en,rank,gender,cadre,doj,skills\n1991,KSP-SMG-1991,Pradeep Kumar,PC,M,CIVIL,2024-01-10,DRIVER;CCTNS',
  );
  const [newOfficer, setNewOfficer] = useState({
    belt_no: '',
    official_id: '',
    name_en: '',
    name_kn: '',
    rank: 'PC' as Rank,
    gender: 'M' as Gender,
    cadre: 'CIVIL' as Cadre,
    doj: '2024-06-01',
    skills: [] as string[],
  });

  // Roll-call local state
  const [attendance, setAttendance] = useState<Record<string, 'PRESENT' | 'ABSENT' | 'RETURNED'>>({});

  // Status entry form
  const [statusForm, setStatusForm] = useState({
    personnel_id: '',
    status: 'CL' as DutyStatus,
    from: '2026-07-29T08:00',
    to: '2026-07-30T20:00',
    location: '',
    out_station: false,
    cancel_woff_for_duty: false,
    reason: '',
  });

  // Broadcast form
  const [bcEn, setBcEn] = useState('');
  const [bcKn, setBcKn] = useState('');

  const showToast = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(null), 3500);
  };

  const loadAll = useCallback(async () => {
    const [b, p, bc] = await Promise.all([
      api.getStationBoard(stationId, date),
      api.getPersonnel(stationId),
      api.getBroadcasts(stationId),
    ]);
    setBoard(b);
    setPersonnel(p);
    setBroadcasts(bc);
    if (p.length && !statusForm.personnel_id) {
      setStatusForm((f) => ({ ...f, personnel_id: p[0].id }));
    }
  }, [stationId, date]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const filteredPersonnel = personnel.filter((p) => {
    const matchRank = rankFilter === 'ALL' || p.rank === rankFilter;
    const q = search.toLowerCase();
    const matchQ =
      !q ||
      p.name_en.toLowerCase().includes(q) ||
      (p.label ?? '').toLowerCase().includes(q) ||
      p.belt_no.toLowerCase().includes(q) ||
      p.official_id.toLowerCase().includes(q);
    return matchRank && matchQ;
  });

  const handleAddOfficer = async (e: React.FormEvent) => {
    e.preventDefault();
    await api.createPersonnel({ ...newOfficer, station_id: stationId });
    setAddOpen(false);
    setNewOfficer({
      belt_no: '',
      official_id: '',
      name_en: '',
      name_kn: '',
      rank: 'PC',
      gender: 'M',
      cadre: 'CIVIL',
      doj: '2024-06-01',
      skills: [],
    });
    await loadAll();
    showToast('Officer profile saved; actual strength & audit log updated.');
  };

  const handleCsvImport = async () => {
    const res = await api.importPersonnelCsv(csvText, stationId);
    setCsvOpen(false);
    await loadAll();
    showToast(`Imported ${res.imported} personnel record(s).`);
  };

  const handleSubmitRollCall = async () => {
    const records = personnel
      .filter((p) => attendance[p.id])
      .map((p) => ({
        personnel_id: p.id,
        present: attendance[p.id] !== 'ABSENT',
        reported_from: attendance[p.id] === 'RETURNED' ? ('DUE_FROM_LEAVE' as DutyStatus) : undefined,
      }));
    const res = await api.submitRollCall(stationId, date, records);
    await loadAll();
    if (res.domino_triggered) {
      showToast('CRITICAL absence detected! Domino alert dispatched to Command.');
      onTriggerDomino?.();
    } else {
      showToast('Roll-call committed; pool & board conservation updated.');
    }
  };

  const handleRecordStatus = async (e: React.FormEvent) => {
    e.preventDefault();
    const res = await api.recordStatus(statusForm);
    await loadAll();
    if (res.coff_minted) {
      showToast('W/OFF cancelled for duty — priority C-OFF escrow credit minted atomically.');
    } else {
      showToast(`Status ${statusForm.status} recorded.`);
    }
  };

  const handleResolveDrift = async (driftId: number, code: string) => {
    const updated = await api.resolveDrift(driftId, `Resolved ${code} via Station Drift Resolver`);
    setBoard(updated);
    showToast(`Drift ${code} resolved. Δ = ${updated.conservation.delta}`);
  };

  const handlePostBroadcast = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!bcEn.trim()) return;
    await api.postBroadcast({
      station_id: stationId,
      body_en: bcEn.trim(),
      body_kn: bcKn.trim() || bcEn.trim(),
      author: user?.name_en ?? 'Station Writer',
    });
    setBcEn('');
    setBcKn('');
    const bc = await api.getBroadcasts(stationId);
    setBroadcasts(bc);
    showToast('Broadcast posted to station feed.');
  };

  const tabs: { key: Tab; label: string; icon: React.ReactNode; badge?: number }[] = [
    { key: 'board', label: t('nav.board'), icon: <LayoutDashboard className="w-3.5 h-3.5" /> },
    { key: 'personnel', label: t('nav.personnel'), icon: <Users className="w-3.5 h-3.5" /> },
    { key: 'rollcall', label: t('nav.rollcall'), icon: <ClipboardCheck className="w-3.5 h-3.5" /> },
    { key: 'status', label: t('nav.statusEntry'), icon: <CalendarClock className="w-3.5 h-3.5" /> },
    {
      key: 'drift',
      label: t('nav.drift'),
      icon: <ShieldAlert className="w-3.5 h-3.5" />,
      badge: board?.drifts.length || undefined,
    },
    { key: 'broadcasts', label: t('nav.broadcasts'), icon: <Send className="w-3.5 h-3.5" /> },
  ];

  return (
    <div className="space-y-4">
      {user?.role === 'SHO' && <ResponseDesk key={user.id + ':' + stationId} stationId={stationId}/>}
      {toast && (
        <div className="no-print bg-emerald-50 border border-emerald-300 text-emerald-900 rounded-lg px-4 py-2 text-xs font-medium flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 text-emerald-600" />
          {toast}
        </div>
      )}

      {/* Sub-tabs */}
      <div className="no-print flex flex-wrap gap-1.5 border-b border-slate-200 pb-2">
        {tabs.map((item) => (
          <button
            key={item.key}
            onClick={() => setTab(item.key)}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-semibold transition-colors ${
              tab === item.key
                ? 'bg-navy-900 text-white'
                : 'bg-white border border-slate-200 text-slate-700 hover:bg-slate-50'
            }`}
          >
            {item.icon}
            {item.label}
            {item.badge !== undefined && item.badge > 0 && (
              <span className="ml-0.5 rounded-full bg-rose-600 text-white text-[10px] px-1.5 py-0.2 tabular-nums">
                {item.badge}
              </span>
            )}
          </button>
        ))}
      </div>

      {/* Board */}
      {tab === 'board' && board && (
        <BalabalaBoard
          board={board}
          onDateChange={setDate}
          onResolveDriftClick={() => setTab('drift')}
        />
      )}

      {/* Personnel */}
      {tab === 'personnel' && (
        <Card
          title={t('nav.personnel')}
          subtitle="Sanctioned vs actual strength excludes auxiliary HG/WHG pool automatically."
          actions={
            <>
              <Button onClick={() => setCsvOpen(true)}>
                <Upload className="w-3.5 h-3.5" />
                {t('station.importCsv')}
              </Button>
              <Button variant="primary" onClick={() => setAddOpen(true)}>
                <Plus className="w-3.5 h-3.5" />
                {t('station.addPersonnel')}
              </Button>
            </>
          }
          bodyClassName="p-0"
        >
          <div className="p-3 border-b border-slate-100 flex flex-wrap items-center gap-2">
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={t('app.search')}
              className="rounded-md border border-slate-300 px-3 py-1.5 text-xs w-64"
            />
            <select
              value={rankFilter}
              onChange={(e) => setRankFilter(e.target.value)}
              className="rounded-md border border-slate-300 px-2.5 py-1.5 text-xs bg-white"
            >
              <option value="ALL">{t('app.all')} Ranks</option>
              {['PI', 'PSI', 'ASI', 'HC', 'PC', 'HG'].map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
            <span className="text-xs text-slate-500 ml-auto tabular-nums">
              {filteredPersonnel.length} officers shown
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 text-slate-600 uppercase text-[10px] tracking-wider border-b border-slate-200">
                <tr>
                  <th className="py-2.5 px-3">{t('app.beltNo')}</th>
                  <th className="py-2.5 px-3">Name</th>
                  <th className="py-2.5 px-3">{t('app.rank')} / Cadre</th>
                  <th className="py-2.5 px-3">Skills</th>
                  <th className="py-2.5 px-3">{t('app.status')}</th>
                  <th className="py-2.5 px-3 text-right">28d SU / Nights</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filteredPersonnel.map((p) => (
                  <tr key={p.id} className="hover:bg-slate-50/80">
                    <td className="py-2 px-3 font-mono font-semibold text-navy-900 whitespace-nowrap">
                      <span className="inline-flex items-center gap-1">
                        {p.pinned_post && <Pin className="w-3 h-3 text-brass-600" />}
                        {p.label ?? `${p.rank}-${p.belt_no}`}
                      </span>
                      {p.is_auxiliary && (
                        <Badge tone="neutral" className="ml-1.5 text-[9px]">
                          AUX
                        </Badge>
                      )}
                    </td>
                    <td className="py-2 px-3">
                      <div className="font-medium text-slate-900">
                        {lang === 'kn' && p.name_kn ? p.name_kn : p.name_en}
                      </div>
                      <div className="text-[10px] text-slate-400 font-mono">{p.official_id}</div>
                    </td>
                    <td className="py-2 px-3">
                      <Badge tone={p.rank === 'HG' ? 'neutral' : 'info'}>{p.rank}</Badge>{' '}
                      <span className="text-[10px] text-slate-500">
                        {p.gender} • {p.cadre}
                      </span>
                    </td>
                    <td className="py-2 px-3">
                      <div className="flex flex-wrap gap-1">
                        {p.skills.length === 0 ? (
                          <span className="text-slate-400">—</span>
                        ) : (
                          p.skills.map((s) => (
                            <span
                              key={s}
                              className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-700 text-[10px] font-medium"
                            >
                              {s}
                            </span>
                          ))
                        )}
                      </div>
                    </td>
                    <td className="py-2 px-3">
                      <Badge
                        tone={
                          p.current_status === 'ABSENT'
                            ? 'danger'
                            : p.current_status === 'DUE_FROM_LEAVE' || p.current_status === 'W_OFF'
                              ? 'warning'
                              : 'success'
                        }
                      >
                        {p.current_status ?? 'AVAILABLE'}
                      </Badge>
                    </td>
                    <td className="py-2 px-3 text-right tabular-nums text-slate-700">
                      <span className="font-semibold">{(p.su_28d ?? 0).toFixed(1)}</span> SU /{' '}
                      <span>{p.nights_28d ?? 0}n</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {/* Roll-call */}
      {tab === 'rollcall' && (
        <Card
          title={`${t('station.rollcallHeading')} — ${date}`}
          subtitle={t('station.rollcallSub')}
          actions={
            <Button variant="primary" onClick={handleSubmitRollCall}>
              <ClipboardCheck className="w-3.5 h-3.5" />
              Commit Roll-Call
            </Button>
          }
          bodyClassName="p-0"
        >
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 text-slate-600 uppercase text-[10px] border-b border-slate-200">
                <tr>
                  <th className="py-2 px-3">Officer</th>
                  <th className="py-2 px-3">Previous Status</th>
                  <th className="py-2 px-3">Roll-Call Marking</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {personnel
                  .filter((p) => !p.is_auxiliary)
                  .slice(0, 14)
                  .map((p) => {
                    const mark = attendance[p.id];
                    return (
                      <tr key={p.id} className="hover:bg-slate-50">
                        <td className="py-2 px-3 font-medium text-navy-900">
                          {p.label ?? `${p.rank}-${p.belt_no}`} — {p.name_en}
                          {p.id === 'p-pc-1133' && (
                            <Badge tone="danger" className="ml-2">
                              CRITICAL SENTRY
                            </Badge>
                          )}
                        </td>
                        <td className="py-2 px-3">
                          <Badge tone={p.current_status === 'DUE_FROM_LEAVE' ? 'warning' : 'neutral'}>
                            {p.current_status}
                          </Badge>
                        </td>
                        <td className="py-2 px-3">
                          <div className="flex flex-wrap gap-1.5">
                            <Button
                              size="sm"
                              variant={mark === 'PRESENT' ? 'success' : 'secondary'}
                              onClick={() => setAttendance((a) => ({ ...a, [p.id]: 'PRESENT' }))}
                            >
                              {t('station.markPresent')}
                            </Button>
                            <Button
                              size="sm"
                              variant={mark === 'ABSENT' ? 'danger' : 'secondary'}
                              onClick={() => setAttendance((a) => ({ ...a, [p.id]: 'ABSENT' }))}
                            >
                              {t('station.markAbsent')}
                            </Button>
                            {p.current_status === 'DUE_FROM_LEAVE' && (
                              <Button
                                size="sm"
                                variant={mark === 'RETURNED' ? 'primary' : 'secondary'}
                                onClick={() => setAttendance((a) => ({ ...a, [p.id]: 'RETURNED' }))}
                              >
                                {t('station.recordReturn')} (D3)
                              </Button>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {/* Status Entry */}
      {tab === 'status' && (
        <Card title={t('station.statusEntryTitle')} subtitle="Updates status_period timeline and triggers conservation twin check.">
          <form onSubmit={handleRecordStatus} className="grid grid-cols-1 md:grid-cols-2 gap-4 max-w-3xl">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Officer</label>
              <select
                value={statusForm.personnel_id}
                onChange={(e) => setStatusForm((f) => ({ ...f, personnel_id: e.target.value }))}
                className="w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-xs bg-white"
              >
                {personnel.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.label} — {p.name_en} ({p.current_status})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Status</label>
              <select
                value={statusForm.status}
                onChange={(e) => setStatusForm((f) => ({ ...f, status: e.target.value as DutyStatus }))}
                className="w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-xs bg-white"
              >
                {['W_OFF', 'CL', 'EL', 'C_OFF', 'COM_LEAVE', 'ABSENT', 'TRAINING', 'OOD', 'SPL_DUTY', 'DUE_FROM_LEAVE'].map(
                  (s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ),
                )}
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">From</label>
              <input
                type="datetime-local"
                value={statusForm.from}
                onChange={(e) => setStatusForm((f) => ({ ...f, from: e.target.value }))}
                className="w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-xs"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">To</label>
              <input
                type="datetime-local"
                value={statusForm.to}
                onChange={(e) => setStatusForm((f) => ({ ...f, to: e.target.value }))}
                className="w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-xs"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Location (for transit buffer G10)</label>
              <input
                value={statusForm.location}
                onChange={(e) => setStatusForm((f) => ({ ...f, location: e.target.value }))}
                placeholder="e.g. Kundapura, Kadooru"
                className="w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-xs"
              />
            </div>
            <div className="flex flex-col justify-center gap-2 text-xs">
              <label className="inline-flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={statusForm.out_station}
                  onChange={(e) => setStatusForm((f) => ({ ...f, out_station: e.target.checked }))}
                />
                <span>Out-station duty/training (enables G10 transit rest)</span>
              </label>
              <label className="inline-flex items-center gap-2 text-amber-800 font-medium">
                <input
                  type="checkbox"
                  checked={statusForm.cancel_woff_for_duty}
                  onChange={(e) => setStatusForm((f) => ({ ...f, cancel_woff_for_duty: e.target.checked }))}
                />
                <span>Cancel W/OFF for emergency duty (mints C-OFF escrow)</span>
              </label>
            </div>
            <div className="md:col-span-2 bg-amber-50 border border-amber-200 rounded-md p-2.5 text-[11px] text-amber-900">
              {t('station.coffNotice')}
            </div>
            <div className="md:col-span-2">
              <Button type="submit" variant="primary">
                Save Status Period
              </Button>
            </div>
          </form>
        </Card>
      )}

      {/* Drift Resolver */}
      {tab === 'drift' && (
        <Card title={t('station.driftTitle')} subtitle={t('station.driftSub')}>
          {!board?.drifts.length ? (
            <div className="py-8 text-center">
              <CheckCircle2 className="w-10 h-10 text-emerald-600 mx-auto mb-2" />
              <div className="text-sm font-bold text-emerald-900">
                Conservation Invariant Satisfied (Δ = 0)
              </div>
              <p className="text-xs text-slate-500 mt-1">
                Zero open drift flags. Roster publishing is unblocked.
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              {board.drifts.map((d) => (
                <div
                  key={d.id}
                  className="border border-rose-200 bg-rose-50/40 rounded-lg p-3.5 flex flex-wrap items-start justify-between gap-3"
                >
                  <div className="space-y-1 max-w-2xl">
                    <div className="flex items-center gap-2">
                      <Badge tone="danger" className="font-mono font-bold">
                        {d.code}
                      </Badge>
                      <span className="text-xs font-bold text-navy-900">{d.officer_label}</span>
                      <Badge tone="warning">{d.kind}</Badge>
                    </div>
                    <p className="text-xs text-slate-800">{lang === 'kn' ? d.detail_kn : d.detail_en}</p>
                    <p className="text-[11px] text-slate-500">
                      <AlertTriangle className="w-3 h-3 inline text-amber-600 mr-1" />
                      Rule: <span className="font-mono">{d.rule_hit}</span> • Fix: {d.suggested_action}
                    </p>
                  </div>
                  <Button variant="primary" size="sm" onClick={() => handleResolveDrift(d.id, d.code)}>
                    {t('station.resolve')} {d.code}
                  </Button>
                </div>
              ))}
            </div>
          )}
        </Card>
      )}

      {/* Broadcasts */}
      {tab === 'broadcasts' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          <div className="lg:col-span-5">
            <Card title={t('station.postBroadcast')}>
              <form onSubmit={handlePostBroadcast} className="space-y-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">English Message</label>
                  <textarea
                    rows={3}
                    value={bcEn}
                    onChange={(e) => setBcEn(e.target.value)}
                    className="w-full rounded-md border border-slate-300 px-3 py-2 text-xs"
                    placeholder="Operational order or roll-call circular..."
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">ಕನ್ನಡ ಸಂದೇಶ (Optional)</label>
                  <textarea
                    rows={3}
                    value={bcKn}
                    onChange={(e) => setBcKn(e.target.value)}
                    className="w-full rounded-md border border-slate-300 px-3 py-2 text-xs"
                    placeholder="ಕನ್ನಡದಲ್ಲಿ ಸೂಚನೆ..."
                  />
                </div>
                <Button type="submit" variant="primary">
                  <Send className="w-3.5 h-3.5" />
                  Send Broadcast
                </Button>
              </form>
            </Card>
          </div>
          <div className="lg:col-span-7">
            <Card title="Station Broadcast Feed">
              <div className="space-y-3">
                {broadcasts.map((b) => (
                  <div key={b.id} className="border border-slate-200 rounded-lg p-3 bg-slate-50/60">
                    <div className="flex items-center justify-between text-[11px] text-slate-500 mb-1">
                      <span className="font-semibold text-navy-900">{b.author}</span>
                      <span className="tabular-nums">{b.at}</span>
                    </div>
                    <p className="text-xs text-slate-800">{b.body_en}</p>
                    {b.body_kn && b.body_kn !== b.body_en && (
                      <p className="text-xs text-navy-800 mt-1 pt-1 border-t border-slate-200">{b.body_kn}</p>
                    )}
                  </div>
                ))}
              </div>
            </Card>
          </div>
        </div>
      )}

      {/* Add Personnel Modal */}
      <Modal
        open={addOpen}
        onClose={() => setAddOpen(false)}
        title={t('station.addPersonnel')}
        subtitle="Creates profile, recomputes actual strength & vacant counts, and appends audit log."
      >
        <form id="add-officer-form" onSubmit={handleAddOfficer} className="grid grid-cols-2 gap-3 text-xs">
          <div>
            <label className="font-semibold text-slate-700 block mb-1">Belt No.</label>
            <input
              required
              value={newOfficer.belt_no}
              onChange={(e) => setNewOfficer((o) => ({ ...o, belt_no: e.target.value }))}
              className="w-full rounded border border-slate-300 px-2.5 py-1.5"
            />
          </div>
          <div>
            <label className="font-semibold text-slate-700 block mb-1">Official ID</label>
            <input
              required
              value={newOfficer.official_id}
              onChange={(e) => setNewOfficer((o) => ({ ...o, official_id: e.target.value }))}
              className="w-full rounded border border-slate-300 px-2.5 py-1.5"
            />
          </div>
          <div>
            <label className="font-semibold text-slate-700 block mb-1">Name (English)</label>
            <input
              required
              value={newOfficer.name_en}
              onChange={(e) => setNewOfficer((o) => ({ ...o, name_en: e.target.value }))}
              className="w-full rounded border border-slate-300 px-2.5 py-1.5"
            />
          </div>
          <div>
            <label className="font-semibold text-slate-700 block mb-1">ಹೆಸರು (Kannada)</label>
            <input
              value={newOfficer.name_kn}
              onChange={(e) => setNewOfficer((o) => ({ ...o, name_kn: e.target.value }))}
              className="w-full rounded border border-slate-300 px-2.5 py-1.5"
            />
          </div>
          <div>
            <label className="font-semibold text-slate-700 block mb-1">Rank</label>
            <select
              value={newOfficer.rank}
              onChange={(e) => setNewOfficer((o) => ({ ...o, rank: e.target.value as Rank }))}
              className="w-full rounded border border-slate-300 px-2.5 py-1.5 bg-white"
            >
              {['PI', 'PSI', 'ASI', 'HC', 'PC', 'HG'].map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="font-semibold text-slate-700 block mb-1">Gender / Cadre</label>
            <div className="flex gap-2">
              <select
                value={newOfficer.gender}
                onChange={(e) => setNewOfficer((o) => ({ ...o, gender: e.target.value as Gender }))}
                className="flex-1 rounded border border-slate-300 px-2 py-1.5 bg-white"
              >
                <option value="M">M</option>
                <option value="F">F</option>
              </select>
              <select
                value={newOfficer.cadre}
                onChange={(e) => setNewOfficer((o) => ({ ...o, cadre: e.target.value as Cadre }))}
                className="flex-1 rounded border border-slate-300 px-2 py-1.5 bg-white"
              >
                <option value="CIVIL">CIVIL</option>
                <option value="ARMED">ARMED</option>
                <option value="AUX">AUX</option>
              </select>
            </div>
          </div>
          <div className="col-span-2 flex justify-end gap-2 pt-2">
            <Button type="button" onClick={() => setAddOpen(false)}>
              {t('app.cancel')}
            </Button>
            <Button type="submit" variant="primary">
              {t('app.save')}
            </Button>
          </div>
        </form>
      </Modal>

      {/* CSV Import Modal */}
      <Modal
        open={csvOpen}
        onClose={() => setCsvOpen(false)}
        title={t('station.importCsv')}
        subtitle="Paste CSV rows matching schema headers (belt_no, official_id, name_en, rank, gender, cadre, doj, skills)."
        footer={
          <>
            <Button onClick={() => setCsvOpen(false)}>{t('app.cancel')}</Button>
            <Button variant="primary" onClick={handleCsvImport}>
              Import Rows
            </Button>
          </>
        }
      >
        <textarea
          rows={6}
          value={csvText}
          onChange={(e) => setCsvText(e.target.value)}
          className="w-full font-mono text-xs border border-slate-300 rounded-md p-2.5"
        />
      </Modal>
    </div>
  );
};
