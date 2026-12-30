import React, { useEffect, useMemo, useState } from 'react';
import { CheckCircle2, Search, Sparkles, UserCheck, XCircle } from 'lucide-react';
import { api } from '../../api/client';
import { useI18n } from '../../i18n';
import type { OfficerExplanationResponse, RosterOfficerSummaryItem } from '../../types/api';
import { Badge, Card } from '../../components/ui';
import { PersonnelLink } from '../../components/EntityPreview';

interface OfficerDecisionsTabProps {
  rosterId: string;
}

export const OfficerDecisionsTab: React.FC<OfficerDecisionsTabProps> = ({ rosterId }) => {
  const { lang } = useI18n();
  const kn = lang === 'kn';
  const [officers, setOfficers] = useState<RosterOfficerSummaryItem[]>([]);
  const [preset, setPreset] = useState('BALANCED');
  const [selectedPid, setSelectedPid] = useState<string | null>(null);
  const [detail, setDetail] = useState<OfficerExplanationResponse | null>(null);
  const [loadingList, setLoadingList] = useState(true);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [query, setQuery] = useState('');

  useEffect(() => {
    let alive = true;
    setLoadingList(true);
    setSelectedPid(null);
    setDetail(null);
    api
      .getRosterOfficerSummaries(rosterId)
      .then((res) => {
        if (!alive) return;
        setOfficers(res.officers);
        setPreset(res.fairness_preset);
        if (res.officers.length > 0) {
          setSelectedPid(res.officers[0].personnel_id);
        }
      })
      .catch(() => {
        if (alive) setOfficers([]);
      })
      .finally(() => {
        if (alive) setLoadingList(false);
      });
    return () => {
      alive = false;
    };
  }, [rosterId]);

  useEffect(() => {
    if (!selectedPid) {
      setDetail(null);
      return;
    }
    let alive = true;
    setLoadingDetail(true);
    api
      .getOfficerExplanations(rosterId, selectedPid)
      .then((res) => {
        if (alive) setDetail(res);
      })
      .catch(() => {
        if (alive) setDetail(null);
      })
      .finally(() => {
        if (alive) setLoadingDetail(false);
      });
    return () => {
      alive = false;
    };
  }, [rosterId, selectedPid]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return officers;
    return officers.filter(
      (o) =>
        o.officer_label.toLowerCase().includes(q) ||
        o.officer_name_en.toLowerCase().includes(q) ||
        o.rank.toLowerCase().includes(q) ||
        o.availability_status.toLowerCase().includes(q),
    );
  }, [officers, query]);

  if (loadingList) {
    return <div className="py-8 text-center text-xs text-slate-500">Loading officer decisions…</div>;
  }

  if (officers.length === 0) {
    return (
      <Card title="Officer-by-Officer Decisions">
        <div className="py-6 text-center text-xs text-slate-500">
          Generate a new roster via the <strong>Roster Generation Studio</strong> to populate per-officer recommendation &amp; exclusion reports.
        </div>
      </Card>
    );
  }

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 text-xs">
      {/* Left: Officer Directory */}
      <div className="lg:col-span-5">
        <Card
          title={
            <span className="inline-flex items-center gap-1.5">
              <UserCheck className="w-4 h-4 text-navy-800" />
              All Station Officers ({officers.length})
            </span>
          }
          subtitle={`Allocation Preset: ${preset.replace(/_/g, ' ')} · Click any officer for their exact reasons.`}
          bodyClassName="p-3 space-y-2.5"
        >
          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search officer name, rank, or status…"
              className="w-full rounded-md border border-slate-300 bg-white pl-8 pr-3 py-1.5 text-xs"
            />
          </div>

          <div className="max-h-[62vh] overflow-y-auto divide-y divide-slate-100 rounded-lg border border-slate-200">
            {filtered.map((o) => {
              const active = o.personnel_id === selectedPid;
              const tone =
                o.availability_status === 'ASSIGNED'
                  ? 'success'
                  : o.availability_status === 'UNAVAILABLE'
                    ? 'danger'
                    : o.availability_status === 'PARTIAL_AVAILABILITY'
                      ? 'warning'
                      : 'neutral';
              return (
                <button
                  key={o.personnel_id}
                  type="button"
                  onClick={() => setSelectedPid(o.personnel_id)}
                  className={`w-full text-left px-3 py-2.5 transition-colors ${
                    active ? 'bg-navy-50 border-l-4 border-l-navy-900' : 'hover:bg-slate-50'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-bold text-navy-900 truncate">
                      {o.officer_label} — {kn && o.officer_name_kn ? o.officer_name_kn : o.officer_name_en}
                    </span>
                    <Badge tone={tone}>{o.assigned_count} shift{o.assigned_count === 1 ? '' : 's'}</Badge>
                  </div>
                  <div className="text-[11px] text-slate-600 mt-0.5 line-clamp-1">
                    {kn ? o.summary_kn : o.summary_en}
                  </div>
                </button>
              );
            })}
          </div>
        </Card>
      </div>

      {/* Right: Selected Officer Personalized Explanation Report */}
      <div className="lg:col-span-7">
        <Card
          title={
            detail ? (
              <PersonnelLink
                personnelId={detail.personnel_id}
                label={`${detail.officer_label} — ${kn && detail.officer_name_kn ? detail.officer_name_kn : detail.officer_name_en}`}
                className="font-bold text-navy-900"
              />
            ) : (
              'Officer Decision Report'
            )
          }
          subtitle={detail ? (kn ? detail.summary.summary_kn : detail.summary.summary_en) : 'Select an officer to inspect.'}
        >
          {loadingDetail || !detail ? (
            <div className="py-10 text-center text-slate-500">Loading officer breakdown…</div>
          ) : (
            <div className="space-y-4">
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 tabular-nums">
                <div className="rounded-lg border border-emerald-200 bg-emerald-50/40 p-2.5">
                  <div className="text-[10px] uppercase text-slate-500">Assigned</div>
                  <div className="text-lg font-bold text-emerald-700">{detail.summary.assigned_count}</div>
                </div>
                <div className="rounded-lg border border-sky-200 bg-sky-50/40 p-2.5">
                  <div className="text-[10px] uppercase text-slate-500">Backup Recs</div>
                  <div className="text-lg font-bold text-sky-800">{detail.summary.recommended_count}</div>
                </div>
                <div className="rounded-lg border border-slate-200 bg-white p-2.5">
                  <div className="text-[10px] uppercase text-slate-500">Workload</div>
                  <div className="text-lg font-bold text-navy-900">{detail.summary.scheduled_su.toFixed(1)}</div>
                </div>
                <div className="rounded-lg border border-slate-200 bg-white p-2.5">
                  <div className="text-[10px] uppercase text-slate-500">Excluded</div>
                  <div className="text-lg font-bold text-rose-700">{detail.summary.excluded_count}</div>
                </div>
              </div>

              {/* Assigned Duties */}
              <div>
                <h4 className="font-bold text-emerald-900 uppercase mb-1.5 flex items-center gap-1.5">
                  <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                  Why Assigned ({detail.assigned.length})
                </h4>
                {detail.assigned.length === 0 ? (
                  <p className="text-slate-500">No shifts assigned to this officer in this roster.</p>
                ) : (
                  <div className="space-y-1.5">
                    {detail.assigned.map((a) => (
                      <div key={a.id} className="rounded-lg border border-emerald-200 bg-emerald-50/40 p-2.5">
                        <div className="flex items-center justify-between font-semibold text-navy-900">
                          <span>
                            {kn ? a.tpl_name_kn : a.tpl_name_en} ({a.date})
                          </span>
                          <Badge tone="success">Selected</Badge>
                        </div>
                        <p className="text-[11px] text-slate-700 mt-1">
                          {kn ? a.primary_reason_kn : a.primary_reason_en}
                        </p>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Recommended Backup Duties */}
              {detail.recommended.length > 0 && (
                <div>
                  <h4 className="font-bold text-sky-900 uppercase mb-1.5 flex items-center gap-1.5">
                    <Sparkles className="w-3.5 h-3.5 text-sky-600" />
                    Recommended as Backup ({detail.recommended.length})
                  </h4>
                  <div className="space-y-1.5 max-h-44 overflow-y-auto pr-1">
                    {detail.recommended.slice(0, 12).map((r) => (
                      <div key={r.id} className="rounded-lg border border-sky-200 bg-sky-50/30 p-2">
                        <div className="flex items-center justify-between font-semibold text-navy-900">
                          <span>
                            {kn ? r.tpl_name_kn : r.tpl_name_en} ({r.date})
                          </span>
                          <Badge tone="info">Rank #{r.rank_position}</Badge>
                        </div>
                        <p className="text-[11px] text-slate-700 mt-0.5">
                          {kn ? r.primary_reason_kn : r.primary_reason_en}
                        </p>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Excluded / Not Recommended Duties */}
              <div>
                <h4 className="font-bold text-rose-900 uppercase mb-1.5 flex items-center gap-1.5">
                  <XCircle className="w-3.5 h-3.5 text-rose-600" />
                  Why Not Assigned / Excluded ({detail.excluded.length + detail.not_recommended.length})
                </h4>
                <div className="space-y-1.5 max-h-56 overflow-y-auto pr-1">
                  {[...detail.excluded, ...detail.not_recommended].slice(0, 20).map((ex) => (
                    <div key={ex.id} className="rounded-lg border border-slate-200 bg-slate-50 p-2">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-slate-800">
                          {kn ? ex.tpl_name_kn : ex.tpl_name_en} ({ex.date})
                        </span>
                        <Badge tone={ex.verdict === 'EXCLUDED' ? 'danger' : 'warning'}>
                          {ex.verdict === 'EXCLUDED'
                            ? ex.failed_hard_gates[0]?.label || 'Excluded'
                            : `Lower Priority (#${ex.rank_position})`}
                        </Badge>
                      </div>
                      <p className="text-[11px] text-slate-600 mt-0.5">
                        {kn ? ex.primary_reason_kn : ex.primary_reason_en}
                      </p>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}
        </Card>
      </div>
    </div>
  );
};
