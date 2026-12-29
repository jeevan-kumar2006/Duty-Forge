import React, { useEffect, useMemo, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowLeft,
  Building2,
  Calendar,
  CheckCircle2,
  Clock,
  FileText,
  Layers,
  LayoutDashboard,
  Phone,
  Search,
  Shield,
  User,
  Users,
} from 'lucide-react';
import { api } from '../api/client';
import { useAuth } from '../context/AuthContext';
import {
  useEntityInspector,
  type StationPreviewData,
} from '../context/EntityInspectorContext';
import { useI18n } from '../i18n';
import type {
  ContinuityPin,
  LeaveBalance,
  Personnel,
  PersonnelLedger,
  ServiceEvent,
  StationBoard,
  StationOverview,
  StationStrengthDetail,
} from '../types/api';
import { Badge, Button, Drawer, Tabs, type BadgeTone } from './ui';
import { PersonnelLink, StationLink } from './EntityPreview';

function statusTone(status?: string): BadgeTone {
  switch (status) {
    case 'AVAILABLE':
      return 'success';
    case 'ACTIVE_DUTY':
      return 'navy';
    case 'ABSENT':
      return 'danger';
    case 'POST_NIGHT_REST':
    case 'W_OFF':
    case 'C_OFF':
    case 'CL':
    case 'EL':
      return 'warning';
    case 'TRAINING':
    case 'OOD':
    case 'SPL_DUTY':
      return 'info';
    default:
      return 'neutral';
  }
}

