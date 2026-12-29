import React, { useEffect, useState } from 'react';
import { Building2, MapPinned, ShieldCheck } from 'lucide-react';
import type { DistrictStationSummary } from '../../types/api';
import { api } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import { useI18n } from '../../i18n';
import { Badge, Card, StatTile, Tabs } from '../../components/ui';
import { StationLink } from '../../components/EntityPreview';
import { summaryToPreviewSeed } from '../../context/EntityInspectorContext';
import { GiniIndicator } from '../../components/Charts';
import { ResponseDesk } from '../../features/incidents/ResponseDesk';
import { SpecialDeploymentPanel } from './SpecialDeploymentPanel';

type Tab = 'grid' | 'map' | 'deployment';

export const DistrictWorkspace: React.FC = () => {
  const { user } = useAuth();
  const { lang, t } = useI18n();
  const [highlight, setHighlight] = useState<number>();
  const [tab, setTab] = useState<Tab>('grid');
  const [stations, setStations] = useState<DistrictStationSummary[]>([]);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [retry, setRetry] = useState(0);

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
