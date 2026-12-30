import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  BarChart3,
  Building2,
  Download,
  FileSpreadsheet,
  FileText,
  MapPinned,
  ShieldCheck,
} from 'lucide-react';
import type {
  DistrictStationSummary,
  ForensicBurdenPoint,
  ForensicFlag,
  ReasonCluster,
  ReportJob,
  ShortageRow,
} from '../../types/api';
import { api } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import { useI18n } from '../../i18n';
import { Badge, Button, Card, StatTile, Tabs } from '../../components/ui';
import { PersonnelLink, StationLink } from '../../components/EntityPreview';
import { summaryToPreviewSeed } from '../../context/EntityInspectorContext';
import { GiniIndicator } from '../../components/Charts';
import { ResponseDesk } from '../../features/incidents/ResponseDesk';
import { SpecialDeploymentPanel } from './SpecialDeploymentPanel';

type Tab = 'grid' | 'map' | 'deployment' | 'analytics' | 'reports';

const REPORT_ITEMS: { code: ReportJob['code']; title: string; desc: string }[] = [
  { code: 'R1', title: 'R1 · Strength Report', desc: 'Station-wise and rank-wise sanctioned, actual, and vacant strength.' },
  { code: 'R2', title: 'R2 · Duty Rosters', desc: 'Daily, weekly, and monthly rosters with approval state and version.' },
  { code: 'R3', title: 'R3 · Personnel Duty History', desc: 'Historical assignments, shift timings, and duty completion records.' },
  { code: 'R4', title: 'R4 · Leave & Attendance', desc: 'Leave requests, approvals, balances, and daily roll-call attendance.' },
  { code: 'R5', title: 'R5 · Workload Distribution', desc: '28-day duty load, night shifts, and station workload balance.' },
  { code: 'R6', title: 'R6 · Repeated Duty Assignments', desc: 'Officers assigned repeatedly to the same duty template.' },
  { code: 'R7', title: 'R7 · Shortages & Unfilled Duties', desc: 'Unfilled slots, dominant blocking gates, and root causes.' },
  { code: 'R8', title: 'R8 · Manual Overrides & Reasons', desc: 'Manual roster modifications, authorizing officer, and logged justifications.' },
  { code: 'R9', title: 'R9 · Emergency Deployments', desc: 'Incident response assignments, statuses, and response timelines.' },
];

