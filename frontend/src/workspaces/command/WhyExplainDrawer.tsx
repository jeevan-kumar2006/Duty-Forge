import React, { useEffect, useMemo, useState } from 'react';
import { ArrowRightLeft, CheckCircle2, Search, ShieldAlert, Sparkles, XCircle } from 'lucide-react';
import type { RosterAssignment, SlotExplanationsResponse, SlotOfficerEvaluationItem } from '../../types/api';
import { api } from '../../api/client';
import { useI18n } from '../../i18n';
import { Badge, Button, Drawer } from '../../components/ui';
import { PersonnelLink } from '../../components/EntityPreview';

interface WhyExplainDrawerProps {
  rosterId?: string | null;
  assignment: RosterAssignment | null;
  onClose: () => void;
  onRequestSwap?: (assignment: RosterAssignment, preferredOfficerId: string) => void;
}

export const WhyExplainDrawer: React.FC<WhyExplainDrawerProps> = ({
  rosterId,
  assignment,
  onClose,
  onRequestSwap,
}) => {
  const { lang, t } = useI18n();
  const kn = lang === 'kn';
  const [slotEvals, setSlotEvals] = useState<SlotExplanationsResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [filter, setFilter] = useState('');
  const [showTech, setShowTech] = useState(false);

  useEffect(() => {
    if (!assignment || !rosterId) {
      setSlotEvals(null);
      return;
    }
    let alive = true;
    setLoading(true);
    setFilter('');
    api
      .getSlotExplanations(rosterId, assignment.slot_id)
      .then((res) => {
        if (alive) setSlotEvals(res);
      })
      .catch(() => {
        if (alive) setSlotEvals(null);
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [rosterId, assignment?.slot_id]);

  const filterList = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return (list: SlotOfficerEvaluationItem[]) => {
      if (!q) return list;
      return list.filter(
        (i) =>
          i.officer_label.toLowerCase().includes(q) ||
          i.officer_name_en.toLowerCase().includes(q) ||
          i.primary_reason_en.toLowerCase().includes(q),
      );
    };
  }, [filter]);

  const selectedList = slotEvals ? slotEvals.selected : [];
  const recommendedList = slotEvals ? filterList(slotEvals.recommended) : [];
  const notRecList = slotEvals ? filterList(slotEvals.not_recommended) : [];
  const excludedList = slotEvals ? filterList(slotEvals.excluded) : [];

  return (
    <Drawer
      open={Boolean(assignment)}
      onClose={onClose}
      title={t('command.whyTitle')}
      subtitle={
        assignment
          ? `${assignment.tpl_name} · ${assignment.date} · ${assignment.officer_label}`
          : ''
      }
    >
      {assignment && (
        <div className="space-y-4 text-xs">
          {/* Selected Officer Card */}
          <div className="bg-emerald-50/70 border border-emerald-200 rounded-xl p-3.5 space-y-2">
            <div className="flex items-start justify-between gap-2">
              <div>
                <div className="text-[11px] font-semibold text-emerald-800 inline-flex items-center gap-1">
                  <CheckCircle2 className="w-3.5 h-3.5" />
                  Selected Officer
                </div>
                <div className="text-base font-bold text-navy-900 mt-0.5">
                  <PersonnelLink
                    personnelId={assignment.personnel_id}
                    seed={{
                      id: assignment.personnel_id,
                      name_en: assignment.officer_name,
                      label: assignment.officer_label,
                      rank: assignment.rank,
                    }}
                    label={`${assignment.officer_label} — ${assignment.officer_name}`}
                    className="font-bold text-navy-900"
                  />
                </div>
                {assignment.partner_label && (
                  <div className="text-xs text-navy-700 font-semibold mt-0.5">
                    Paired Partner: {assignment.partner_label}
                  </div>
                )}
              </div>
              <Badge tone="success">
                {assignment.pinned
                  ? 'Fixed specialist post'
                  : assignment.source === 'OVERRIDE'
                    ? 'SHO authorized replacement'
                    : 'Regular rotation'}
              </Badge>
            </div>
            <div className="grid grid-cols-3 gap-2 rounded-lg bg-white/80 border border-emerald-200 px-2.5 py-2 text-[11px]">
              <div>
                <div className="text-slate-500">Where</div>
                <div className="font-semibold text-navy-900 truncate">{assignment.tpl_name}</div>
              </div>
              <div>
                <div className="text-slate-500">When</div>
                <div className="font-semibold text-navy-900 tabular-nums">{assignment.date} ({assignment.shift})</div>
              </div>
              <div>
                <div className="text-slate-500">Why</div>
                <div className="font-semibold text-emerald-800">
                  {assignment.pinned ? 'Continuity anchor' : assignment.source === 'OVERRIDE' ? 'Manual override' : 'Next in rotation'}
                </div>
              </div>
            </div>
            {selectedList[0] && (
              <p className="text-xs text-emerald-950 bg-white/80 rounded-md px-2.5 py-2 border border-emerald-200">
                {kn ? selectedList[0].primary_reason_kn : selectedList[0].primary_reason_en}
              </p>
            )}
            <div>
              <button
                type="button"
                onClick={() => setShowTech((v) => !v)}
                className="text-[11px] font-semibold text-navy-800 hover:underline"
              >
                {showTech ? 'Hide technical fairness details' : 'Show technical fairness details'}
              </button>
              {showTech && (
                <div className="mt-1.5 text-[11px] text-slate-600 tabular-nums">
                  Composite score: <strong>{assignment.explain.score.toFixed(2)}</strong> · Shift load: <strong>{assignment.strain_su.toFixed(1)} pts</strong>
                </div>
              )}
            </div>
          </div>

          {loading ? (
            <div className="py-6 text-center text-slate-500">Loading all officer evaluations…</div>
          ) : slotEvals && slotEvals.total_evaluated > 0 ? (
            <>
              {/* Search across all evaluated officers */}
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={filter}
                  onChange={(e) => setFilter(e.target.value)}
                  placeholder={`Search all ${slotEvals.total_evaluated} evaluated officers or reasons…`}
                  className="w-full rounded-md border border-slate-300 bg-white pl-8 pr-3 py-1.5 text-xs"
                />
              </div>

              {/* Recommended Alternatives */}
              <div>
                <h4 className="text-xs font-bold uppercase text-navy-900 mb-2 flex items-center gap-1.5">
                  <Sparkles className="w-3.5 h-3.5 text-brass-600" />
                  Recommended Alternatives ({recommendedList.length})
                </h4>
                {recommendedList.length === 0 ? (
                  <p className="text-slate-500">No backup alternatives matched.</p>
                ) : (
                  <div className="space-y-2">
                    {recommendedList.map((item) => (
                      <div key={item.id} className="rounded-lg border border-sky-200 bg-sky-50/40 p-2.5 space-y-1.5">
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex items-center gap-1.5 min-w-0">
                            <Badge tone="info">#{item.rank_position}</Badge>
                            <PersonnelLink
                              personnelId={item.personnel_id}
                              label={`${item.officer_label} — ${kn && item.officer_name_kn ? item.officer_name_kn : item.officer_name_en}`}
                              className="font-bold text-navy-900 truncate"
                            />
                          </div>
                          <div className="flex items-center gap-1.5 shrink-0">
                            {item.total_score != null && (
                              <span className="font-mono font-bold text-slate-700 tabular-nums">
                                {item.total_score.toFixed(2)}
                              </span>
                            )}
                            {onRequestSwap && (
                              <Button
                                size="sm"
                                variant="secondary"
                                onClick={() => onRequestSwap(assignment, item.personnel_id)}
                              >
                                <ArrowRightLeft className="w-3 h-3" />
                                Swap
                              </Button>
                            )}
                          </div>
                        </div>
                        <p className="text-[11px] text-slate-700">
                          {kn ? item.primary_reason_kn : item.primary_reason_en}
                        </p>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Not Recommended (Lower Priority / Soft Warnings) */}
              {notRecList.length > 0 && (
                <div>
                  <h4 className="text-xs font-bold uppercase text-amber-900 mb-2 flex items-center gap-1.5">
                    <ShieldAlert className="w-3.5 h-3.5 text-amber-600" />
                    Not Recommended ({notRecList.length})
                  </h4>
                  <div className="space-y-1.5 max-h-48 overflow-y-auto pr-1">
                    {notRecList.map((item) => (
                      <div key={item.id} className="rounded-lg border border-amber-200 bg-amber-50/30 p-2 space-y-1">
                        <div className="flex items-center justify-between">
                          <PersonnelLink
                            personnelId={item.personnel_id}
                            label={`${item.officer_label} — ${kn && item.officer_name_kn ? item.officer_name_kn : item.officer_name_en}`}
                            className="font-semibold text-navy-900"
                          />
                          <Badge tone="warning">#{item.rank_position}</Badge>
                        </div>
                        <p className="text-[11px] text-slate-700">
                          {kn ? item.primary_reason_kn : item.primary_reason_en}
                        </p>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Excluded Officers (Hard Rules / Unavailable) */}
              <div>
                <h4 className="text-xs font-bold uppercase text-rose-900 mb-2 flex items-center gap-1.5">
                  <XCircle className="w-3.5 h-3.5 text-rose-600" />
                  Excluded / Unavailable ({excludedList.length})
                </h4>
                <div className="space-y-1.5 max-h-60 overflow-y-auto pr-1">
                  {excludedList.map((item) => (
                    <div key={item.id} className="rounded-lg border border-slate-200 bg-slate-50 p-2 space-y-1">
                      <div className="flex items-center justify-between gap-2">
                        <PersonnelLink
                          personnelId={item.personnel_id}
                          label={`${item.officer_label} — ${kn && item.officer_name_kn ? item.officer_name_kn : item.officer_name_en}`}
                          className="font-semibold text-slate-800"
                        />
                        {item.failed_hard_gates[0] && (
                          <Badge tone="danger">
                            {kn
                              ? item.failed_hard_gates[0].label_kn || item.failed_hard_gates[0].label
                              : item.failed_hard_gates[0].label}
                          </Badge>
                        )}
                      </div>
                      <p className="text-[11px] text-slate-600">
                        {kn ? item.primary_reason_kn : item.primary_reason_en}
                      </p>
                    </div>
                  ))}
                </div>
              </div>
            </>
          ) : (
            /* Fallback for legacy rosters generated before Migration 007 */
            <div className="space-y-3">
              <div>
                <h4 className="text-xs font-bold uppercase text-navy-900 mb-2">
                  {t('command.passedGates')}
                </h4>
                <div className="space-y-1">
                  {Object.entries(assignment.explain.gates).map(([gate, desc]) => (
                    <div
                      key={gate}
                      className="flex items-center gap-2 text-xs bg-emerald-50/70 border border-emerald-200 rounded px-2.5 py-1.5"
                    >
                      <CheckCircle2 className="w-3.5 h-3.5 text-emerald-700 shrink-0" />
                      <span className="font-mono font-bold text-emerald-900">{gate}</span>
                      <span className="text-emerald-800">{desc}</span>
                    </div>
                  ))}
                </div>
              </div>
              <div>
                <h4 className="text-xs font-bold uppercase text-navy-900 mb-2">
                  {t('command.runnerUps')}
                </h4>
                <div className="space-y-2">
                  {assignment.explain.runner_ups.map((ru) => (
                    <div key={ru.id} className="border border-slate-200 rounded-lg p-2.5">
                      <div className="flex items-center justify-between">
                        <PersonnelLink personnelId={ru.id} label={ru.label ?? ru.id} className="font-bold text-navy-900" />
                        <span className="font-mono font-bold">{ru.score.toFixed(2)}</span>
                      </div>
                      <p className="text-slate-600 mt-1">{ru.why_lost}</p>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </Drawer>
  );
};
