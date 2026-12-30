import { ResponseDesk } from '../../features/incidents/ResponseDesk';
import React, { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import {
  Users,
  Upload,
  Plus,
  ClipboardCheck,
  CheckCircle2,
  Send,
  Pin,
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
import { Badge, Button, Card, Modal, Tabs } from '../../components/ui';
import { PersonnelLink } from '../../components/EntityPreview';
import { todayIst } from '../../utils/date';

type Tab = 'board' | 'personnel' | 'rollcall' | 'broadcasts';

const STATUS_LABEL: Record<string, string> = {
  AVAILABLE: 'Available',
  ACTIVE_DUTY: 'On Duty',
  POST_NIGHT_REST: 'Post-Night Rest',
  W_OFF: 'Weekly Off',
  CL: 'Casual Leave',
  EL: 'Earned Leave',
  C_OFF: 'Comp-Off',
  COM_LEAVE: 'Commuted Leave',
  DUE_FROM_LEAVE: 'Due from Leave',
  ABSENT: 'Absent',
  TRAINING: 'Training',
  OOD: 'On Other Duty',
  SPL_DUTY: 'Special Duty',
};

interface StationWorkspaceProps {
  stationId: number;
  initialTab?: Tab;
}

export const StationWorkspace: React.FC<StationWorkspaceProps> = ({
  stationId,
  initialTab = 'board',
}) => {
  const { lang, t } = useI18n();
  const { user, offlineDemo } = useAuth();
  const [tab, setTab] = useState<Tab>(initialTab);
  const [date, setDate] = useState(() => todayIst());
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
    doj: todayIst(),
    skills: [] as string[],
  });

  // Roll-call local state
  const [attendance, setAttendance] = useState<Record<string, 'PRESENT' | 'ABSENT' | 'RETURNED'>>({});
  const [rollcallSearch, setRollcallSearch] = useState('');

  // Broadcast form
  const [bcSms, setBcSms] = useState(false);
  const [posting, setPosting] = useState(false);
  const [bcEn, setBcEn] = useState('');
  const [bcKn, setBcKn] = useState('');
  const toastTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    };
  }, []);

  const showToast = (msg: string) => {
    setToast(msg);
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    toastTimerRef.current = window.setTimeout(() => setToast(null), 3500);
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
  }, [stationId, date]);

  useEffect(() => {
    void loadAll();
    let debounce: number | undefined;
    const onRefresh = () => {
      if (debounce) window.clearTimeout(debounce);
      debounce = window.setTimeout(() => void loadAll(), 220);
    };
    window.addEventListener('df:refresh', onRefresh);
    return () => {
      if (debounce) window.clearTimeout(debounce);
      window.removeEventListener('df:refresh', onRefresh);
    };
  }, [loadAll]);

  const filteredPersonnel = useMemo(
    () =>
      personnel.filter((p) => {
        const matchRank = rankFilter === 'ALL' || p.rank === rankFilter;
        const q = search.toLowerCase();
        const matchQ =
          !q ||
          p.name_en.toLowerCase().includes(q) ||
          (p.label ?? '').toLowerCase().includes(q) ||
          p.belt_no.toLowerCase().includes(q) ||
          p.official_id.toLowerCase().includes(q);
        return matchRank && matchQ;
      }),
    [personnel, rankFilter, search],
  );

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
    if (records.length === 0) {
      showToast('Mark at least one officer before saving roll call.');
      return;
    }
    await api.submitRollCall(stationId, date, records);
    await loadAll();
    showToast(`Roll-call saved for ${records.length} officer(s). Strength board updated.`);
  };

  const handlePostBroadcast = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!bcEn.trim() || posting) return;
    setPosting(true);
    try {
      const result = await api.postBroadcast({
        station_id: stationId,
        sms: bcSms && !offlineDemo,
        body_en: bcEn.trim(),
        body_kn: bcKn.trim() || bcEn.trim(),
        author: user?.name_en ?? 'Station Writer',
      });
      setBcEn('');
      setBcKn('');
      setBcSms(false);
      showToast(bcSms ? 'Broadcast posted. SMS queued for ' + (result.sms_queued ?? 0) + ' allowed contacts.' : 'Broadcast posted to station feed.');
      setBroadcasts(await api.getBroadcasts(stationId));
    } catch (err) {
      showToast(String(err));
    } finally {
      setPosting(false);
    }
  };

  const tabs: { key: Tab; label: string; icon: React.ReactNode }[] = [
    { key: 'board', label: t('nav.board'), icon: <LayoutDashboard className="w-3.5 h-3.5" /> },
    { key: 'personnel', label: t('nav.personnel'), icon: <Users className="w-3.5 h-3.5" /> },
    { key: 'rollcall', label: t('nav.rollcall'), icon: <ClipboardCheck className="w-3.5 h-3.5" /> },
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
      <div className="no-print border-b border-slate-200 pb-2">
        <Tabs items={tabs} activeKey={tab} onChange={setTab} ariaLabel={t('nav.station')} />
      </div>

      {/* Board */}
      {tab === 'board' && board && <BalabalaBoard board={board} onDateChange={setDate} />}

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
              aria-label={t('app.search')}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={t('app.search')}
              className="rounded-md border border-slate-300 px-3 min-h-[36px] text-xs w-full sm:w-64"
            />
            <select
              aria-label={t('app.rank')}
              value={rankFilter}
              onChange={(e) => setRankFilter(e.target.value)}
              className="rounded-md border border-slate-300 px-2.5 min-h-[36px] text-xs bg-white"
            >
              <option value="ALL">{t('app.all')} Ranks</option>
              {['PI', 'PSI', 'ASI', 'HC', 'PC', 'HG'].map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
            <span className="text-xs text-slate-600 ml-auto tabular-nums">
              {filteredPersonnel.length} officers shown
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 text-slate-700 uppercase text-xs tracking-wider border-b border-slate-200">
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
                        <Badge tone="neutral" className="ml-1.5">
                          AUX
                        </Badge>
                      )}
                    </td>
                    <td className="py-2 px-3">
                      <div className="font-medium text-slate-900">
                        <PersonnelLink
                          personnelId={p.id}
                          seed={p}
                          label={lang === 'kn' && p.name_kn ? p.name_kn : p.name_en}
                        />
                      </div>
                      <div className="text-xs text-slate-600 font-mono">{p.official_id}</div>
                    </td>
                    <td className="py-2 px-3">
                      <Badge tone={p.rank === 'HG' ? 'neutral' : 'info'}>{p.rank}</Badge>{' '}
                      <span className="text-xs text-slate-600">
                        {p.gender} • {p.cadre}
                      </span>
                    </td>
                    <td className="py-2 px-3">
                      <div className="flex flex-wrap gap-1">
                        {p.skills.length === 0 ? (
                          <span className="text-slate-600">—</span>
                        ) : (
                          p.skills.map((s) => (
                            <span
                              key={s}
                              className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-700 text-xs font-medium"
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
          title={`Daily Roll Call — ${date}`}
          subtitle="Mark morning attendance and record officers returning from leave."
          actions={
            <div className="flex flex-wrap items-center gap-2">
              <input
                aria-label="Search roll call"
                value={rollcallSearch}
                onChange={(e) => setRollcallSearch(e.target.value)}
                placeholder="Search belt no. or name..."
                className="rounded-md border border-slate-300 px-2.5 min-h-[36px] text-xs w-48"
              />
              <Button type="button" variant="primary" onClick={handleSubmitRollCall}>
                <ClipboardCheck className="w-3.5 h-3.5" />
                Save Roll Call
              </Button>
            </div>
          }
          bodyClassName="p-0"
        >
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 text-slate-600 uppercase text-[10px] border-b border-slate-200">
                <tr>
                  <th className="py-2 px-3">Officer</th>
                  <th className="py-2 px-3">Current Status</th>
                  <th className="py-2 px-3">Roll-Call Marking</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {personnel
                  .filter((p) => !p.is_auxiliary)
                  .filter((p) => {
                    const q = rollcallSearch.trim().toLowerCase();
                    if (!q) return true;
                    return (
                      (p.label ?? '').toLowerCase().includes(q) ||
                      p.name_en.toLowerCase().includes(q) ||
                      p.belt_no.toLowerCase().includes(q)
                    );
                  })
                  .map((p) => {
                    const mark = attendance[p.id];
                    const stKey = p.current_status ?? 'AVAILABLE';
                    return (
                      <tr key={p.id} className="hover:bg-slate-50">
                        <td className="py-2 px-3 font-medium text-navy-900">
                          <PersonnelLink
                            personnelId={p.id}
                            seed={p}
                            label={`${p.label ?? `${p.rank}-${p.belt_no}`} — ${p.name_en}`}
                          />
                        </td>
                        <td className="py-2 px-3">
                          <Badge tone={stKey === 'DUE_FROM_LEAVE' ? 'warning' : stKey === 'ABSENT' ? 'danger' : 'neutral'}>
                            {STATUS_LABEL[stKey] ?? stKey}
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
                            {stKey === 'DUE_FROM_LEAVE' && (
                              <Button
                                size="sm"
                                variant={mark === 'RETURNED' ? 'primary' : 'secondary'}
                                onClick={() => setAttendance((a) => ({ ...a, [p.id]: 'RETURNED' }))}
                              >
                                Mark Returned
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

      {/* Broadcasts */}
      {tab === 'broadcasts' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          <div className="lg:col-span-5">
            <Card title={t('station.postBroadcast')}>
              <form onSubmit={handlePostBroadcast} className="space-y-3">
                <div>
                  <label htmlFor="bc-en" className="block text-xs font-semibold text-slate-700 mb-1">English Message</label>
                  <textarea
                    id="bc-en"
                    rows={3}
                    value={bcEn}
                    onChange={(e) => setBcEn(e.target.value)}
                    className="w-full rounded-md border border-slate-300 px-3 py-2 text-xs"
                    placeholder="Operational order or roll-call circular..."
                  />
                </div>
                <div>
                  <label htmlFor="bc-kn" className="block text-xs font-semibold text-slate-700 mb-1">ಕನ್ನಡ ಸಂದೇಶ (Optional)</label>
                  <textarea
                    id="bc-kn"
                    rows={3}
                    value={bcKn}
                    onChange={(e) => setBcKn(e.target.value)}
                    className="w-full rounded-md border border-slate-300 px-3 py-2 text-xs"
                    placeholder="ಕನ್ನಡದಲ್ಲಿ ಸೂಚನೆ..."
                  />
                </div>
                {!offlineDemo && <label className="flex gap-2 text-xs">
                  <input type="checkbox" checked={bcSms} onChange={e=>setBcSms(e.target.checked)}/>
                  Also send an SMS alert to allowed station contacts
                </label>}
                <Button type="submit" variant="primary" disabled={posting}>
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
        <form id="add-officer-form" onSubmit={handleAddOfficer} className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
          <div>
            <label htmlFor="officer-belt" className="font-semibold text-slate-700 block mb-1">Belt No.</label>
            <input
              id="officer-belt"
              required
              value={newOfficer.belt_no}
              onChange={(e) => setNewOfficer((o) => ({ ...o, belt_no: e.target.value }))}
              className="w-full rounded border border-slate-300 px-2.5 py-2"
            />
          </div>
          <div>
            <label htmlFor="officer-id" className="font-semibold text-slate-700 block mb-1">Official ID</label>
            <input
              id="officer-id"
              required
              value={newOfficer.official_id}
              onChange={(e) => setNewOfficer((o) => ({ ...o, official_id: e.target.value }))}
              className="w-full rounded border border-slate-300 px-2.5 py-2"
            />
          </div>
          <div>
            <label htmlFor="officer-name-en" className="font-semibold text-slate-700 block mb-1">Name (English)</label>
            <input
              id="officer-name-en"
              required
              value={newOfficer.name_en}
              onChange={(e) => setNewOfficer((o) => ({ ...o, name_en: e.target.value }))}
              className="w-full rounded border border-slate-300 px-2.5 py-2"
            />
          </div>
          <div>
            <label htmlFor="officer-name-kn" className="font-semibold text-slate-700 block mb-1">ಹೆಸರು (Kannada)</label>
            <input
              id="officer-name-kn"
              value={newOfficer.name_kn}
              onChange={(e) => setNewOfficer((o) => ({ ...o, name_kn: e.target.value }))}
              className="w-full rounded border border-slate-300 px-2.5 py-2"
            />
          </div>
          <div>
            <label htmlFor="officer-rank" className="font-semibold text-slate-700 block mb-1">Rank</label>
            <select
              id="officer-rank"
              value={newOfficer.rank}
              onChange={(e) => setNewOfficer((o) => ({ ...o, rank: e.target.value as Rank }))}
              className="w-full rounded border border-slate-300 px-2.5 py-2 bg-white"
            >
              {['PI', 'PSI', 'ASI', 'HC', 'PC', 'HG'].map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="officer-gender" className="font-semibold text-slate-700 block mb-1">Gender / Cadre</label>
            <div className="flex gap-2">
              <select
                id="officer-gender"
                aria-label="Gender"
                value={newOfficer.gender}
                onChange={(e) => setNewOfficer((o) => ({ ...o, gender: e.target.value as Gender }))}
                className="flex-1 rounded border border-slate-300 px-2 py-2 bg-white"
              >
                <option value="M">M</option>
                <option value="F">F</option>
              </select>
              <select
                aria-label="Cadre"
                value={newOfficer.cadre}
                onChange={(e) => setNewOfficer((o) => ({ ...o, cadre: e.target.value as Cadre }))}
                className="flex-1 rounded border border-slate-300 px-2 py-2 bg-white"
              >
                <option value="CIVIL">CIVIL</option>
                <option value="ARMED">ARMED</option>
                <option value="AUX">AUX</option>
              </select>
            </div>
          </div>
          <div className="sm:col-span-2 flex justify-end gap-2 pt-2">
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