export const DistrictWorkspace: React.FC = () => {
  const { user } = useAuth();
  const { lang, t } = useI18n();
  const [highlight, setHighlight] = useState<number>();
  const [tab, setTab] = useState<Tab>('grid');
  const [stations, setStations] = useState<DistrictStationSummary[]>([]);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [retry, setRetry] = useState(0);

  // Analytics state (shortages, workload burden, override flags & clusters)
  const [shortages, setShortages] = useState<ShortageRow[]>([]);
  const [burden, setBurden] = useState<ForensicBurdenPoint[]>([]);
  const [flags, setFlags] = useState<ForensicFlag[]>([]);
  const [clusters, setClusters] = useState<ReasonCluster[]>([]);
  const [loadingAnalytics, setLoadingAnalytics] = useState(false);

  // Reports state (R1–R9 CSV & A4 PDF)
  const [reportStation, setReportStation] = useState<string>('ALL');
  const [reportFrom, setReportFrom] = useState<string>('');
  const [reportTo, setReportTo] = useState<string>('');
  const [exportingKey, setExportingKey] = useState<string | null>(null);
  const [recentJobs, setRecentJobs] = useState<ReportJob[]>([]);
  const [reportMsg, setReportMsg] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);

  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const rows = await api.getDistrictDashboard();
        if (!active) return;
        setStations(
          user?.role === 'DYSP' && user.subdivision_id
            ? rows.filter((s) => s.subdivision_id === user.subdivision_id)
            : rows,
        );
        setError('');
      } catch (err) {
        if (active) setError(err instanceof Error ? err.message : 'Unable to load district data.');
      } finally {
        if (active) setLoading(false);
      }
    };
    setLoading(true);
    void load();

    const onRefresh = () => {
      void load();
    };
    window.addEventListener('df:refresh', onRefresh);
    return () => {
      active = false;
      window.removeEventListener('df:refresh', onRefresh);
    };
  }, [user, retry]);

  useEffect(() => {
    if (tab !== 'analytics') return;
    let alive = true;
    setLoadingAnalytics(true);
    Promise.all([
      api.getShortages().catch(() => []),
      api.getForensicsBurden().catch(() => []),
      api.getForensicsFlags().catch(() => []),
      api.getForensicsClusters().catch(() => []),
    ])
      .then(([sh, bd, fl, cl]) => {
        if (!alive) return;
        setShortages(sh);
        setBurden(bd);
        setFlags(fl);
        setClusters(cl);
      })
      .finally(() => {
        if (alive) setLoadingAnalytics(false);
      });
    return () => {
      alive = false;
    };
  }, [tab]);

  const handleExportReport = async (code: ReportJob['code'], fmt: 'csv' | 'pdf') => {
    const key = `${code}-${fmt}`;
    setExportingKey(key);
    setReportMsg(null);
    try {
      const params: Record<string, string> = {};
      if (reportStation !== 'ALL') params.station_id = reportStation;
      if (reportFrom) params.from_date = reportFrom;
      if (reportTo) params.to_date = reportTo;
      const job = await api.exportReport(code, fmt, params);
      setRecentJobs((prev) => [job, ...prev.slice(0, 7)]);
      if (job.download_url) {
        const ext = job.fmt === 'pdf' ? 'pdf' : job.fmt === 'html' ? 'html' : 'csv';
        await api.downloadReportFile(job.download_url, `${code}_${new Date().toISOString().slice(0, 10)}.${ext}`);
      }
      setReportMsg({
        kind: 'ok',
        text: `${code} (${job.fmt.toUpperCase()}) generated and downloaded.`,
      });
    } catch (err) {
      setReportMsg({
        kind: 'err',
        text: err instanceof Error ? err.message : `Failed to export ${code}.`,
      });
    } finally {
      setExportingKey(null);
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
    ...(['SP', 'DYSP'].includes(user?.role ?? '')
      ? [
          {
            key: 'map' as const,
            label: lang === 'kn' ? 'ನಕ್ಷೆ ಮತ್ತು ತುರ್ತು ಸೇವೆ' : 'Map & Emergencies',
            icon: <MapPinned className="w-3.5 h-3.5" />,
          },
        ]
      : []),
    {
      key: 'deployment',
      label: lang === 'kn' ? 'ವಿಶೇಷ ನಿಯೋಜನೆ' : 'Special Deployment',
      icon: <ShieldCheck className="w-3.5 h-3.5" />,
    },
    {
      key: 'analytics',
      label: lang === 'kn' ? 'ವಿಶ್ಲೇಷಣೆ' : 'Workload & Overrides',
      icon: <BarChart3 className="w-3.5 h-3.5" />,
    },
    {
      key: 'reports',
      label: lang === 'kn' ? 'R1–R9 ವರದಿಗಳು' : 'Reports (R1–R9)',
      icon: <FileText className="w-3.5 h-3.5" />,
    },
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
      <div className="border-b border-slate-200 pb-2 overflow-x-auto">
        <Tabs items={tabs} activeKey={tab} onChange={setTab} ariaLabel={t('nav.district')} />
      </div>

      {tab === 'map' && (
        <ResponseDesk
          key={user?.id}
          district
          onGrid={(id) => {
            setHighlight(id);
            setTab('grid');
          }}
        />
      )}

      {tab === 'deployment' && <SpecialDeploymentPanel stations={stations} />}

      {tab === 'analytics' && (
        <div className="space-y-4">
          {loadingAnalytics ? (
            <div className="p-4 text-xs text-slate-500">Loading workload, shortage, and override analytics…</div>
          ) : (
            <>
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
                <Card
                  title="Station Shortages & Unfilled Duties"
                  subtitle="Stations with active staffing deficits or unfilled duty slots."
                  bodyClassName="p-0"
                >
                  {shortages.length === 0 ? (
                    <div className="p-6 text-center text-xs text-slate-500">No active shortages reported across authorized stations.</div>
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="w-full text-xs text-left">
                        <thead className="bg-slate-50 text-slate-600 uppercase text-[10px] border-b border-slate-200">
                          <tr>
                            <th className="py-2 px-3">Station</th>
                            <th className="py-2 px-3">Date / Post</th>
                            <th className="py-2 px-3">Cause</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {shortages.slice(0, 20).map((s, idx) => (
                            <tr key={`${s.station_id}-${idx}`}>
                              <td className="py-2 px-3 font-semibold text-navy-900">{s.station_name}</td>
                              <td className="py-2 px-3 tabular-nums text-slate-700">{s.block} · {s.rank} (−{s.deficit})</td>
                              <td className="py-2 px-3"><Badge tone="warning">{s.dominant_cause}</Badge></td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </Card>

                <Card
                  title="Override Advisory Flags"
                  subtitle="Workload imbalance, repeated relief, and beneficiary concentration flags (configured via station radar rules)."
                >
                  {flags.length === 0 ? (
                    <div className="py-6 text-center text-xs text-slate-500">No override anomaly flags in the current 60-day window.</div>
                  ) : (
                    <div className="space-y-2">
                      {flags.slice(0, 10).map((f) => (
                        <div key={f.id} className="rounded-lg border border-amber-200 bg-amber-50/60 p-3 text-xs flex items-start gap-2">
                          <AlertTriangle className="w-4 h-4 text-amber-700 shrink-0 mt-0.5" />
                          <div className="min-w-0">
                            <div className="font-semibold text-navy-900 flex items-center gap-2">
                              <span>{f.kind.replace(/_/g, ' ')}</span>
                              <Badge tone="warning">{f.station_name}</Badge>
                            </div>
                            <p className="text-slate-700 mt-0.5">{f.detail}</p>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </Card>
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
                <Card
                  title="Override Burden Balance (60 Days)"
                  subtitle="Net duty load added vs. removed via manual overrides per officer."
                  bodyClassName="p-0"
                >
                  {burden.length === 0 ? (
                    <div className="p-6 text-center text-xs text-slate-500">No manual overrides recorded in the last 60 days.</div>
                  ) : (
                    <div className="overflow-x-auto max-h-72 overflow-y-auto">
                      <table className="w-full text-xs text-left">
                        <thead className="bg-slate-50 text-slate-600 uppercase text-[10px] border-b border-slate-200 sticky top-0">
                          <tr>
                            <th className="py-2 px-3">Officer</th>
                            <th className="py-2 px-3 text-right">Removed</th>
                            <th className="py-2 px-3 text-right">Added</th>
                            <th className="py-2 px-3 text-right">Net SU</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 tabular-nums">
                          {burden.slice(0, 25).map((b) => (
                            <tr key={b.personnel_id}>
                              <td className="py-2 px-3 font-medium">
                                <PersonnelLink personnelId={b.personnel_id} label={b.label} />
                              </td>
                              <td className="py-2 px-3 text-right text-emerald-700">−{b.su_removed.toFixed(1)}</td>
                              <td className="py-2 px-3 text-right text-rose-700">+{b.su_added.toFixed(1)}</td>
                              <td className="py-2 px-3 text-right font-bold text-navy-900">{b.net_burden.toFixed(1)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </Card>

                <Card
                  title="Override Reason Patterns"
                  subtitle="Grouped manual override justifications across authorized stations."
                >
                  {clusters.length === 0 ? (
                    <div className="py-6 text-center text-xs text-slate-500">Not enough override entries to group reason patterns yet.</div>
                  ) : (
                    <div className="space-y-2 text-xs">
                      {clusters.map((cl) => (
                        <div key={cl.cluster_id} className="rounded-lg border border-slate-200 p-3 flex items-center justify-between gap-2">
                          <div className="min-w-0">
                            <div className="font-semibold text-navy-900 truncate">{cl.label}</div>
                            {cl.examples[0] && (
                              <div className="text-[11px] text-slate-500 truncate mt-0.5">“{cl.examples[0]}”</div>
                            )}
                          </div>
                          <div className="flex items-center gap-1.5 shrink-0">
                            {cl.label === 'VAGUE' && <Badge tone="warning">Vague</Badge>}
                            <Badge tone="neutral">{cl.count} ({Math.round(cl.share_pct)}%)</Badge>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </Card>
              </div>
            </>
          )}
        </div>
      )}

      {tab === 'reports' && (
        <div className="space-y-4">
          {reportMsg && (
            <div
              role="status"
              className={`rounded-lg border px-4 py-2.5 text-xs font-medium ${
                reportMsg.kind === 'ok'
                  ? 'bg-emerald-50 border-emerald-200 text-emerald-900'
                  : 'bg-rose-50 border-rose-200 text-rose-900'
              }`}
            >
              {reportMsg.text}
            </div>
          )}

          <Card
            title="Report Filters"
            subtitle="Scope exports by station and optional date range before generating CSV or A4 PDF."
          >
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Station</label>
                <select
                  value={reportStation}
                  onChange={(e) => setReportStation(e.target.value)}
                  className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-2"
                >
                  <option value="ALL">All Authorized Stations</option>
                  {stations.map((s) => (
                    <option key={s.station_id} value={String(s.station_id)}>
                      {lang === 'kn' ? s.name_kn : s.name_en}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">From Date (Optional)</label>
                <input
                  type="date"
                  value={reportFrom}
                  onChange={(e) => setReportFrom(e.target.value)}
                  className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-2 tabular-nums"
                />
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">To Date (Optional)</label>
                <input
                  type="date"
                  value={reportTo}
                  onChange={(e) => setReportTo(e.target.value)}
                  className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-2 tabular-nums"
                />
              </div>
            </div>
          </Card>

          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
            {REPORT_ITEMS.map((item) => (
              <Card key={item.code} title={item.title} subtitle={item.desc}>
                <div className="flex items-center gap-2 pt-1">
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={exportingKey !== null}
                    onClick={() => void handleExportReport(item.code, 'csv')}
                  >
                    <FileSpreadsheet className="w-3.5 h-3.5" />
                    {exportingKey === `${item.code}-csv` ? 'Exporting…' : 'CSV'}
                  </Button>
                  <Button
                    size="sm"
                    variant="primary"
                    disabled={exportingKey !== null}
                    onClick={() => void handleExportReport(item.code, 'pdf')}
                  >
                    <Download className="w-3.5 h-3.5" />
                    {exportingKey === `${item.code}-pdf` ? 'Generating…' : 'A4 PDF'}
                  </Button>
                </div>
              </Card>
            ))}
          </div>

          {recentJobs.length > 0 && (
            <Card title="Recent Exports" bodyClassName="p-0">
              <div className="divide-y divide-slate-100 text-xs">
                {recentJobs.map((j) => (
                  <div key={j.id} className="px-4 py-2.5 flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <span className="font-bold text-navy-900">{j.code}</span>{' '}
                      <span className="text-slate-600">{j.title_en}</span>
                      <span className="ml-2 font-mono text-[10px] text-slate-400">SHA256: {j.sha256.slice(0, 12)}</span>
                    </div>
                    <Badge tone="navy">{j.fmt.toUpperCase()}</Badge>
                  </div>
                ))}
              </div>
            </Card>
          )}
        </div>
      )}

      {tab === 'grid' &&
        (loading ? (
          <div role="status" className="p-4 text-sm text-slate-600">
            Loading district data...
          </div>
        ) : error ? (
          <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
            <p>{error}</p>
            <button type="button" className="mt-2 font-semibold underline" onClick={() => setRetry((v) => v + 1)}>
              Retry
            </button>
          </div>
        ) : (
          <div className="space-y-4">
            <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
              <StatTile label="Sanctioned" value={totals.sanctioned} tone="navy" />
              <StatTile label="Actual" value={totals.actual} />
              <StatTile label="Vacant" value={totals.vacant} tone={totals.vacant > 5 ? 'danger' : 'warning'} />
              <StatTile label="Available" value={totals.available} tone="success" />
              <StatTile label="Deployed" value={totals.deployed} />
            </div>

            <Card title="Station × Rank Manpower Grid" bodyClassName="p-0">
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
                      <th className="py-2.5 px-3 text-right">On Duty</th>
                      <th className="py-2.5 px-3">Fairness</th>
                      <th className="py-2.5 px-3">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 tabular-nums">
                    {stations.map((s) => (
                      <tr key={s.station_id} className={highlight === s.station_id ? 'bg-sky-100' : 'hover:bg-slate-50'}>
                        <td className="py-2.5 px-3 font-bold text-navy-900">
                          <StationLink
                            stationId={s.station_id}
                            seed={summaryToPreviewSeed(s)}
                            label={lang === 'kn' ? s.name_kn : s.name_en}
                            className="font-bold text-navy-900"
                          />
                          <span className="ml-1.5 text-xs font-mono font-normal text-slate-600">{s.code}</span>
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
        ))}
    </div>
  );
};
