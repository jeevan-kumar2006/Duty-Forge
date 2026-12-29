import { ResponseDesk } from '../../features/incidents/ResponseDesk';
import { MapPinned } from 'lucide-react';
import React, { useEffect, useState } from 'react';
import {
  Building2,
  Flame,
  Scale,
  ShieldCheck,
  Radar,
  FileDown,
  Lock,
  AlertTriangle,
  Info,
} from 'lucide-react';
import type {
  DistrictStationSummary,
  ShortageRow,
  HarvestPlan,
  ForensicBurdenPoint,
  ReasonCluster,
  ForensicFlag,
  ReportJob,
} from '../../types/api';
import { api } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import { useI18n } from '../../i18n';
import { Badge, Button, Card, StatTile, Tabs } from '../../components/ui';
import { PersonnelLink, StationLink } from '../../components/EntityPreview';
import { summaryToPreviewSeed } from '../../context/EntityInspectorContext';
import { BurdenScatterChart, GiniIndicator } from '../../components/Charts';
import { todayIst } from '../../utils/date';

type Tab = 'map' | 'grid' | 'shortages' | 'equity' | 'harvest' | 'radar' | 'reports';

const REPORT_DEFS: { code: ReportJob['code']; en: string; kn: string }[] = [
  { code: 'R1', en: 'Strength Summary', kn: 'ಬಲಾಬಲ ಸಾರಾಂಶ' },
  { code: 'R2', en: 'Rosters (Daily / Weekly / Monthly)', kn: 'ಕರ್ತವ್ಯ ಪಟ್ಟಿಗಳು' },
  { code: 'R3', en: 'Duty History Ledger', kn: 'ಕರ್ತವ್ಯ ಇತಿಹಾಸ' },
  { code: 'R4', en: 'Leave & Attendance', kn: 'ರಜೆ ಮತ್ತು ಹಾಜರಾತಿ' },
  { code: 'R5', en: 'Workload & Strain Units', kn: 'ಕಾರ್ಯಭಾರ ಮತ್ತು SU' },
  { code: 'R6', en: 'Repeated Assignments', kn: 'ಪುನರಾವರ್ತಿತ ಕರ್ತವ್ಯಗಳು' },
  { code: 'R7', en: 'Shortages & Unfilled Slots', kn: 'ಕೊರತೆ ಮತ್ತು ಖಾಲಿ ಸ್ಲಾಟ್‌ಗಳು' },
  { code: 'R8', en: 'Manual Overrides & Reasons', kn: 'ಓವರ್‌ರೈಡ್ ಮತ್ತು ಕಾರಣಗಳು' },
  { code: 'R9', en: 'Emergency Deployments & Incidents', kn: 'ತುರ್ತು ನಿಯೋಜನೆ ಮತ್ತು ಘಟನೆಗಳು' },
];