const PersonnelDetailBody: React.FC<{
  personnelId: string;
  seed?: Partial<Personnel>;
}> = ({ personnelId, seed }) => {
  const { lang } = useI18n();
  const { getStationName } = useEntityInspector();
  const [tab, setTab] = useState<'overview' | 'ledger' | 'events'>('overview');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [profile, setProfile] = useState<Personnel | null>((seed as Personnel) ?? null);
  const [ledger, setLedger] = useState<PersonnelLedger | null>(null);
  const [balances, setBalances] = useState<LeaveBalance[]>([]);
  const [events, setEvents] = useState<ServiceEvent[]>([]);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setError(null);
    setTab('overview');
    Promise.allSettled([
      api.getPersonnelById(personnelId),
      api.getPersonnelLedger(personnelId),
      api.getLeaveBalances(personnelId),
      api.getPersonnelEvents(personnelId),
    ]).then(([pRes, lRes, bRes, eRes]) => {
      if (!alive) return;
      if (pRes.status === 'fulfilled') {
        setProfile({ ...seed, ...pRes.value } as Personnel);
      } else if (!seed?.name_en) {
        setError(pRes.reason instanceof Error ? pRes.reason.message : 'Unable to load officer profile.');
      }
      if (lRes.status === 'fulfilled') setLedger(lRes.value);
      if (bRes.status === 'fulfilled') setBalances(bRes.value);
      if (eRes.status === 'fulfilled') setEvents(eRes.value);
      setLoading(false);
    });
    return () => {
      alive = false;
    };
  }, [personnelId, seed]);

  if (loading && !profile?.name_en) {
    return <div className="py-10 text-center text-xs text-slate-500">Loading officer profile…</div>;
  }

  if (error && !profile?.name_en) {
    return (
      <div className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-xs text-rose-800">
        {error}
      </div>
    );
  }

  const p = profile;
  const su28 = ledger?.su_28d ?? p?.su_28d ?? 0;
  const medianSu = ledger?.station_median_su ?? 0;
  const nights28 = ledger?.nights_28d ?? p?.nights_28d ?? 0;
  const escrowCoff = (ledger?.coff_credits ?? []).filter((c) => c.state === 'ESCROW').length;

  return (
    <div className="space-y-4">
      {/* Identity Hero */}
      <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5 space-y-2.5">
        <div className="flex items-start justify-between gap-2">
          <div>
            <div className="text-base font-bold text-navy-900">
              {lang === 'kn' && p?.name_kn && !p.name_kn.includes('?') ? p.name_kn : p?.name_en ?? personnelId}
            </div>
            {p?.name_kn && !p.name_kn.includes('?') && lang === 'en' && (
              <div className="text-xs text-slate-600">{p.name_kn}</div>
            )}
            <div className="text-xs text-slate-600 mt-1 flex flex-wrap items-center gap-1.5 tabular-nums">
              <Badge tone="navy">{p?.rank ?? '—'}</Badge>
              {p?.belt_no && <span>Belt <strong>{p.belt_no}</strong></span>}
              {p?.official_id && <span>· {p.official_id}</span>}
              {p?.cadre && <Badge tone="neutral">{p.cadre}</Badge>}
              {p?.is_auxiliary && <Badge tone="info">Auxiliary HG</Badge>}
            </div>
          </div>
          {p?.current_status && (
            <Badge tone={statusTone(p.current_status)}>
              {p.current_status.replace(/_/g, ' ')}
            </Badge>
          )}
        </div>

        {p?.station_id && (
          <div className="pt-2 border-t border-slate-200 flex items-center justify-between text-xs">
            <span className="text-slate-500 flex items-center gap-1">
              <Building2 className="w-3.5 h-3.5" />
              Posted Station
            </span>
            <StationLink
              stationId={p.station_id}
              label={getStationName(p.station_id, lang)}
              className="font-semibold text-navy-900"
            />
          </div>
        )}
      </div>

      {/* KPI Strip */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 tabular-nums">
        <div className="rounded-lg border border-slate-200 bg-white p-2.5">
          <div className="text-[10px] font-semibold uppercase text-slate-500">28d Strain</div>
          <div className="text-base font-bold text-navy-900">{su28.toFixed(1)} SU</div>
          {medianSu > 0 && (
            <div className="text-[10px] text-slate-500">Median {medianSu.toFixed(1)}</div>
          )}
        </div>
        <div className="rounded-lg border border-slate-200 bg-white p-2.5">
          <div className="text-[10px] font-semibold uppercase text-slate-500">Nights (28d)</div>
          <div className="text-base font-bold text-navy-900">{nights28}</div>
          {ledger && (
            <div className="text-[10px] text-slate-500">Consec: {ledger.consec_nights}</div>
          )}
        </div>
        <div className="rounded-lg border border-slate-200 bg-white p-2.5">
          <div className="text-[10px] font-semibold uppercase text-slate-500">C-OFF Escrow</div>
          <div className="text-base font-bold text-emerald-700">{escrowCoff}</div>
          <div className="text-[10px] text-slate-500">Available</div>
        </div>
        <div className="rounded-lg border border-slate-200 bg-white p-2.5">
          <div className="text-[10px] font-semibold uppercase text-slate-500">DOJ</div>
          <div className="text-xs font-bold text-navy-900 mt-1">{p?.doj || '—'}</div>
          <div className="text-[10px] text-slate-500">{p?.gender === 'F' ? 'Female' : 'Male'}</div>
        </div>
      </div>

      {/* Tabs */}
      <Tabs
        activeKey={tab}
        onChange={setTab}
        ariaLabel="Officer detail sections"
        items={[
          { key: 'overview', label: 'Overview', icon: <User className="w-3.5 h-3.5" /> },
          {
            key: 'ledger',
            label: 'Duty Ledger',
            icon: <Activity className="w-3.5 h-3.5" />,
            badge: ledger?.history.length || undefined,
          },
          {
            key: 'events',
            label: 'Service Events',
            icon: <Calendar className="w-3.5 h-3.5" />,
            badge: events.length || undefined,
          },
        ]}
      />

      {tab === 'overview' && (
        <div className="space-y-3 text-xs">
          {/* Contact & Continuity */}
          <div className="rounded-lg border border-slate-200 p-3 space-y-2">
            <div className="font-semibold text-navy-900">Service Details</div>
            <div className="grid grid-cols-2 gap-2">
              <div className="flex items-center gap-1.5 text-slate-600">
                <Phone className="w-3.5 h-3.5 text-slate-400" />
                <span>{p?.phone_masked ?? 'Masked / Restricted'}</span>
              </div>
              <div className="flex items-center gap-1.5 text-slate-600">
                <Shield className="w-3.5 h-3.5 text-slate-400" />
                <span>Pin: <strong>{p?.pinned_post ?? 'None'}</strong></span>
              </div>
            </div>
            <div>
              <div className="text-slate-500 mb-1">Skills</div>
              <div className="flex flex-wrap gap-1">
                {p?.skills && p.skills.length > 0 ? (
                  p.skills.map((sk) => (
                    <Badge key={sk} tone="info">
                      {sk}
                    </Badge>
                  ))
                ) : (
                  <span className="text-slate-400">No specialized skills recorded</span>
                )}
              </div>
            </div>
          </div>

          {/* Leave Balances */}
          <div className="rounded-lg border border-slate-200 p-3 space-y-2">
            <div className="font-semibold text-navy-900 flex items-center gap-1.5">
              <Clock className="w-3.5 h-3.5 text-navy-700" />
              Leave Balances
            </div>
            {balances.length === 0 ? (
              <div className="text-slate-500">No leave balance records available.</div>
            ) : (
              <div className="grid grid-cols-2 gap-2 tabular-nums">
                {balances.map((b) => (
                  <div
                    key={b.kind}
                    className="rounded-md bg-slate-50 border border-slate-100 px-2.5 py-2 flex items-center justify-between"
                  >
                    <span className="font-semibold text-navy-900">{b.kind.replace('_', '-')}</span>
                    <span>
                      <strong className="text-emerald-700">{b.remaining}</strong>
                      <span className="text-slate-400"> / {b.credit}</span>
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {tab === 'ledger' && (
        <div className="space-y-3 text-xs">
          {ledger && ledger.coff_credits.length > 0 && (
            <div className="rounded-lg border border-slate-200 p-3 space-y-1.5">
              <div className="font-semibold text-navy-900">C-OFF Escrow Credits</div>
              {ledger.coff_credits.map((c) => (
                <div
                  key={c.id}
                  className="flex items-center justify-between py-1 border-b border-slate-100 last:border-0"
                >
                  <div>
                    <div className="font-medium text-slate-800">{c.source_note || 'W/OFF Cancellation Credit'}</div>
                    <div className="text-[11px] text-slate-500">
                      Earned {c.earned_on} · Expires {c.expires_on}
                    </div>
                  </div>
                  <Badge tone={c.state === 'ESCROW' ? 'success' : 'neutral'}>{c.state}</Badge>
                </div>
              ))}
            </div>
          )}

          <div className="rounded-lg border border-slate-200 overflow-hidden">
            <div className="px-3 py-2 bg-slate-50 border-b border-slate-200 font-semibold text-navy-900">
              Recent 28-Day Duty History
            </div>
            {!ledger || ledger.history.length === 0 ? (
              <div className="p-4 text-center text-slate-500">No duty history recorded in the last 28 days.</div>
            ) : (
              <table className="w-full text-xs tabular-nums">
                <thead className="bg-slate-50 border-b border-slate-200 text-left text-slate-600">
                  <tr>
                    <th className="py-1.5 px-2.5">Date</th>
                    <th className="py-1.5 px-2.5">Duty</th>
                    <th className="py-1.5 px-2.5 text-right">SU</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {ledger.history.slice(0, 20).map((h, i) => (
                    <tr key={`${h.date}-${i}`}>
                      <td className="py-1.5 px-2.5 text-slate-600">{h.date}</td>
                      <td className="py-1.5 px-2.5 font-medium text-navy-900">
                        {h.duty}
                        {h.is_night && (
                          <Badge tone="navy" className="ml-1.5">
                            Night
                          </Badge>
                        )}
                      </td>
                      <td className="py-1.5 px-2.5 text-right font-semibold">{h.su.toFixed(1)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}

      {tab === 'events' && (
        <div className="space-y-2 text-xs">
          {events.length === 0 ? (
            <div className="rounded-lg border border-slate-200 p-6 text-center text-slate-500">
              No transfers, promotions, or training events logged.
            </div>
          ) : (
            events.map((ev) => (
              <div key={ev.id} className="rounded-lg border border-slate-200 p-3 space-y-1">
                <div className="flex items-center justify-between">
                  <Badge tone="info">{ev.kind}</Badge>
                  <span className="text-[11px] text-slate-500 tabular-nums">
                    {ev.effective_from}
                    {ev.effective_to ? ` → ${ev.effective_to}` : ''}
                  </span>
                </div>
                {ev.order_ref && <div className="text-slate-700 font-medium">Order: {ev.order_ref}</div>}
                {(ev.from_rank || ev.to_rank) && (
                  <div className="text-slate-600">
                    Rank: {ev.from_rank ?? '—'} → <strong>{ev.to_rank ?? '—'}</strong>
                  </div>
                )}
              </div>
            ))
          )}
        </div>
      )}
    </div>
  );
};

const StationDetailBody: React.FC<{
  stationId: number;
  seed?: Partial<StationPreviewData>;
}> = ({ stationId, seed }) => {
  const { user } = useAuth();
  const { lang } = useI18n();
  const { openStationBoard, close, stations } = useEntityInspector();
  const [tab, setTab] = useState<'strength' | 'ops' | 'personnel'>('strength');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [overview, setOverview] = useState<StationOverview | null>(null);
  const [strength, setStrength] = useState<StationStrengthDetail | null>(null);
  const [board, setBoard] = useState<StationBoard | null>(null);
  const [pins, setPins] = useState<ContinuityPin[]>([]);
  const [staff, setStaff] = useState<Personnel[]>([]);
  const [staffQuery, setStaffQuery] = useState('');

  const today = useMemo(
    () => new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' }),
    [],
  );

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setError(null);
    setTab('strength');
    setStaffQuery('');
    Promise.allSettled([
      api.getStationOverview(stationId),
      api.getStationStrength(stationId),
      api.getStationBoard(stationId, today),
      api.getPins(stationId),
      api.getPersonnel(stationId),
    ]).then(([ovRes, strRes, bdRes, pinRes, perRes]) => {
      if (!alive) return;
      if (ovRes.status === 'fulfilled') setOverview(ovRes.value);
      if (strRes.status === 'fulfilled') setStrength(strRes.value);
      if (bdRes.status === 'fulfilled') setBoard(bdRes.value);
      if (pinRes.status === 'fulfilled') setPins(pinRes.value);
      if (perRes.status === 'fulfilled') setStaff(perRes.value);
      if (ovRes.status === 'rejected' && strRes.status === 'rejected' && !seed?.name_en) {
        setError('Unable to load station details (check your station scope permissions).');
      }
      setLoading(false);
    });
    return () => {
      alive = false;
    };
  }, [stationId, today, seed]);

  const stMeta = stations.find((s) => s.id === stationId);
  const nameEn = seed?.name_en ?? overview?.name_en ?? strength?.name_en ?? stMeta?.name_en ?? `Station #${stationId}`;
  const nameKn = seed?.name_kn ?? overview?.name_kn ?? strength?.name_kn ?? stMeta?.name_kn;
  const code = seed?.code ?? strength?.station_code ?? stMeta?.code;
  const subdivision = seed?.subdivision_name ?? stMeta?.subdivision_name;

  const sanctioned = seed?.sanctioned ?? strength?.sanctioned_total ?? 0;
  const actual = seed?.actual ?? strength?.actual_total ?? overview?.actual_regular ?? 0;
  const vacant = seed?.vacant ?? strength?.vacant_total ?? sanctioned - actual;
  const openDrifts = seed?.open_drifts ?? overview?.open_drifts ?? board?.drifts.length ?? 0;
  const gini = seed?.gini ?? overview?.gini ?? 0;
  const auxHg = overview?.auxiliary_hg ?? strength?.auxiliary_hg_count ?? board?.aux_hg.length ?? 0;

  const filteredStaff = useMemo(() => {
    const q = staffQuery.trim().toLowerCase();
    if (!q) return staff;
    return staff.filter(
      (p) =>
        p.name_en.toLowerCase().includes(q) ||
        (p.belt_no ?? '').toLowerCase().includes(q) ||
        p.rank.toLowerCase().includes(q) ||
        (p.current_status ?? '').toLowerCase().includes(q),
    );
  }, [staff, staffQuery]);

  if (loading && !seed?.name_en && !overview && !strength) {
    return <div className="py-10 text-center text-xs text-slate-500">Loading station details…</div>;
  }

  if (error && !seed?.name_en && !overview) {
    return (
      <div className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-xs text-rose-800">
        {error}
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Station Hero */}
      <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5 space-y-2.5">
        <div className="flex items-start justify-between gap-2">
          <div>
            <div className="text-base font-bold text-navy-900">
              {lang === 'kn' && nameKn && !nameKn.includes('?') ? nameKn : nameEn}
            </div>
            {nameKn && !nameKn.includes('?') && lang === 'en' && (
              <div className="text-xs text-slate-600">{nameKn}</div>
            )}
            <div className="flex flex-wrap items-center gap-1.5 mt-1.5 text-xs">
              {code && <Badge tone="navy">{code}</Badge>}
              {subdivision && <Badge tone="neutral">{subdivision}</Badge>}
              <Badge tone={vacant > 5 ? 'danger' : vacant > 0 ? 'warning' : 'success'}>
                {vacant < 0 ? `${Math.abs(vacant)} surplus` : `${vacant} vacant`}
              </Badge>
              {typeof seed?.open_incident_count === 'number' && seed.open_incident_count > 0 && (
                <Badge tone="danger">{seed.open_incident_count} active incident(s)</Badge>
              )}
            </div>
          </div>
          {openStationBoard && user?.role !== 'PERSONNEL' && (
            <Button
              size="sm"
              variant="primary"
              onClick={() => {
                openStationBoard(stationId);
                close();
              }}
            >
              <LayoutDashboard className="w-3.5 h-3.5" />
              ಬಲಾಬಲ Board
            </Button>
          )}
        </div>

        {board?.supervision && (
          <div className="pt-2 border-t border-slate-200 flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="text-slate-600">
              PI: <strong className="text-navy-900">{board.supervision.pi}</strong>
            </span>
            <span className="text-slate-600 flex items-center gap-1.5">
              Station Charge: <strong className="text-navy-900">{board.supervision.station_charge}</strong>
              {board.supervision.acting && <Badge tone="warning">Acting</Badge>}
            </span>
          </div>
        )}
      </div>

      {/* KPI Strip */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 tabular-nums">
        <div className="rounded-lg border border-slate-200 bg-white p-2.5">
          <div className="text-[10px] font-semibold uppercase text-slate-500">Strength</div>
          <div className="text-base font-bold text-navy-900">
            {actual}
            <span className="text-xs font-normal text-slate-400"> / {sanctioned}</span>
          </div>
          <div className="text-[10px] text-slate-500">+{auxHg} Aux HG</div>
        </div>
        <div className="rounded-lg border border-slate-200 bg-white p-2.5">
          <div className="text-[10px] font-semibold uppercase text-slate-500">Available</div>
          <div className="text-base font-bold text-emerald-700">{seed?.available ?? '—'}</div>
          <div className="text-[10px] text-slate-500">Deployed: {seed?.deployed ?? '—'}</div>
        </div>
        <div className="rounded-lg border border-slate-200 bg-white p-2.5">
          <div className="text-[10px] font-semibold uppercase text-slate-500">Open Drifts</div>
          <div className={`text-base font-bold ${openDrifts > 0 ? 'text-rose-700' : 'text-emerald-700'}`}>
            {openDrifts}
          </div>
          <div className="text-[10px] text-slate-500">
            {board?.conservation ? `Δ=${board.conservation.delta}` : 'Conservation'}
          </div>
        </div>
        <div className="rounded-lg border border-slate-200 bg-white p-2.5">
          <div className="text-[10px] font-semibold uppercase text-slate-500">Equity Gini</div>
          <div className="text-base font-bold text-navy-900">{gini.toFixed(2)}</div>
          <div className="text-[10px] text-slate-500">Target ≤ 0.15</div>
        </div>
      </div>

      {/* Tabs */}
      <Tabs
        activeKey={tab}
        onChange={setTab}
        ariaLabel="Station detail sections"
        items={[
          { key: 'strength', label: 'Strength & Board', icon: <Building2 className="w-3.5 h-3.5" /> },
          { key: 'ops', label: 'Roster & Ops', icon: <Layers className="w-3.5 h-3.5" /> },
          {
            key: 'personnel',
            label: 'Personnel',
            icon: <Users className="w-3.5 h-3.5" />,
            badge: staff.length || undefined,
          },
        ]}
      />

      {tab === 'strength' && (
        <div className="space-y-3 text-xs">
          {/* Rank-wise table */}
          <div className="rounded-lg border border-slate-200 overflow-hidden">
            <div className="px-3 py-2 bg-slate-50 border-b border-slate-200 font-semibold text-navy-900">
              Rank-Wise Strength (Excludes {auxHg} Aux HG/WHG)
            </div>
            <table className="w-full text-xs tabular-nums">
              <thead className="bg-slate-50 border-b border-slate-200 text-slate-600">
                <tr>
                  <th className="py-1.5 px-2.5 text-left">Rank</th>
                  <th className="py-1.5 px-2.5 text-right">Sanctioned</th>
                  <th className="py-1.5 px-2.5 text-right">Actual</th>
                  <th className="py-1.5 px-2.5 text-right">Vacant</th>
                  {board && <th className="py-1.5 px-2.5 text-right">Present</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {(board?.strength ?? strength?.rows ?? []).map((r) => (
                  <tr key={r.rank}>
                    <td className="py-1.5 px-2.5 font-bold text-navy-900">{r.rank}</td>
                    <td className="py-1.5 px-2.5 text-right">{r.sanctioned}</td>
                    <td className="py-1.5 px-2.5 text-right font-semibold">{r.actual}</td>
                    <td
                      className={`py-1.5 px-2.5 text-right font-bold ${
                        r.vacant > 0 ? 'text-amber-700' : 'text-emerald-700'
                      }`}
                    >
                      {r.vacant}
                    </td>
                    {board && (
                      <td className="py-1.5 px-2.5 text-right font-semibold text-navy-800">
                        {'present' in r && typeof r.present === 'number' ? r.present : '—'}
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {/* Case Heads */}
          {board?.cases && board.cases.length > 0 && (
            <div className="rounded-lg border border-slate-200 p-3 space-y-2">
              <div className="font-semibold text-navy-900 flex items-center gap-1.5">
                <FileText className="w-3.5 h-3.5 text-navy-700" />
                Daily Case Heads ({board.date})
              </div>
              <div className="grid grid-cols-5 gap-1.5 text-center tabular-nums">
                {board.cases.map((c) => (
                  <div key={c.head} className="rounded bg-slate-50 border border-slate-100 py-1.5 px-1">
                    <div className="text-[10px] font-semibold text-slate-500">{c.head.replace('_', ' ')}</div>
                    <div className="text-sm font-bold text-navy-900">{c.n}</div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Conservation & Drifts */}
          {board && (
            <div
              className={`rounded-lg border p-3 space-y-1.5 ${
                board.drifts.length > 0
                  ? 'border-rose-200 bg-rose-50/50'
                  : 'border-emerald-200 bg-emerald-50/50'
              }`}
            >
              <div className="font-semibold flex items-center gap-1.5 text-navy-900">
                {board.drifts.length > 0 ? (
                  <AlertTriangle className="w-3.5 h-3.5 text-rose-600" />
                ) : (
                  <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                )}
                Conservation Twin: Δ = {board.conservation.delta} ({board.conservation.bucketed_total} /{' '}
                {board.conservation.actual_total})
              </div>
              {board.drifts.length > 0 ? (
                <ul className="space-y-1 text-[11px] text-rose-800">
                  {board.drifts.map((d) => (
                    <li key={d.id}>
                      <strong>{d.code}</strong> ({d.officer_label}): {d.detail_en}
                    </li>
                  ))}
                </ul>
              ) : (
                <div className="text-[11px] text-emerald-800">All personnel accounted for with zero board drift.</div>
              )}
            </div>
          )}
        </div>
      )}

      {tab === 'ops' && (
        <div className="space-y-3 text-xs">
          {/* Latest Roster */}
          <div className="rounded-lg border border-slate-200 p-3 space-y-2">
            <div className="font-semibold text-navy-900">Latest Roster</div>
            {overview?.latest_roster ? (
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="space-y-0.5">
                  <div className="font-mono text-[11px] text-slate-600">
                    ID: {String(overview.latest_roster.id).slice(0, 12)} · v{overview.latest_roster.version}
                  </div>
                </div>
                <Badge
                  tone={
                    overview.latest_roster.state === 'PUBLISHED'
                      ? 'success'
                      : overview.latest_roster.state === 'APPROVED'
                        ? 'info'
                        : 'warning'
                  }
                >
                  {overview.latest_roster.state}
                </Badge>
              </div>
            ) : (
              <div className="text-slate-500">No roster generated yet for this station.</div>
            )}
          </div>

          {/* Continuity Anchor Pins */}
          <div className="rounded-lg border border-slate-200 p-3 space-y-2">
            <div className="font-semibold text-navy-900 flex items-center gap-1.5">
              <Shield className="w-3.5 h-3.5 text-brass-700" />
              Continuity Anchor Pins ({pins.length})
            </div>
            {pins.length === 0 ? (
              <div className="text-slate-500">No continuity pins configured.</div>
            ) : (
              <div className="divide-y divide-slate-100">
                {pins.map((pin) => (
                  <div
                    key={`${pin.post_code}-${pin.personnel_id}`}
                    className="py-1.5 flex items-center justify-between gap-2"
                  >
                    <div>
                      <div className="font-semibold text-navy-900">{pin.post_label || pin.post_code}</div>
                      <PersonnelLink
                        personnelId={pin.personnel_id}
                        label={pin.officer_label}
                        className="text-slate-600"
                      />
                    </div>
                    <Badge tone={pin.role === 'ANCHOR' ? 'brass' : 'info'}>{pin.role}</Badge>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {tab === 'personnel' && (
        <div className="space-y-2.5 text-xs">
          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={staffQuery}
              onChange={(e) => setStaffQuery(e.target.value)}
              placeholder="Filter by name, rank, belt no., or status…"
              className="w-full rounded-md border border-slate-300 bg-white pl-8 pr-3 py-1.5 text-xs"
            />
          </div>

          <div className="rounded-lg border border-slate-200 divide-y divide-slate-100 max-h-[55vh] overflow-y-auto">
            {filteredStaff.length === 0 ? (
              <div className="p-6 text-center text-slate-500">No matching personnel found.</div>
            ) : (
              filteredStaff.map((p) => (
                <div
                  key={p.id}
                  className="px-3 py-2 flex items-center justify-between gap-2 hover:bg-slate-50"
                >
                  <div className="min-w-0">
                    <PersonnelLink
                      personnelId={p.id}
                      seed={p}
                      label={
                        lang === 'kn' && p.name_kn && !p.name_kn.includes('?') ? p.name_kn : p.name_en
                      }
                      className="font-semibold text-navy-900 truncate block"
                    />
                    <div className="text-[11px] text-slate-500 tabular-nums">
                      {p.rank} · Belt {p.belt_no}
                      {typeof p.su_28d === 'number' ? ` · ${p.su_28d.toFixed(1)} SU` : ''}
                    </div>
                  </div>
                  {p.current_status && (
                    <Badge tone={statusTone(p.current_status)}>
                      {p.current_status.replace(/_/g, ' ')}
                    </Badge>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
};

export const EntityDetailDrawer: React.FC = () => {
  const { current, canGoBack, goBack, close } = useEntityInspector();

  const title = current ? (
    <span className="inline-flex items-center gap-2">
      {canGoBack && (
        <button
          type="button"
          onClick={goBack}
          className="inline-flex items-center gap-1 rounded bg-navy-800 hover:bg-navy-700 px-2 py-0.5 text-xs text-white"
          aria-label="Go back"
        >
          <ArrowLeft className="w-3.5 h-3.5" />
          Back
        </button>
      )}
      <span>{current.kind === 'personnel' ? 'Officer Profile & Workload' : 'Police Station Details'}</span>
    </span>
  ) : null;

  const subtitle =
    current?.kind === 'personnel'
      ? 'Full service details, 28-day strain ledger & leave balances'
      : current?.kind === 'station'
        ? 'Rank-wise strength, conservation twin, continuity pins & personnel'
        : undefined;

  return (
    <Drawer open={Boolean(current)} onClose={close} title={title} subtitle={subtitle}>
      {current?.kind === 'personnel' && (
        <PersonnelDetailBody key={`p-${current.id}`} personnelId={current.id} seed={current.seed} />
      )}
      {current?.kind === 'station' && (
        <StationDetailBody key={`s-${current.id}`} stationId={current.id} seed={current.seed} />
      )}
    </Drawer>
  );
};
