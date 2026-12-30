import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  Calendar,
  CheckCircle2,
  Eye,
  Play,
  Sliders,
  Sparkles,
  Users,
} from 'lucide-react';
import { api } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import { useI18n } from '../../i18n';
import type {
  FairnessPresetCode,
  GenerationOptionsPayload,
  GenerationOptionsResponse,
  Roster,
  RosterPreviewResult,
} from '../../types/api';
import { Badge, Button, Modal } from '../../components/ui';
import { PersonnelLink } from '../../components/EntityPreview';
import { computePeriodEndIso } from '../../utils/date';

interface RosterGeneratorModalProps {
  open: boolean;
  onClose: () => void;
  stationId: number;
  initialStartDate: string;
  initialPeriod: Roster['period'];
  onGenerated: (roster: Roster, meta?: { published?: boolean; publishError?: string }) => void;
}

export const RosterGeneratorModal: React.FC<RosterGeneratorModalProps> = ({
  open,
  onClose,
  stationId,
  initialStartDate,
  initialPeriod,
  onGenerated,
}) => {
  const { user } = useAuth();
  const { lang } = useI18n();
  const kn = lang === 'kn';
  const canPublish = ['SHO', 'ACTING_PSI', 'SP', 'SYSADMIN'].includes(user?.role ?? '');

  const [period, setPeriod] = useState<Roster['period']>(initialPeriod);
  const [startDate, setStartDate] = useState(initialStartDate);
  const [endDate, setEndDate] = useState(() => computePeriodEndIso(initialStartDate, initialPeriod));
  const [holidays, setHolidays] = useState<string[]>([]);
  const [holidayInput, setHolidayInput] = useState('');

  const [loadingOpts, setLoadingOpts] = useState(false);
  const [optsData, setOptsData] = useState<GenerationOptionsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Editable studio state
  const [enabledTemplates, setEnabledTemplates] = useState<Record<string, boolean>>({});
  const [headcountOverrides, setHeadcountOverrides] = useState<Record<string, number>>({});
  const [excludedOfficers, setExcludedOfficers] = useState<Set<string>>(new Set());
  const [preset, setPreset] = useState<FairnessPresetCode>('BALANCED');
  const [minRestHours, setMinRestHours] = useState(12);
  const [postNightRestHours, setPostNightRestHours] = useState(24);
  const [maxConsecNights, setMaxConsecNights] = useState(2);
  const [maxNightsWeek, setMaxNightsWeek] = useState(3);
  const [protectFixedPosts, setProtectFixedPosts] = useState(true);
  const [saveAsDefault, setSaveAsDefault] = useState(false);

  const [section, setSection] = useState<'duties' | 'staff' | 'rules'>('duties');
  const [preview, setPreview] = useState<RosterPreviewResult | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [generating, setGenerating] = useState(false);

  useEffect(() => {
    if (!open) return;
    setPeriod(initialPeriod);
    setStartDate(initialStartDate);
    setEndDate(computePeriodEndIso(initialStartDate, initialPeriod));
    setPreview(null);
    setError(null);
  }, [open, initialPeriod, initialStartDate]);

  useEffect(() => {
    setEndDate(computePeriodEndIso(startDate, period));
  }, [startDate, period]);

  const loadOptions = useCallback(async () => {
    if (!open) return;
    setLoadingOpts(true);
    setError(null);
    try {
      const data = await api.getGenerationOptions(stationId, startDate, period);
      setOptsData(data);
      const enMap: Record<string, boolean> = {};
      const hcMap: Record<string, number> = {};
      for (const d of data.duties) {
        enMap[d.code] = true;
        hcMap[d.code] = d.headcount;
      }
      setEnabledTemplates(enMap);
      setHeadcountOverrides(hcMap);
      setMinRestHours(data.current_rules.min_rest_hours);
      setPostNightRestHours(data.current_rules.post_night_rest_hours);
      setMaxConsecNights(data.current_rules.max_consecutive_nights);
      setMaxNightsWeek(data.current_rules.max_nights_per_week);
      setProtectFixedPosts(!data.current_rules.anchor_release);
      setPreview(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load roster generation options.');
    } finally {
      setLoadingOpts(false);
    }
  }, [open, stationId, startDate, period]);

  useEffect(() => {
    void loadOptions();
  }, [loadOptions]);

  const buildPayload = (): GenerationOptionsPayload => {
    const included = Object.entries(enabledTemplates)
      .filter(([, on]) => on)
      .map(([code]) => code);
    return {
      fairness_preset: preset,
      include_templates: included.length > 0 ? included : undefined,
      template_headcount_overrides: headcountOverrides,
      rule_overrides: {
        min_rest_hours: minRestHours,
        post_night_rest_hours: postNightRestHours,
        max_consecutive_nights: maxConsecNights,
        max_nights_per_week: maxNightsWeek,
        anchor_release: !protectFixedPosts,
      },
      excluded_officer_ids: Array.from(excludedOfficers),
      save_rules_as_default: saveAsDefault,
    };
  };

  const handlePreview = async () => {
    setPreviewing(true);
    setError(null);
    try {
      const res = await api.previewRoster({
        station_id: stationId,
        start_date: startDate,
        end_date: endDate,
        period,
        holidays,
        options: buildPayload(),
      });
      setPreview(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to preview roster.');
    } finally {
      setPreviewing(false);
    }
  };

  const handleGenerate = async (publishNow: boolean) => {
    setGenerating(true);
    setError(null);
    try {
      const created = await api.generateRoster(stationId, startDate, period, {
        end_date: endDate,
        holidays,
        options: buildPayload(),
      });
      if (publishNow && canPublish) {
        try {
          let current = created;
          if (current.state === 'DRAFT') {
            current = await api.transitionRoster(current.id, 'submit');
          }
          if (current.state === 'PROPOSED') {
            current = await api.transitionRoster(current.id, 'approve');
          }
          const published =
            current.state === 'APPROVED'
              ? await api.transitionRoster(current.id, 'publish')
              : current;
          onGenerated(published, { published: true });
          onClose();
          return;
        } catch (pubErr) {
          const msg = pubErr instanceof Error ? pubErr.message : 'Unable to auto-publish roster.';
          onGenerated(created, { published: false, publishError: msg });
          onClose();
          return;
        }
      }
      onGenerated(created, { published: false });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to generate roster.');
    } finally {
      setGenerating(false);
    }
  };

  const toggleExclude = (pid: string) => {
    setExcludedOfficers((prev) => {
      const next = new Set(prev);
      if (next.has(pid)) next.delete(pid);
      else next.add(pid);
      return next;
    });
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      widthClass="max-w-4xl"
      title={
        <span className="inline-flex items-center gap-2">
          <Sparkles className="w-4 h-4 text-brass-600" />
          {kn ? 'ಕರ್ತವ್ಯ ಪಟ್ಟಿ ರಚನೆ ಸ್ಟುಡಿಯೋ' : 'Roster Generation Studio'}
        </span>
      }
      subtitle={
        optsData
          ? `${kn ? optsData.station_name_kn : optsData.station_name_en} · Review duties, staff readiness, and fairness options before generating.`
          : 'Configure schedule window, duty requirements, staff availability, and fairness options.'
      }
      footer={
        <div className="w-full flex flex-wrap items-center justify-between gap-2">
          <label className="inline-flex items-center gap-1.5 text-xs text-slate-600">
            <input
              type="checkbox"
              checked={saveAsDefault}
              onChange={(e) => setSaveAsDefault(e.target.checked)}
            />
            Save rule adjustments as station default
          </label>
          <div className="flex items-center gap-2">
            <Button type="button" variant="secondary" onClick={onClose} disabled={generating}>
              Cancel
            </Button>
            <Button
              type="button"
              variant="secondary"
              onClick={() => void handlePreview()}
              disabled={previewing || generating || loadingOpts}
            >
              <Eye className="w-3.5 h-3.5" />
              {previewing ? 'Previewing…' : 'Preview Impact'}
            </Button>
            <Button
              type="button"
              variant={canPublish ? 'secondary' : 'primary'}
              onClick={() => void handleGenerate(false)}
              disabled={generating || loadingOpts}
            >
              <Play className="w-3.5 h-3.5" />
              {generating ? 'Working…' : 'Save Draft'}
            </Button>
            {canPublish && (
              <Button
                type="button"
                variant="primary"
                onClick={() => void handleGenerate(true)}
                disabled={generating || loadingOpts}
              >
                <CheckCircle2 className="w-3.5 h-3.5" />
                {generating
                  ? 'Updating Duties…'
                  : period === 'WEEKLY'
                    ? 'Generate & Update Next 7 Days'
                    : 'Generate & Publish'}
              </Button>
            )}
          </div>
        </div>
      }
    >
      <div className="space-y-4 text-xs">
        {error && (
          <div role="alert" className="rounded-lg border border-rose-300 bg-rose-50 px-3 py-2 text-rose-800 flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {/* Top Schedule Window Bar */}
        <div className="grid grid-cols-1 sm:grid-cols-4 gap-2.5 rounded-lg border border-slate-200 bg-slate-50 p-3">
          <div>
            <label className="font-semibold text-slate-700 block mb-1">Period</label>
            <select
              value={period}
              onChange={(e) => setPeriod(e.target.value as Roster['period'])}
              className="w-full rounded border border-slate-300 bg-white px-2.5 py-1.5"
            >
              <option value="DAILY">Daily (1 day)</option>
              <option value="WEEKLY">Weekly (7 days)</option>
              <option value="MONTHLY">Monthly (Calendar Month)</option>
            </select>
          </div>
          <div>
            <label className="font-semibold text-slate-700 block mb-1">Start Date</label>
            <input
              type="date"
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
              className="w-full rounded border border-slate-300 bg-white px-2.5 py-1.5 tabular-nums"
            />
          </div>
          <div>
            <label className="font-semibold text-slate-700 block mb-1">End Date</label>
            <input
              type="date"
              value={endDate}
              onChange={(e) => setEndDate(e.target.value)}
              className="w-full rounded border border-slate-300 bg-white px-2.5 py-1.5 tabular-nums"
            />
          </div>
          <div>
            <label className="font-semibold text-slate-700 block mb-1">Add Holiday</label>
            <div className="flex gap-1">
              <input
                type="date"
                value={holidayInput}
                onChange={(e) => setHolidayInput(e.target.value)}
                className="flex-1 min-w-0 rounded border border-slate-300 bg-white px-2 py-1.5 tabular-nums"
              />
              <Button
                type="button"
                size="sm"
                variant="secondary"
                onClick={() => {
                  if (holidayInput && !holidays.includes(holidayInput)) {
                    setHolidays([...holidays, holidayInput]);
                    setHolidayInput('');
                  }
                }}
              >
                Add
              </Button>
            </div>
          </div>
          {holidays.length > 0 && (
            <div className="sm:col-span-4 flex flex-wrap gap-1.5 pt-1">
              {holidays.map((h) => (
                <Badge key={h} tone="info">
                  Holiday: {h}
                  <button
                    type="button"
                    className="ml-1 font-bold"
                    onClick={() => setHolidays(holidays.filter((x) => x !== h))}
                  >
                    ×
                  </button>
                </Badge>
              ))}
            </div>
          )}
        </div>

        {/* Live Dry-Run Preview Banner */}
        {preview && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50/70 p-3 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-bold text-emerald-900 inline-flex items-center gap-1.5">
                <CheckCircle2 className="w-4 h-4 text-emerald-700" />
                Live Dry-Run Preview ({preview.elapsed_ms} ms — not saved yet)
              </span>
              <div className="flex flex-wrap gap-2 tabular-nums">
                <Badge tone="success">
                  Filled: {preview.filled_slots}/{preview.total_slots}
                </Badge>
                <Badge tone={preview.unfilled_slots > 0 ? 'warning' : 'neutral'}>
                  Unfilled: {preview.unfilled_slots}
                </Badge>
                <Badge tone="navy">Fairness: {preview.gini.toFixed(2)}</Badge>
                <Badge tone="neutral">Max Nights in a Row: {preview.max_consec_nights}</Badge>
              </div>
            </div>
            {preview.unfilled_warnings.length > 0 && (
              <div className="text-[11px] text-amber-900 bg-amber-50 border border-amber-200 rounded p-2">
                <strong>Shortage Warnings:</strong>{' '}
                {preview.unfilled_warnings
                  .slice(0, 4)
                  .map((w) => `${w.tpl_code} (${w.dominant_gate})`)
                  .join(' · ')}
              </div>
            )}
          </div>
        )}

        {/* Studio Section Tabs */}
        <div className="flex flex-wrap gap-1.5 border-b border-slate-200 pb-2">
          <button
            type="button"
            onClick={() => setSection('duties')}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md font-semibold ${
              section === 'duties' ? 'bg-navy-900 text-white' : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
            }`}
          >
            <Calendar className="w-3.5 h-3.5" />
            1. Duty Posts ({optsData?.duties.length ?? 0})
          </button>
          <button
            type="button"
            onClick={() => setSection('staff')}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md font-semibold ${
              section === 'staff' ? 'bg-navy-900 text-white' : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
            }`}
          >
            <Users className="w-3.5 h-3.5" />
            2. Staff Readiness ({optsData?.readiness_counts.ready ?? 0} Ready)
          </button>
          <button
            type="button"
            onClick={() => setSection('rules')}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md font-semibold ${
              section === 'rules' ? 'bg-navy-900 text-white' : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
            }`}
          >
            <Sliders className="w-3.5 h-3.5" />
            3. Fairness & Rest Rules
          </button>
        </div>

        {loadingOpts ? (
          <div className="py-8 text-center text-slate-500">Loading station duties & staff readiness…</div>
        ) : (
          <>
            {/* Section 1: Duty Posts */}
            {section === 'duties' && (
              <div className="space-y-2 max-h-72 overflow-y-auto pr-1">
                {!optsData || optsData.duties.length === 0 ? (
                  <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-amber-900">
                    No active duty requirements found for {startDate} → {endDate}. Add requirements in the Requirements tab first.
                  </div>
                ) : (
                  optsData.duties.map((d) => {
                    const checked = enabledTemplates[d.code] ?? true;
                    return (
                      <div
                        key={d.code}
                        className={`rounded-lg border px-3 py-2 flex flex-wrap items-center justify-between gap-2 ${
                          checked ? 'border-slate-200 bg-white' : 'border-slate-100 bg-slate-50 opacity-60'
                        }`}
                      >
                        <label className="flex items-center gap-2.5 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={(e) =>
                              setEnabledTemplates((prev) => ({ ...prev, [d.code]: e.target.checked }))
                            }
                          />
                          <div>
                            <div className="font-semibold text-navy-900">
                              {kn ? d.name_kn : d.name_en}{' '}
                              <span className="font-mono text-[11px] text-slate-500">({d.code})</span>
                            </div>
                            <div className="text-[11px] text-slate-500 tabular-nums">
                              {d.start_t}–{d.end_t} · {d.is_night ? 'Night' : 'Day'} · Ranks:{' '}
                              {d.allowed_ranks.join(', ')}
                            </div>
                          </div>
                        </label>
                        <div className="flex items-center gap-2">
                          <span className="text-slate-500">Staff/Day:</span>
                          <input
                            type="number"
                            min={0}
                            max={20}
                            disabled={!checked}
                            value={headcountOverrides[d.code] ?? d.headcount}
                            onChange={(e) =>
                              setHeadcountOverrides((prev) => ({
                                ...prev,
                                [d.code]: Math.max(0, Number(e.target.value)),
                              }))
                            }
                            className="w-16 rounded border border-slate-300 px-2 py-1 text-center tabular-nums"
                          />
                        </div>
                      </div>
                    );
                  })
                )}
              </div>
            )}

            {/* Section 2: Staff Readiness */}
            {section === 'staff' && optsData && (
              <div className="space-y-2.5">
                <div className="flex flex-wrap gap-2">
                  <Badge tone="success">Ready: {optsData.readiness_counts.ready}</Badge>
                  <Badge tone="warning">On Leave/Off: {optsData.readiness_counts.on_leave}</Badge>
                  <Badge tone="info">Training/Away: {optsData.readiness_counts.training_away}</Badge>
                  <Badge tone="danger">Absent: {optsData.readiness_counts.absent}</Badge>
                  <Badge tone="neutral">Home Guards: {optsData.readiness_counts.home_guard}</Badge>
                </div>
                <div className="max-h-64 overflow-y-auto rounded-lg border border-slate-200 divide-y divide-slate-100">
                  {optsData.officers.map((o) => {
                    const excludedManual = excludedOfficers.has(o.personnel_id);
                    const tone =
                      o.readiness === 'READY'
                        ? 'success'
                        : o.readiness === 'ON_LEAVE'
                          ? 'warning'
                          : o.readiness === 'ABSENT'
                            ? 'danger'
                            : o.readiness === 'TRAINING_AWAY'
                              ? 'info'
                              : 'neutral';
                    return (
                      <div key={o.personnel_id} className="px-3 py-2 flex items-center justify-between gap-2">
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <PersonnelLink
                              personnelId={o.personnel_id}
                              label={`${o.label} — ${kn && o.name_kn ? o.name_kn : o.name_en}`}
                              className="font-semibold text-navy-900"
                            />
                            <Badge tone={tone}>{o.readiness.replace('_', ' ')}</Badge>
                          </div>
                          <div className="text-[11px] text-slate-500">{o.note}</div>
                        </div>
                        {o.readiness === 'READY' && (
                          <label className="inline-flex items-center gap-1.5 text-[11px] text-slate-600 shrink-0 cursor-pointer">
                            <input
                              type="checkbox"
                              checked={excludedManual}
                              onChange={() => toggleExclude(o.personnel_id)}
                            />
                            Skip this run
                          </label>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {/* Section 3: Fairness Presets & Rest Rules */}
            {section === 'rules' && optsData && (
              <div className="space-y-3">
                <div>
                  <div className="font-semibold text-navy-900 mb-1.5">Allocation Priority Preset</div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    {optsData.presets.map((pr) => (
                      <button
                        key={pr.code}
                        type="button"
                        onClick={() => setPreset(pr.code)}
                        className={`text-left rounded-lg border p-2.5 transition-colors ${
                          preset === pr.code
                            ? 'border-navy-800 bg-navy-50 ring-1 ring-navy-700'
                            : 'border-slate-200 bg-white hover:bg-slate-50'
                        }`}
                      >
                        <div className="font-bold text-navy-900">{kn ? pr.label_kn : pr.label_en}</div>
                        <div className="text-[11px] text-slate-600 mt-0.5">{pr.description_en}</div>
                      </button>
                    ))}
                  </div>
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 pt-2 border-t border-slate-100">
                  <div>
                    <label className="font-semibold text-slate-700 block mb-1">Min Rest (hrs)</label>
                    <input
                      type="number"
                      min={6}
                      max={24}
                      value={minRestHours}
                      onChange={(e) => setMinRestHours(Number(e.target.value))}
                      className="w-full rounded border border-slate-300 px-2 py-1.5 tabular-nums"
                    />
                  </div>
                  <div>
                    <label className="font-semibold text-slate-700 block mb-1">Post-Night Rest (hrs)</label>
                    <input
                      type="number"
                      min={12}
                      max={48}
                      value={postNightRestHours}
                      onChange={(e) => setPostNightRestHours(Number(e.target.value))}
                      className="w-full rounded border border-slate-300 px-2 py-1.5 tabular-nums"
                    />
                  </div>
                  <div>
                    <label className="font-semibold text-slate-700 block mb-1">Max Nights in a Row</label>
                    <input
                      type="number"
                      min={1}
                      max={5}
                      value={maxConsecNights}
                      onChange={(e) => setMaxConsecNights(Number(e.target.value))}
                      className="w-full rounded border border-slate-300 px-2 py-1.5 tabular-nums"
                    />
                  </div>
                  <div>
                    <label className="font-semibold text-slate-700 block mb-1">Max Nights / Week</label>
                    <input
                      type="number"
                      min={1}
                      max={7}
                      value={maxNightsWeek}
                      onChange={(e) => setMaxNightsWeek(Number(e.target.value))}
                      className="w-full rounded border border-slate-300 px-2 py-1.5 tabular-nums"
                    />
                  </div>
                </div>

                <label className="inline-flex items-center gap-2 text-slate-700 cursor-pointer pt-1">
                  <input
                    type="checkbox"
                    checked={protectFixedPosts}
                    onChange={(e) => setProtectFixedPosts(e.target.checked)}
                  />
                  <span>Keep Fixed Station Posts (SW, SB, Computer, LO Asst) locked to designated officers</span>
                </label>
              </div>
            )}
          </>
        )}
      </div>
    </Modal>
  );
};
