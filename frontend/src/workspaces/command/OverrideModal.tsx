import React from 'react';
import { AlertTriangle, ShieldX } from 'lucide-react';
import type { CandidateOption, RosterAssignment, RuleConfig } from '../../types/api';
import { useI18n } from '../../i18n';
import { Button, Modal } from '../../components/ui';

interface OverrideModalProps {
  target: RosterAssignment | null;
  candidates: CandidateOption[];
  chosenCandId: string;
  onSelectCandidate: (id: string) => void;
  reasonCode: string;
  onReasonCodeChange: (code: string) => void;
  reasonText: string;
  onReasonTextChange: (text: string) => void;
  forceSoft: boolean;
  onForceSoftChange: (val: boolean) => void;
  ruleDraft: RuleConfig | null;
  overrideError: { msg: string; hard: boolean } | null;
  onClose: () => void;
  onSubmit: () => void;
}

export const OverrideModal: React.FC<OverrideModalProps> = ({
  target,
  candidates,
  chosenCandId,
  onSelectCandidate,
  reasonCode,
  onReasonCodeChange,
  reasonText,
  onReasonTextChange,
  forceSoft,
  onForceSoftChange,
  ruleDraft,
  overrideError,
  onClose,
  onSubmit,
}) => {
  const { t } = useI18n();
  const chosenCand = candidates.find((c) => c.personnel_id === chosenCandId);

  return (
    <Modal
      open={Boolean(target)}
      onClose={onClose}
      title={t('command.overrideTitle')}
      subtitle={
        target
          ? `Replacing ${target.officer_label} on ${target.tpl_name} (${target.date}). Hard gates CANNOT be forced.`
          : ''
      }
      footer={
        <>
          <Button type="button" onClick={onClose}>
            {t('app.cancel')}
          </Button>
          <Button
            type="button"
            variant="primary"
            disabled={Boolean(chosenCand?.hard_gate_failed)}
            onClick={onSubmit}
          >
            {t('command.submitOverride')}
          </Button>
        </>
      }
    >
      <div className="space-y-3 text-xs">
        <fieldset>
          <legend className="font-semibold text-slate-700 block mb-1">Select Replacement Candidate</legend>
          <div className="space-y-1.5 max-h-48 overflow-y-auto">
            {candidates.map((c) => (
              <label
                key={c.personnel_id}
                className={`flex items-start gap-2.5 p-2.5 rounded-lg border cursor-pointer ${
                  chosenCandId === c.personnel_id
                    ? 'border-navy-700 bg-navy-50/50'
                    : 'border-slate-200 hover:bg-slate-50'
                }`}
              >
                <input
                  type="radio"
                  name="cand"
                  checked={chosenCandId === c.personnel_id}
                  onChange={() => onSelectCandidate(c.personnel_id)}
                  className="mt-0.5"
                />
                <div className="flex-1 min-w-0">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-bold text-navy-900">
                      {c.label} — {c.name} ({c.rank})
                    </span>
                    <span className="font-mono text-xs tabular-nums">
                      {c.eligible ? `Score ${c.score.toFixed(2)}` : 'BLOCKED'}
                    </span>
                  </div>
                  {c.hard_gate_failed && (
                    <div className="text-xs text-rose-700 font-semibold mt-0.5 flex items-center gap-1">
                      <ShieldX className="w-3.5 h-3.5 shrink-0" />
                      HARD GATE: {c.hard_gate_failed}
                    </div>
                  )}
                  {c.soft_rule_warning && (
                    <div className="text-xs text-amber-800 font-medium mt-0.5 flex items-center gap-1">
                      <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                      SOFT RULE: {c.soft_rule_warning}
                    </div>
                  )}
                </div>
              </label>
            ))}
          </div>
        </fieldset>

        {chosenCand?.soft_rule_warning && (
          <label className="flex items-center gap-2 p-2.5 bg-amber-50 border border-amber-300 rounded text-amber-950 font-medium">
            <input
              type="checkbox"
              checked={forceSoft}
              onChange={(e) => onForceSoftChange(e.target.checked)}
            />
            <span>{t('command.forceSoftRule')}</span>
          </label>
        )}

        <div>
          <label htmlFor="override-reason-code" className="font-semibold text-slate-700 block mb-1">
            {t('command.reasonCode')}
          </label>
          <select
            id="override-reason-code"
            value={reasonCode}
            onChange={(e) => onReasonCodeChange(e.target.value)}
            className="w-full rounded border border-slate-300 px-2.5 py-2 bg-white"
          >
            {(ruleDraft?.reason_codes ?? ['OPERATIONAL', 'MEDICAL', 'ADMIN_ORDER']).map((rc) => (
              <option key={rc} value={rc}>
                {rc}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="override-reason-text" className="font-semibold text-slate-700 block mb-1">
            {t('command.reasonText', { min: ruleDraft?.override_reason_min_chars ?? 10 })}
          </label>
          <textarea
            id="override-reason-text"
            rows={2}
            value={reasonText}
            onChange={(e) => onReasonTextChange(e.target.value)}
            className="w-full rounded border border-slate-300 px-2.5 py-2"
            placeholder="Provide operational reason for this reassignment..."
          />
        </div>

        {overrideError && (
          <div
            role="alert"
            className={`rounded-md p-2.5 border font-medium ${
              overrideError.hard
                ? 'bg-rose-50 border-rose-300 text-rose-800'
                : 'bg-amber-50 border-amber-300 text-amber-950'
            }`}
          >
            {overrideError.msg}
          </div>
        )}
      </div>
    </Modal>
  );
};
