import React from 'react';
import { CheckCircle2 } from 'lucide-react';
import type { RosterAssignment } from '../../types/api';
import { useI18n } from '../../i18n';
import { Drawer } from '../../components/ui';
import { PersonnelLink } from '../../components/EntityPreview';

interface WhyExplainDrawerProps {
  assignment: RosterAssignment | null;
  onClose: () => void;
}

export const WhyExplainDrawer: React.FC<WhyExplainDrawerProps> = ({ assignment, onClose }) => {
  const { t } = useI18n();

  return (
    <Drawer
      open={Boolean(assignment)}
      onClose={onClose}
      title={t('command.whyTitle')}
      subtitle={
        assignment
          ? `${assignment.tpl_name} • ${assignment.date} • ${assignment.officer_label}`
          : ''
      }
    >
      {assignment && (
        <>
          <div className="bg-slate-50 border border-slate-200 rounded-lg p-3 flex items-center justify-between">
            <div>
              <div className="text-xs text-slate-600">Assigned Officer (Pass {assignment.explain.pass})</div>
              <div className="text-base font-bold text-navy-900">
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
                  Paired Partner: {assignment.partner_label} (G12 Valid)
                </div>
              )}
            </div>
            <div className="text-right">
              <div className="text-xs uppercase text-slate-600">Score</div>
              <div className="text-2xl font-bold text-emerald-700 tabular-nums">
                {assignment.explain.score.toFixed(3)}
              </div>
            </div>
          </div>

          <div>
            <h4 className="text-xs font-bold uppercase text-navy-900 mb-2">
              {t('command.passedGates')}
            </h4>
            <div className="space-y-1.5">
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
              {t('command.scoreBreakdown')}
            </h4>
            <div className="space-y-1.5 text-xs">
              {Object.entries(assignment.explain.terms).map(([term, val]) => (
                <div key={term} className="flex items-center gap-2">
                  <span className="w-6 font-mono font-bold text-navy-900">{term}</span>
                  <div className="flex-1 h-2 bg-slate-100 rounded overflow-hidden">
                    <div
                      className="h-full bg-navy-800 rounded"
                      style={{ width: `${Math.min(100, val * 300)}%` }}
                    />
                  </div>
                  <span className="w-12 text-right font-mono tabular-nums">{val.toFixed(3)}</span>
                </div>
              ))}
            </div>
          </div>

          <div>
            <h4 className="text-xs font-bold uppercase text-navy-900 mb-2">
              {t('command.runnerUps')}
            </h4>
            <div className="space-y-2.5">
              {assignment.explain.runner_ups.map((ru) => (
                <div key={ru.id} className="border border-slate-200 rounded-lg p-3 text-xs">
                  <div className="flex items-center justify-between">
                    <PersonnelLink
                      personnelId={ru.id}
                      label={ru.label ?? ru.id}
                      className="font-bold text-navy-900"
                    />
                    <span className="font-mono font-bold text-slate-700 tabular-nums">
                      {ru.score.toFixed(3)}{' '}
                      <span className="text-rose-700">
                        ({(ru.score - assignment.explain.score).toFixed(3)})
                      </span>
                    </span>
                  </div>
                  <div className="text-xs text-slate-600 mt-1">{ru.why_lost}</div>
                  <div className="flex flex-wrap gap-1.5 mt-2">
                    {Object.entries(ru.delta).map(([k, d]) => (
                      <span
                        key={k}
                        className="px-1.5 py-0.5 rounded bg-rose-50 text-rose-800 border border-rose-200 font-mono text-xs font-semibold"
                      >
                        Δ{k}: {d > 0 ? `+${d.toFixed(2)}` : d.toFixed(2)}
                      </span>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="text-xs font-mono text-slate-600 border-t border-slate-200 pt-2">
            engine v{assignment.explain.engine_version} • rules v{assignment.explain.rule_config_version} • hash {assignment.explain.snapshot_hash.slice(0, 16)}…
          </div>
        </>
      )}
    </Drawer>
  );
};