export const DistrictWorkspace: React.FC = () => {
  const { user } = useAuth();
  const { lang, t } = useI18n();
  const [highlight, setHighlight] = useState<number>();
  const [tab, setTab] = useState<Tab>('grid');
  const [stations, setStations] = useState<DistrictStationSummary[]>([]);
  const [shortages, setShortages] = useState<ShortageRow[]>([]);
  const [burden, setBurden] = useState<ForensicBurdenPoint[]>([]);
  const [clusters, setClusters] = useState<ReasonCluster[]>([]);
  const [flags, setFlags] = useState<ForensicFlag[]>([]);
  const [reportJobs, setReportJobs] = useState<ReportJob[]>([]);
  const [reportStation, setReportStation] = useState('ALL');

  // Bandobast planner state
  const [harvestForm, setHarvestForm] = useState(() => ({
    event_name: 'Town Hall VIP Bandobast',
    window: `${todayIst()} 10:00–16:00 (6h)`,
    transit_h: 2,
    pc: 10,
    hc: 2,
  }));
  const [harvestPlan, setHarvestPlan] = useState<HarvestPlan | null>(null);

  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError('');
    async function loadTab() {
      if (tab === 'map') return;
      if (tab === 'radar') {
        const [points, reasons, alerts] = await Promise.all([
          api.getForensicsBurden(), api.getForensicsClusters(), api.getForensicsFlags(),
        ]);
        if (active) {
          setBurden(points);
          setClusters(reasons);
          setFlags(alerts);
        }
      } else if (tab === 'shortages') {
        const rows = await api.getShortages();
        if (active) setShortages(rows);
      } else if (tab !== 'harvest') {
        const rows = await api.getDistrictDashboard();
        if (active) setStations(user?.role === 'DYSP' && user.subdivision_id
          ? rows.filter(s => s.subdivision_id === user.subdivision_id)
          : rows);
      }
    }
    loadTab().catch(err => {
      if (active) setError(err instanceof Error ? err.message : 'Unable to load district data.');
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [tab, user, retry]);

  const handleRunHarvest = async () => {
    const plan = await api.simulateHarvest({
      event_name: harvestForm.event_name,
      window: harvestForm.window,
      transit_h: harvestForm.transit_h,
      quota: { PC: harvestForm.pc, HC: harvestForm.hc },
    });
    setHarvestPlan(plan);
  };

  const handleExport = async (code: ReportJob['code'], fmt: 'pdf' | 'csv') => {
    try {
      const job = await api.exportReport(code, fmt, { station_id: reportStation });
      setReportJobs((prev) => [job, ...prev]);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to export report.');
    }
  };

  const handleDownload = async (job: ReportJob) => {
    if (!job.download_url) return;
    try {
      await api.downloadReportFile(job.download_url, `${job.code}_${job.id}.${job.fmt}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to download report file.');
    }
  };

  const totals = stations.reduce(
    (acc, s) => ({
      sanctioned: acc.sanctioned + s.sanctioned,
      actual: acc.actual + s.actual,
      vacant: acc.vacant + s.vacant,
      available: acc.available + s.available,
      deployed: acc.deployed + (s.deployed ?? 0),
    }),
    { sanctioned: 0, actual: 0, vacant: 0, available: 0, deployed: 0 },
  );

  const tabs: { key: Tab; label: string; icon: React.ReactNode }[] = [
    { key: 'grid', label: t('nav.districtGrid'), icon: <Building2 className="w-3.5 h-3.5" /> },
    ...(['SP','DYSP'].includes(user?.role ?? '') ? [{ key: 'map' as const, label: lang === 'kn' ? 'ನಕ್ಷೆ ಮತ್ತು ತುರ್ತು ಸೇವೆ' : 'Map & Emergencies', icon: <MapPinned size={15}/> }] : []),
    { key: 'shortages', label: t('nav.shortages'), icon: <Flame className="w-3.5 h-3.5" /> },
    { key: 'equity', label: 'Workload Balance', icon: <Scale className="w-3.5 h-3.5" /> },
    { key: 'harvest', label: 'Bandobast Planner', icon: <ShieldCheck className="w-3.5 h-3.5" /> },
    { key: 'radar', label: 'Override Review', icon: <Radar className="w-3.5 h-3.5" /> },
    { key: 'reports', label: t('nav.reports'), icon: <FileDown className="w-3.5 h-3.5" /> },
  ];

  return (
    <div className="space-y-4">
      {/* Scope Indicator */}
      <div className="flex flex-wrap items-center justify-between gap-2 bg-white border border-slate-200 rounded-lg px-4 py-2 text-xs">
        <div className="flex items-center gap-2">
          <Badge tone={user?.role === 'DYSP' ? 'warning' : 'navy'}>
            {user?.role === 'DYSP' ? t('district.subdivisionScope') : t('district.districtScope')}
          </Badge>
          <span className="text-slate-600">
            Showing <strong>{stations.length}</strong> police station(s) in Shivamogga District
          </span>
        </div>
      </div>

      {/* Sub-tabs */}
      <div className="border-b border-slate-200 pb-2">
        <Tabs items={tabs} activeKey={tab} onChange={setTab} ariaLabel={t('nav.district')} />
      </div>

      {tab === 'map' ? (
        <ResponseDesk key={user?.id} district onGrid={id => {setHighlight(id); setTab('grid')}}/>
      ) : loading ? (
        <div role="status" className="p-4 text-sm text-slate-600">Loading district data...</div>
      ) : error ? (
        <div role="alert" className="flex items-center gap-3 p-4 text-sm text-rose-700">
          {error}
          <Button size="sm" onClick={() => setRetry(n => n + 1)}>Retry</Button>
        </div>
      ) : (
      <>
      {/* District Strength Grid */}
      {tab === 'grid' && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
            <StatTile label="Sanctioned" value={totals.sanctioned} tone="navy" />
            <StatTile label="Actual" value={totals.actual} />
            <StatTile label="Vacant" value={totals.vacant} tone={totals.vacant > 5 ? 'danger' : 'warning'} />
            <StatTile label="Available" value={totals.available} tone="success" />
            <StatTile label="Deployed" value={stations.some(s => s.deployed == null) ? 'N/A' : totals.deployed} />
          </div>
          <Card title={t('district.strengthGridTitle')} bodyClassName="p-0">
            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left">
                <thead className="bg-slate-50 text-slate-700 uppercase text-xs border-b border-slate-200">
                  <tr>
                    <th className="py-2.5 px-3">Station</th>
                    <th className="py-2.5 px-3">Sub-Division</th>
                    <th className="py-2.5 px-3 text-right">Sanctioned</th>
                    <th className="py-2.5 px-3 text-right">Actual</th>
                    <th className="py-2.5 px-3 text-right">Vacant</th>
                    <th className="py-2.5 px-3 text-right">Available</th>
                    <th className="py-2.5 px-3 text-right">Deployed</th>
                    <th className="py-2.5 px-3">SU Gini</th>
                    <th className="py-2.5 px-3">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 tabular-nums">
                  {stations.map((s) => (
                    <tr key={s.station_id} className={highlight === s.station_id ? "bg-sky-100" : "hover:bg-slate-50"}>
                      <td className="py-2.5 px-3 font-bold text-navy-900">
                        <StationLink
                          stationId={s.station_id}
                          seed={summaryToPreviewSeed(s)}
                          label={lang === 'kn' ? s.name_kn : s.name_en}
                          className="font-bold text-navy-900"
                        />
                        <span className="ml-1.5 text-xs font-mono font-normal text-slate-600">
                          {s.code}
                        </span>
                      </td>
                      <td className="py-2.5 px-3 text-slate-500">{s.subdivision_name}</td>
                      <td className="py-2.5 px-3 text-right">{s.sanctioned}</td>
                      <td className="py-2.5 px-3 text-right font-semibold">{s.actual}</td>
                      <td className={`py-2.5 px-3 text-right font-bold ${s.vacant > 5 ? 'text-rose-700' : 'text-slate-600'}`}>
                        {s.vacant}
                      </td>
                      <td className="py-2.5 px-3 text-right text-emerald-700 font-semibold">{s.available}</td>
                      <td className="py-2.5 px-3 text-right">{s.deployed ?? 'N/A'}</td>
                      <td className="py-2.5 px-3">
                        <GiniIndicator value={s.gini} />
                      </td>
                      <td className="py-2.5 px-3">
                        {s.deficit > 0 ? (
                          <Badge tone="warning">Shortage −{s.deficit}</Badge>
                        ) : (
                          <Badge tone="success">Balanced</Badge>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </div>
      )}

      {/* Shortage Heat Map */}
      {tab === 'shortages' && (
        <Card title={t('district.shortageMapTitle')} bodyClassName="p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 text-slate-700 uppercase text-xs border-b border-slate-200">
                <tr>
                  <th className="py-2.5 px-3">Station</th>
                  <th className="py-2.5 px-3">Duty / Rank</th>
                  <th className="py-2.5 px-3">Block</th>
                  <th className="py-2.5 px-3 text-right">Required</th>
                  <th className="py-2.5 px-3 text-right">Eligible</th>
                  <th className="py-2.5 px-3 text-right">Deficit</th>
                  <th className="py-2.5 px-3">Dominant Cause</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 tabular-nums">
                {shortages.map((sh, i) => (
                  <tr key={i} className={sh.deficit >= 3 ? 'bg-rose-50/60' : 'bg-amber-50/30'}>
                    <td className="py-2.5 px-3 font-bold text-navy-900">
                      <StationLink
                        stationId={sh.station_id}
                        seed={stations.find((st) => st.station_id === sh.station_id)
                          ? summaryToPreviewSeed(stations.find((st) => st.station_id === sh.station_id)!)
                          : { station_id: sh.station_id, name_en: sh.station_name }}
                        label={sh.station_name}
                        className="font-bold text-navy-900"
                      />
                    </td>
                    <td className="py-2.5 px-3">
                      <Badge tone="navy">{sh.rank}</Badge>
                    </td>
                    <td className="py-2.5 px-3 font-mono text-xs">{sh.block}</td>
                    <td className="py-2.5 px-3 text-right">{sh.required}</td>
                    <td className="py-2.5 px-3 text-right">{sh.eligible ?? 'N/A'}</td>
                    <td className="py-2.5 px-3 text-right font-bold text-rose-700">−{sh.deficit}</td>
                    <td className="py-2.5 px-3 text-slate-700">{sh.dominant_cause}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {/* Equity Panel */}
      {tab === 'equity' && (
        <Card title={t('district.equityTitle')} subtitle="Target station SU Gini ≤ 0.15 across non-auxiliary officers (28-day rolling window).">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {stations.map((s) => (
              <div key={s.station_id} className="border border-slate-200 rounded-lg p-3.5 flex items-center justify-between">
                <div>
                  <div className="font-bold text-navy-900 text-sm">
                    <StationLink
                      stationId={s.station_id}
                      seed={summaryToPreviewSeed(s)}
                      label={lang === 'kn' ? s.name_kn : s.name_en}
                      className="font-bold text-navy-900"
                    />
                  </div>
                  <div className="text-xs text-slate-500 mt-0.5">{s.subdivision_name} • {s.actual} non-aux staff</div>
                </div>
                <div className="text-right">
                  <GiniIndicator value={s.gini} />
                  <div className="text-[10px] mt-1 font-semibold">
                    {s.gini <= 0.15 ? (
                      <span className="text-emerald-700">Within Target</span>
                    ) : (
                      <span className="text-amber-700">Above 0.15 Alert</span>
                    )}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}

      {/* Bandobast Safe-Harvest Planner */}
      {tab === 'harvest' && (
        <div className="space-y-4">
          <Card title={t('district.harvestTitle')} subtitle={t('district.harvestSub')}>
            <div className="grid grid-cols-1 md:grid-cols-5 gap-3 text-xs items-end">
              <div className="md:col-span-2">
                <label htmlFor="harvest-event" className="font-semibold text-slate-700 block mb-1">Bandobast Event</label>
                <input
                  id="harvest-event"
                  value={harvestForm.event_name}
                  onChange={(e) => setHarvestForm({ ...harvestForm, event_name: e.target.value })}
                  className="w-full rounded border border-slate-300 px-2.5 py-2"
                />
              </div>
              <div>
                <label htmlFor="harvest-pc" className="font-semibold text-slate-700 block mb-1">PC Quota</label>
                <input
                  id="harvest-pc"
                  type="number"
                  value={harvestForm.pc}
                  onChange={(e) => setHarvestForm({ ...harvestForm, pc: Number(e.target.value) })}
                  className="w-full rounded border border-slate-300 px-2.5 py-2 tabular-nums"
                />
              </div>
              <div>
                <label htmlFor="harvest-hc" className="font-semibold text-slate-700 block mb-1">HC Quota</label>
                <input
                  id="harvest-hc"
                  type="number"
                  value={harvestForm.hc}
                  onChange={(e) => setHarvestForm({ ...harvestForm, hc: Number(e.target.value) })}
                  className="w-full rounded border border-slate-300 px-2.5 py-2 tabular-nums"
                />
              </div>
              <Button type="button" variant="primary" onClick={handleRunHarvest}>
                {t('district.runHarvest')}
              </Button>
            </div>
          </Card>

          {harvestPlan && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3 bg-emerald-50 border border-emerald-200 rounded-lg px-4 py-2.5 text-xs">
                <div className="flex items-center gap-2 font-semibold text-emerald-900">
                  <Lock className="w-4 h-4 text-emerald-700" />
                  All Survival Skeletons Locked (SHO + Sentry + ERSS) • Drawn:{' '}
                  {Object.entries(harvestPlan.drawn_total)
                    .map(([k, v]) => `${v}/${harvestPlan.quota[k]} ${k}`)
                    .join(', ')}
                </div>
                <Badge tone="neutral">{harvestPlan.latency_ms.toFixed(1)} ms (&lt;20 ms target)</Badge>
              </div>

              {harvestPlan.unmet.length > 0 && (
                <div className="bg-amber-50 border border-amber-300 rounded-lg p-3 text-xs text-amber-900 flex items-start gap-2">
                  <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
                  <div>
                    <strong>{t('district.unmetQuota')}:</strong>{' '}
                    {harvestPlan.unmet.map((u) => `${u.count} ${u.rank} — ${u.reason}`).join(' | ')}
                  </div>
                </div>
              )}

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {harvestPlan.stations.map((st) => (
                  <Card
                    key={st.station_id}
                    title={
                      <StationLink
                        stationId={st.station_id}
                        seed={stations.find((s) => s.station_id === st.station_id)
                          ? summaryToPreviewSeed(stations.find((s) => s.station_id === st.station_id)!)
                          : { station_id: st.station_id, name_en: st.station_name }}
                        label={st.station_name}
                        className="font-semibold text-navy-900"
                      />
                    }
                    actions={
                      <Badge tone="success">
                        <Lock className="w-2.5 h-2.5" />
                        {t('district.skeletonLocked')}
                      </Badge>
                    }
                  >
                    <div className="grid grid-cols-3 gap-2 text-center text-xs mb-3 tabular-nums">
                      <div className="bg-slate-50 rounded p-1.5 border border-slate-200">
                        <div className="text-[10px] text-slate-500">Skeleton</div>
                        <div className="font-bold text-navy-900">{st.skeleton_required}</div>
                      </div>
                      <div className="bg-slate-50 rounded p-1.5 border border-slate-200">
                        <div className="text-[10px] text-slate-500">Drawn</div>
                        <div className="font-bold text-emerald-700">{st.drawn.length}</div>
                      </div>
                      <div className="bg-slate-50 rounded p-1.5 border border-slate-200">
                        <div className="text-[10px] text-slate-500">Post Slack</div>
                        <div className="font-bold text-navy-900">{st.post_harvest_slack}</div>
                      </div>
                    </div>
                    {st.drawn.length === 0 ? (
                      <div className="text-xs text-slate-500 italic">0 drawn — protected against deficit.</div>
                    ) : (
                      <div className="flex flex-wrap gap-1.5">
                        {st.drawn.map((o) => (
                          <span
                            key={o.personnel_id}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-navy-50 border border-navy-200 text-[11px] font-mono text-navy-900"
                          >
                            <PersonnelLink
                              personnelId={o.personnel_id}
                              seed={{
                                id: o.personnel_id,
                                label: o.label,
                                rank: o.rank,
                                su_28d: o.su_28d,
                                station_id: st.station_id,
                              }}
                              label={o.label}
                              className="font-mono font-semibold text-navy-900"
                            />{' '}
                            <span className="text-slate-500">({o.su_28d} SU)</span>
                          </span>
                        ))}
                      </div>
                    )}
                  </Card>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Forensic Radar */}
      {tab === 'radar' && (
        <div className="space-y-4">
          <div className="bg-sky-50 border border-sky-200 rounded-lg px-4 py-2 text-xs text-sky-900 flex items-center gap-2">
            <Info className="w-4 h-4 text-sky-600 shrink-0" />
            <span>
              <strong>{t('app.advisoryOnly')}:</strong> {t('district.radarSub')}
            </span>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
            <div className="lg:col-span-7">
              <Card title="Directional Override Burden Δ (SU Added vs Removed)">
                <BurdenScatterChart points={burden} />
              </Card>
            </div>
            <div className="lg:col-span-5">
              <Card title="Flagged Advisory Signals">
                <div className="space-y-2.5 text-xs">
                  {flags.map((f) => (
                    <div
                      key={f.id}
                      className={`p-3 rounded-lg border ${
                        f.severity === 'HIGH'
                          ? 'bg-rose-50/70 border-rose-200'
                          : 'bg-amber-50/70 border-amber-200'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2 mb-1">
                        <Badge tone={f.severity === 'HIGH' ? 'danger' : 'warning'}>{f.kind}</Badge>
                        <span className="text-[10px] font-semibold text-slate-600">{f.station_name}</span>
                      </div>
                      <div className="font-bold text-navy-900">{f.summary}</div>
                      <p className="text-[11px] text-slate-600 mt-0.5">{f.detail}</p>
                    </div>
                  ))}
                </div>
              </Card>
            </div>
          </div>

          <Card title="Override Reason Categories">
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
              {clusters.map((cl) => (
                <div
                  key={cl.cluster_id}
                  className={`border rounded-lg p-3 ${
                    cl.label === 'VAGUE' ? 'bg-rose-50/40 border-rose-200' : 'bg-slate-50 border-slate-200'
                  }`}
                >
                  <div className="flex items-center justify-between mb-1">
                    <Badge tone={cl.label === 'VAGUE' ? 'danger' : 'info'}>{cl.label}</Badge>
                    <span className="font-bold tabular-nums">{cl.share_pct}%</span>
                  </div>
                  <div className="text-[11px] text-slate-500 mb-2 tabular-nums">
                    {cl.count} overrides • Vague score {cl.vague_score.toFixed(2)}
                  </div>
                  <div className="space-y-1">
                    {cl.examples.map((ex, i) => (
                      <div key={i} className="text-[11px] text-slate-700 italic truncate">
                        {ex}
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </Card>
        </div>
      )}

      {/* R1–R8 Reports */}
      {tab === 'reports' && (
        <div className="space-y-4">
          <Card
            title={t('district.reportsTitle')}
            subtitle="Export operational reports in PDF or CSV format."
            actions={
              <select
                aria-label="Filter reports by station"
                value={reportStation}
                onChange={(e) => setReportStation(e.target.value)}
                className="rounded border border-slate-300 px-2.5 min-h-[36px] text-xs bg-white"
              >
                <option value="ALL">All Authorized Stations</option>
                {stations.map((s) => (
                  <option key={s.station_id} value={String(s.station_id)}>
                    {s.name_en}
                  </option>
                ))}
              </select>
            }
          >
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
              {REPORT_DEFS.map((r) => (
                <div key={r.code} className="border border-slate-200 rounded-lg p-3 flex flex-col justify-between gap-3">
                  <div>
                    <Badge tone="navy" className="font-mono">
                      {r.code}
                    </Badge>
                    <div className="font-bold text-navy-900 mt-1.5">{lang === 'kn' ? r.kn : r.en}</div>
                  </div>
                  <div className="flex gap-1.5">
                    <Button size="sm" variant="primary" className="flex-1" onClick={() => handleExport(r.code, 'pdf')}>
                      PDF
                    </Button>
                    <Button size="sm" className="flex-1" onClick={() => handleExport(r.code, 'csv')}>
                      CSV
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          </Card>

          {reportJobs.length > 0 && (
            <Card title="Recent Exports">
              <div className="divide-y divide-slate-100 text-xs">
                {reportJobs.map((j) => (
                  <div key={j.id} className="py-2 flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone={j.fallback_notice ? 'warning' : 'success'}>
                        {j.code} {j.fmt.toUpperCase()}
                      </Badge>
                      {j.fallback_notice && (
                        <span className="text-[11px] text-amber-800">{j.fallback_notice}</span>
                      )}
                      {j.sha256 && (
                        <code className="text-xs text-slate-600 font-mono">
                          SHA-256: {j.sha256.slice(0, 12)}…
                        </code>
                      )}
                    </div>
                    <div className="flex items-center gap-3">
                      <span className="text-xs text-slate-600">{j.generated_at.slice(0, 19).replace('T', ' ')}</span>
                      {j.download_url && (
                        <Button size="sm" variant="primary" onClick={() => handleDownload(j)}>
                          <FileDown className="w-3.5 h-3.5" />
                          Download
                        </Button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </Card>
          )}
        </div>
      )}
      </>
      )}
    </div>
  );
};
