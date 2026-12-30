import React, { useEffect, useState, useCallback, useMemo, useRef } from 'react';
import {
  Play,
  Pin,
  GitMerge,
  CheckCircle2,
  ShieldX,
  Lock,
  History,
  Settings,
  CalendarX,
  HelpCircle,
  Edit3,
  BarChart3,
  Layers,
  MapPin,
  Sparkles,
} from 'lucide-react';
import type {
  Roster,
  RosterAssignment,
  CandidateOption,
  LeaveRequest,
  DutyTemplate,
  DutyRequirement,
  ContinuityPin,
  RuleConfig,
  Station,
} from '../../types/api';
import { api, ApiError } from '../../api/client';
import { useI18n } from '../../i18n';
import { Badge, Button, Card, StatTile, Tabs } from '../../components/ui';
import { PersonnelLink } from '../../components/EntityPreview';
import { DeploymentDonut, GiniIndicator } from '../../components/Charts';
import { todayIst, addDaysIso, computePeriodEndIso } from '../../utils/date';
import { WhyExplainDrawer } from './WhyExplainDrawer';
import { OverrideModal } from './OverrideModal';
import { RosterGeneratorModal } from './RosterGeneratorModal';
import { LiveRotationSimulator } from './LiveRotationSimulator';
import { OutOfDistrictPanel } from './OutOfDistrictPanel';

type Tab = 'overview' | 'requirements' | 'roster' | 'simulator' | 'ood' | 'approvals' | 'leaves' | 'settings';

interface CommandWorkspaceProps {
  stationId: number;
  stations: Station[];
  onOpenBoard: () => void;
}

export const CommandWorkspace: React.FC<CommandWorkspaceProps> = ({
  stationId,
  stations,
  onOpenBoard,
}) => {
  const { t } = useI18n();
  const [tab, setTab] = useState<Tab>('roster');
  const [roster, setRoster] = useState<Roster | null>(null);
  const [leaves, setLeaves] = useState<LeaveRequest[]>([]);
  const [templates, setTemplates] = useState<DutyTemplate[]>([]);
  const [requirements, setRequirements] = useState<DutyRequirement[]>([]);
  const [pins, setPins] = useState<ContinuityPin[]>([]);
  const [period, setPeriod] = useState<Roster['period']>('WEEKLY');
  const [startDate, setStartDate] = useState<string>(() => todayIst());
  const [emptyReqError, setEmptyReqError] = useState<string | null>(null);
  const [reqForm, setReqForm] = useState({
    template_id: 0,
    start_date: todayIst(),
    end_date: addDaysIso(todayIst(), 6),
    headcount: 1,
    priority: 60,
    location: '',
  });
  const [generating, setGenerating] = useState(false);
  const [studioOpen, setStudioOpen] = useState(false);
  const [toast, setToast] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);

  // Why? drawer
  const [selectedAssign, setSelectedAssign] = useState<RosterAssignment | null>(null);

  // Override modal
  const [overrideTarget, setOverrideTarget] = useState<RosterAssignment | null>(null);
  const [candidates, setCandidates] = useState<CandidateOption[]>([]);
  const [chosenCandId, setChosenCandId] = useState('');
  const [reasonCode, setReasonCode] = useState('OPERATIONAL');
  const [reasonText, setReasonText] = useState('');
  const [forceSoft, setForceSoft] = useState(false);
  const [overrideError, setOverrideError] = useState<{ msg: string; hard: boolean } | null>(null);

  // Rules editor
  const currentStation = stations.find((s) => s.id === stationId);
  const [ruleDraft, setRuleDraft] = useState<RuleConfig | null>(
    currentStation?.rule_config_json ?? null,
  );

  const toastTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    };
  }, []);

  const flash = (kind: 'ok' | 'err', text: string) => {
    setToast({ kind, text });
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    toastTimerRef.current = window.setTimeout(() => setToast(null), 4000);
  };

  const loadAll = useCallback(async () => {
    try {
      const [r, lv, tpl, reqs, pn] = await Promise.all([
        api.getLatestRoster(stationId).catch(() => null),
        api.getLeaves().catch(() => []),
        api.getTemplates(stationId).catch(() => []),
        api.getRequirements(stationId).catch(() => []),
        api.getPins(stationId).catch(() => []),
      ]);
      setRoster(r);
      setLeaves(lv);
      setTemplates(tpl);
      setRequirements(reqs);
      setPins(pn);
      if (tpl.length > 0) {
        setReqForm((f) => (f.template_id ? f : { ...f, template_id: tpl[0].id }));
      }
    } catch (err) {
      flash('err', err instanceof Error ? err.message : 'Failed to load command data');
    }
  }, [stationId]);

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

  useEffect(() => {
    if (currentStation) setRuleDraft(structuredClone(currentStation.rule_config_json));
  }, [currentStation]);

  const handleGenerate = async () => {
    setGenerating(true);
    setEmptyReqError(null);
    try {
      const r = await api.generateRoster(stationId, startDate, period);
      setRoster(r);
      flash('ok', `${period} roster v${r.version} generated (${r.start_date} → ${r.end_date}).`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 422) {
        const d = err.detail && typeof err.detail === 'object' ? (err.detail as Record<string, unknown>).detail : null;
        if (d && typeof d === 'object' && (d as Record<string, unknown>).action === 'ADD_REQUIREMENTS') {
          setEmptyReqError(err.message);
          return;
        }
      }
      flash('err', err instanceof Error ? err.message : 'Unable to generate roster. Check backend connection and retry.');
    } finally {
      setGenerating(false);
    }
  };

  const handleCreateRequirement = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!reqForm.template_id) return;
    try {
      await api.createRequirement({
        station_id: stationId,
        template_id: reqForm.template_id,
        start_date: reqForm.start_date,
        end_date: reqForm.end_date,
        headcount: reqForm.headcount,
        priority: reqForm.priority,
        location: reqForm.location.trim() || undefined,
      });
      setEmptyReqError(null);
      await loadAll();
      flash('ok', 'Duty requirement saved.');
    } catch (err) {
      flash('err', err instanceof Error ? err.message : 'Unable to save requirement.');
    }
  };

  const handleDuplicateRequirement = async (req: DutyRequirement) => {
    try {
      await api.duplicateRequirement(req.id, addDaysIso(req.end_date, 1), addDaysIso(req.end_date, 7));
      await loadAll();
      flash('ok', 'Requirement duplicated for the following week.');
    } catch (err) {
      flash('err', err instanceof Error ? err.message : 'Unable to duplicate requirement.');
    }
  };

  const handleCancelRequirement = async (reqId: number) => {
    try {
      await api.cancelRequirement(reqId);
      await loadAll();
      flash('ok', 'Requirement cancelled.');
    } catch (err) {
      flash('err', err instanceof Error ? err.message : 'Unable to cancel requirement.');
    }
  };

  const handleReviseRoster = async () => {
    if (!roster) return;
    try {
      const rev = await api.reviseRoster(roster.id, 'Revision created for schedule updates');
      setRoster(rev);
      flash('ok', `Created editable revision #${rev.id} (v${rev.version}).`);
    } catch (err) {
      flash('err', err instanceof Error ? err.message : 'Unable to create roster revision.');
    }
  };

  const openOverride = async (a: RosterAssignment, preferredOfficerId?: string) => {
    setOverrideTarget(a);
    setOverrideError(null);
    setForceSoft(false);
    setReasonText('');
    setCandidates([]);
    try {
      const rawList = await api.getSlotCandidates(a.slot_id, {
        excludePersonnelId: a.personnel_id,
        memberRole: a.member_role,
      });
      // P1-4: Never preselect or display the incumbent officer being replaced
      const list = rawList.filter((c) => c.personnel_id !== a.personnel_id);
      setCandidates(list);
      const preferred =
        preferredOfficerId && list.some((c) => c.personnel_id === preferredOfficerId)
          ? preferredOfficerId
          : null;
      setChosenCandId(preferred ?? list.find((c) => c.eligible)?.personnel_id ?? '');
    } catch (err) {
      setOverrideError({
        msg: err instanceof Error ? err.message : 'Unable to load replacement candidates.',
        hard: false,
      });
    }
  };

  const chosenCand = candidates.find((c) => c.personnel_id === chosenCandId);

  const handleSubmitOverride = async () => {
    if (!roster || !overrideTarget || !chosenCandId) return;
    setOverrideError(null);

    if (chosenCand?.hard_gate_failed) {
      setOverrideError({ msg: `Blocked — ${chosenCand.hard_gate_failed}`, hard: true });
      return;
    }
    const minChars = ruleDraft?.override_reason_min_chars ?? 10;
    if (reasonText.trim().length < minChars) {
      setOverrideError({
        msg: `Mandatory justification must be at least ${minChars} characters.`,
        hard: false,
      });
      return;
    }
    if (chosenCand?.soft_rule_warning && !forceSoft) {
      setOverrideError({
        msg: `Soft rule warning: ${chosenCand.soft_rule_warning}. Tick "Force Soft Rule Override" to proceed.`,
        hard: false,
      });
      return;
    }

    try {
      const updated = await api.overrideAssignment(roster.id, roster.version, {
        slot_id: overrideTarget.slot_id,
        action: forceSoft ? 'FORCE_SOFT' : 'REPLACE',
        added_personnel: chosenCandId,
        removed_personnel: overrideTarget.personnel_id,
        reason_code: reasonCode,
        reason_text: reasonText.trim(),
        force_soft: forceSoft,
      });
      setRoster(updated);
      setOverrideTarget(null);
      window.dispatchEvent(new Event('df:refresh'));
      flash(
        'ok',
        updated.state === 'PUBLISHED'
          ? `Assignment updated (v${updated.version}). Strength Board & officer duties updated.`
          : `Assignment updated in ${updated.state} v${updated.version}. Click "Publish Changes Now" to update the Strength Board & officers' duties.`,
      );
    } catch (err) {
      if (err instanceof ApiError) {
        setOverrideError({ msg: err.message, hard: err.isSoftRule === false });
      } else {
        setOverrideError({
          msg: err instanceof Error ? err.message : 'Save failed. Your input has been preserved—please retry.',
          hard: false,
        });
      }
    }
  };

  const handleTransition = async (action: 'submit' | 'approve' | 'publish') => {
    if (!roster) return;
    try {
      const updated = await api.transitionRoster(roster.id, action);
      setRoster(updated);
      window.dispatchEvent(new Event('df:refresh'));
      flash('ok', `Roster status updated to ${updated.state} (v${updated.version}).`);
    } catch (err) {
      flash('err', err instanceof Error ? err.message : 'Unable to update roster state.');
    }
  };

  const handlePublishNow = async () => {
    if (!roster || roster.state === 'PUBLISHED') return;
    try {
      let current = roster;
      if (current.state === 'DRAFT') {
        current = await api.transitionRoster(current.id, 'submit');
      }
      if (current.state === 'PROPOSED') {
        current = await api.transitionRoster(current.id, 'approve');
      }
      if (current.state === 'APPROVED') {
        current = await api.transitionRoster(current.id, 'publish');
      }
      setRoster(current);
      window.dispatchEvent(new Event('df:refresh'));
      flash('ok', `Roster v${current.version} published — Strength Board and Officers' My Duty are now updated.`);
    } catch (err) {
      flash('err', err instanceof Error ? err.message : 'Unable to publish roster changes.');
    }
  };

  const handleLeaveDecision = async (lvId: string, action: 'approve' | 'reject') => {
    try {
      await api.decideLeave(lvId, action);
      const list = await api.getLeaves();
      setLeaves(list);
      flash('ok', `Leave request ${action === 'approve' ? 'approved and leave balance updated' : 'rejected'}.`);
    } catch (err) {
      flash('err', err instanceof Error ? err.message : 'Unable to update leave request.');
    }
  };

  const handleSaveRules = async () => {
    if (!ruleDraft) return;
    const updated = await api.updateRules(stationId, ruleDraft);
    flash('ok', `Station duty rules saved (v${updated.rule_config_version}).`);
  };

  // Group assignments into duty × day matrix, keeping an array per shift & date so every team member renders
  const matrix = useMemo(() => {
    if (!roster) {
      return {
        dates: [] as string[],
        rows: [] as { tplCode: string; tplName: string; shift: string; cells: Record<string, RosterAssignment[]> }[],
      };
    }
    const dates = Array.from(new Set(roster.assignments.map((a) => a.date))).sort();
    const rowMap = new Map<
      string,
      { tplCode: string; tplName: string; shift: string; cells: Record<string, RosterAssignment[]> }
    >();
    for (const a of roster.assignments) {
      const rowKey = `${a.tpl_code}:${a.shift}`;
      if (!rowMap.has(rowKey)) {
        rowMap.set(rowKey, { tplCode: a.tpl_code, tplName: a.tpl_name, shift: a.shift, cells: {} });
      }
      const bucket = rowMap.get(rowKey)!.cells[a.date] ?? [];
      bucket.push(a);
      rowMap.get(rowKey)!.cells[a.date] = bucket;
    }
    return { dates, rows: Array.from(rowMap.values()) };
  }, [roster]);

  const categorySlices = useMemo(() => {
    if (!roster) return [];
    const counts: Record<string, number> = {};
    for (const a of roster.assignments) {
      counts[a.category] = (counts[a.category] ?? 0) + 1;
    }
    const palette: Record<string, string> = {
      STATION: 'var(--chart-station)',
      BEAT_PATROL: 'var(--chart-patrol)',
      SPL_EMERGENCY: 'var(--chart-emergency)',
      COURT: 'var(--chart-court)',
      INVESTIGATION: 'var(--chart-investigation)',
      TRAINING: 'var(--chart-training)',
      TRAFFIC: 'var(--chart-traffic)',
    };
    return Object.entries(counts).map(([k, v]) => ({
      label: k.replace('_', ' '),
      value: v,
      color: palette[k] ?? 'var(--chart-fallback)',
    }));
  }, [roster]);

  const publishBlocked = !roster || roster.conservation_delta !== 0 || roster.open_drifts > 0;

  const tabs: { key: Tab; label: string; icon: React.ReactNode; badge?: number }[] = [
    { key: 'overview', label: t('nav.overview'), icon: <BarChart3 className="w-3.5 h-3.5" /> },
    {
      key: 'requirements',
      label: 'Requirements',
      icon: <Edit3 className="w-3.5 h-3.5" />,
      badge: requirements.length || undefined,
    },
    { key: 'roster', label: t('nav.roster'), icon: <Layers className="w-3.5 h-3.5" /> },
    { key: 'simulator', label: 'Live Simulator', icon: <Sparkles className="w-3.5 h-3.5" /> },
    { key: 'ood', label: 'Out-of-District', icon: <MapPin className="w-3.5 h-3.5" /> },
    { key: 'approvals', label: t('nav.approvals'), icon: <History className="w-3.5 h-3.5" /> },
    {
      key: 'leaves',
      label: t('nav.leaves'),
      icon: <CalendarX className="w-3.5 h-3.5" />,
      badge: leaves.filter((l) => l.state === 'PENDING').length || undefined,
    },
    { key: 'settings', label: t('nav.settings'), icon: <Settings className="w-3.5 h-3.5" /> },
  ];

  return (
    <div className="space-y-4">
      {toast && (
        <div
          className={`rounded-lg px-4 py-2 text-xs font-medium flex items-center gap-2 border ${
            toast.kind === 'ok'
              ? 'bg-emerald-50 border-emerald-300 text-emerald-900'
              : 'bg-rose-50 border-rose-300 text-rose-900'
          }`}
        >
          {toast.kind === 'ok' ? (
            <CheckCircle2 className="w-4 h-4 text-emerald-600" />
          ) : (
            <ShieldX className="w-4 h-4 text-rose-600" />
          )}
          {toast.text}
        </div>
      )}

      {/* Sub-tabs + Generate CTA */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-2">
        <Tabs items={tabs} activeKey={tab} onChange={setTab} ariaLabel={t('nav.command')} />
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="date"
            value={startDate}
            onChange={(e) => setStartDate(e.target.value)}
            aria-label="Roster start date"
            className="rounded-md border border-slate-300 bg-white px-2.5 min-h-[34px] text-xs font-medium text-navy-900"
          />
          <select
            value={period}
            onChange={(e) => setPeriod(e.target.value as Roster['period'])}
            aria-label="Roster period"
            className="rounded-md border border-slate-300 bg-white px-2.5 min-h-[34px] text-xs font-medium text-navy-900"
          >
            <option value="DAILY">Daily</option>
            <option value="WEEKLY">Weekly</option>
            <option value="MONTHLY">Monthly</option>
          </select>
          <Button size="sm" onClick={onOpenBoard}>
            ಬಲಾಬಲ Board
          </Button>
          {roster?.state === 'PUBLISHED' && (
            <Button size="sm" variant="secondary" onClick={handleReviseRoster}>
              Revise Published
            </Button>
          )}
          <Button variant="primary" size="sm" onClick={() => setStudioOpen(true)} disabled={generating}>
            <Play className="w-3.5 h-3.5" />
            {generating ? t('command.generating') : t('command.generateRoster')}
          </Button>
        </div>
      </div>

      {/* Empty Requirements Rejection Banner with Add Requirements CTA */}
      {emptyReqError && (
        <div role="alert" className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-xs text-amber-950 flex flex-wrap items-center justify-between gap-3">
          <span>{emptyReqError}</span>
          <Button
            size="sm"
            variant="primary"
            onClick={() => {
              setReqForm((f) => ({
                ...f,
                start_date: startDate,
                end_date: computePeriodEndIso(startDate, period),
              }));
              setTab('requirements');
            }}
          >
            Add Requirements
          </Button>
        </div>
      )}

      {/* Requirements Management Tab */}
      {tab === 'requirements' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          <div className="lg:col-span-5">
            <Card title="Add Duty Requirement" subtitle="Define shift, dates, headcount, location, and priority (IST dates stored in UTC).">
              <form onSubmit={handleCreateRequirement} className="space-y-3 text-xs">
                <div>
                  <label htmlFor="req-template" className="font-semibold text-slate-700 block mb-1">Duty Template</label>
                  <select
                    id="req-template"
                    value={reqForm.template_id}
                    onChange={(e) => setReqForm((f) => ({ ...f, template_id: Number(e.target.value) }))}
                    className="w-full rounded border border-slate-300 px-2.5 py-2 bg-white"
                    required
                  >
                    {templates.map((tpl) => (
                      <option key={tpl.id} value={tpl.id}>
                        {tpl.name_en} ({tpl.code} • {tpl.is_night ? 'Night' : 'Day'})
                      </option>
                    ))}
                  </select>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label htmlFor="req-start" className="font-semibold text-slate-700 block mb-1">Start Date</label>
                    <input
                      id="req-start"
                      type="date"
                      value={reqForm.start_date}
                      onChange={(e) => setReqForm((f) => ({ ...f, start_date: e.target.value }))}
                      className="w-full rounded border border-slate-300 px-2.5 py-2"
                      required
                    />
                  </div>
                  <div>
                    <label htmlFor="req-end" className="font-semibold text-slate-700 block mb-1">End Date</label>
                    <input
                      id="req-end"
                      type="date"
                      value={reqForm.end_date}
                      onChange={(e) => setReqForm((f) => ({ ...f, end_date: e.target.value }))}
                      className="w-full rounded border border-slate-300 px-2.5 py-2"
                      required
                    />
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label htmlFor="req-headcount" className="font-semibold text-slate-700 block mb-1">Headcount</label>
                    <input
                      id="req-headcount"
                      type="number"
                      min={1}
                      max={20}
                      value={reqForm.headcount}
                      onChange={(e) => setReqForm((f) => ({ ...f, headcount: Number(e.target.value) }))}
                      className="w-full rounded border border-slate-300 px-2.5 py-2"
                      required
                    />
                  </div>
                  <div>
                    <label htmlFor="req-priority" className="font-semibold text-slate-700 block mb-1">Priority</label>
                    <input
                      id="req-priority"
                      type="number"
                      min={1}
                      max={100}
                      value={reqForm.priority}
                      onChange={(e) => setReqForm((f) => ({ ...f, priority: Number(e.target.value) }))}
                      className="w-full rounded border border-slate-300 px-2.5 py-2"
                    />
                  </div>
                </div>
                <div>
                  <label htmlFor="req-location" className="font-semibold text-slate-700 block mb-1">Location / Post Note</label>
                  <input
                    id="req-location"
                    type="text"
                    value={reqForm.location}
                    onChange={(e) => setReqForm((f) => ({ ...f, location: e.target.value }))}
                    placeholder="e.g. Station Main Gate / Sector 2"
                    className="w-full rounded border border-slate-300 px-2.5 py-2"
                  />
                </div>
                <Button type="submit" variant="primary" className="w-full">
                  Save Requirement
                </Button>
              </form>
            </Card>
          </div>
          <div className="lg:col-span-7">
            <Card title="Active Station Requirements" bodyClassName="p-0">
              {requirements.length === 0 ? (
                <div className="p-6 text-center text-xs text-slate-500">
                  No active requirements found for this station. Add one on the left before generating a roster.
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs text-left">
                    <thead className="bg-slate-50 text-slate-600 uppercase text-[10px] border-b border-slate-200">
                      <tr>
                        <th className="py-2 px-3">Duty</th>
                        <th className="py-2 px-3">Dates</th>
                        <th className="py-2 px-3 text-right">Headcount</th>
                        <th className="py-2 px-3 text-right">Actions</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {requirements.map((req) => (
                        <tr key={req.id} className="hover:bg-slate-50">
                          <td className="py-2 px-3">
                            <div className="font-bold text-navy-900">{req.template_name_en ?? req.template_code}</div>
                            {req.location && <div className="text-[10px] text-slate-500">{req.location}</div>}
                          </td>
                          <td className="py-2 px-3 font-mono text-[11px] tabular-nums">
                            {req.start_date} → {req.end_date}
                          </td>
                          <td className="py-2 px-3 text-right font-bold tabular-nums">{req.headcount}</td>
                          <td className="py-2 px-3 text-right space-x-1.5 whitespace-nowrap">
                            <Button size="sm" onClick={() => handleDuplicateRequirement(req)}>
                              Duplicate +7d
                            </Button>
                            <Button size="sm" variant="danger" onClick={() => handleCancelRequirement(req.id)}>
                              Cancel
                            </Button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
          </div>
        </div>
      )}

      {/* Empty Roster State */}
      {!roster && (tab === 'overview' || tab === 'roster' || tab === 'approvals') && (
        <Card
          title="No Roster Generated Yet"
          subtitle="Generate a deterministic weekly roster for this station using the pure rule engine (passes 0–4, gates G1–G14)."
        >
          <div className="flex flex-wrap items-center justify-between gap-3 py-2 text-xs text-slate-600">
            <span>
              Click <strong>{t('command.generateRoster')}</strong> to create the initial weekly proposal with explainability JSON and runner-up counterfactuals.
            </span>
            <Button variant="primary" size="sm" onClick={handleGenerate} disabled={generating}>
              <Play className="w-3.5 h-3.5" />
              {generating ? t('command.generating') : t('command.generateRoster')}
            </Button>
          </div>
        </Card>
      )}

      {/* Overview */}
      {tab === 'overview' && roster && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            <StatTile
              label="Filled Duties"
              value={roster.metrics.filled_count}
              hint="Active assignments this week"
              tone="navy"
            />
            <StatTile
              label="Workload Balance"
              value={roster.metrics.gini.toFixed(2)}
              hint={`Max consecutive nights: ${roster.metrics.max_consec_nights}`}
              tone={roster.metrics.gini <= 0.15 ? 'success' : 'warning'}
            />
            <StatTile
              label="Unfilled Duties"
              value={roster.metrics.unfilled_count}
              hint="Needs replacement or review"
              tone={roster.metrics.unfilled_count > 0 ? 'warning' : 'success'}
            />
            <StatTile
              label="Roster Status"
              value={roster.state}
              hint={`Version v${roster.version}`}
              tone={roster.state === 'PUBLISHED' ? 'success' : 'navy'}
            />
          </div>
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
            <div className="lg:col-span-6">
              <Card title="Deployment Mix by Category">
                <DeploymentDonut slices={categorySlices} totalLabel="Slots" />
              </Card>
            </div>
            <div className="lg:col-span-6">
              <Card title="Operational Readiness & Alerts">
                <div className="space-y-2.5 text-xs">
                  <div className="p-2.5 rounded border border-slate-200 bg-slate-50 flex items-center justify-between">
                    <span>Proposal Hash</span>
                    <code className="font-mono text-[11px] text-navy-900">{roster.proposal_hash.slice(0, 18)}…</code>
                  </div>
                  <div className="p-2.5 rounded border border-slate-200 bg-slate-50 flex items-center justify-between">
                    <span>Engine & Rules</span>
                    <span className="font-mono font-semibold">
                      v{roster.engine_version} • rules v{roster.rule_config_version}
                    </span>
                  </div>
                  {publishBlocked ? (
                    <div className="p-3 rounded border border-rose-200 bg-rose-50 text-rose-800 flex items-center justify-between gap-2">
                      <span>{t('command.publishBlocked')}</span>
                      <Button size="sm" variant="danger" onClick={onOpenBoard}>
                        Inspect D1–D4
                      </Button>
                    </div>
                  ) : (
                    <div className="p-3 rounded border border-emerald-200 bg-emerald-50 text-emerald-800">
                      Zero drift verified. Ready for SHO approval and publishing.
                    </div>
                  )}
                </div>
              </Card>
            </div>
          </div>
        </div>
      )}

      {/* Weekly Roster Grid */}
      {tab === 'roster' && roster && (
        <Card
          title={
            <span className="flex flex-wrap items-center gap-2">
              <span>
                Weekly Roster Grid ({roster.start_date} → {roster.end_date})
              </span>
              <Badge tone="navy">v{roster.version}</Badge>
              <Badge tone={roster.state === 'PUBLISHED' ? 'success' : 'brass'}>{roster.state}</Badge>
            </span>
          }
          subtitle="Click any cell to open the Why? Explainability Drawer (gates + score terms + top-2 runner-ups). Use edit icon for reason-logged overrides."
          actions={
            <div className="flex items-center gap-3">
              <div className="flex items-center gap-1.5 text-xs">
                <span className="text-slate-500 font-medium">{t('command.gini')}:</span>
                <GiniIndicator value={roster.metrics.gini} />
              </div>
              <Badge tone={publishBlocked ? 'danger' : 'success'}>
                Δ = {roster.conservation_delta}
              </Badge>
            </div>
          }
          bodyClassName="p-0"
        >
          {roster.state !== 'PUBLISHED' && (
            <div className="px-4 py-2.5 bg-amber-50 border-b border-amber-200 flex flex-wrap items-center justify-between gap-2 text-xs text-amber-950">
              <span>
                <strong>Unpublished changes (v{roster.version} · {roster.state}):</strong> Publish this roster so edits appear on the Strength Board (ಬಲಾಬಲ) and Officers&apos; My Duty.
              </span>
              <Button size="sm" variant="primary" onClick={() => void handlePublishNow()}>
                <CheckCircle2 className="w-3.5 h-3.5" />
                Publish Changes Now
              </Button>
            </div>
          )}
          <div className="overflow-x-auto">
            <table className="w-full text-xs border-collapse">
              <thead>
                <tr className="bg-slate-100 text-navy-900 border-b border-slate-200">
                  <th className="py-2.5 px-3 text-left font-bold sticky left-0 bg-slate-100 border-r border-slate-200 min-w-[165px]">
                    Duty Template
                  </th>
                  {matrix.dates.map((d) => (
                    <th key={d} className="py-2.5 px-2 text-center font-semibold tabular-nums min-w-[125px] border-r border-slate-200">
                      <div>{d.slice(5)}</div>
                      <div className="text-[10px] font-normal text-slate-500">
                        {new Date(`${d}T00:00:00`).toLocaleDateString('en-US', { weekday: 'short' })}
                      </div>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200">
                {matrix.rows.map((row) => (
                  <tr key={row.tplCode} className="hover:bg-slate-50/50">
                    <td className="py-2 px-3 sticky left-0 bg-white border-r border-slate-200">
                      <div className="font-bold text-navy-900 flex items-center gap-1.5">
                        {row.tplName}
                      </div>
                      <div className="flex items-center gap-1.5 mt-0.5 text-[10px] text-slate-500">
                        <span className={row.shift === 'NIGHT' ? 'text-navy-800 font-semibold' : 'text-amber-700 font-semibold'}>
                          {row.shift}
                        </span>
                        <span>• {row.tplCode}</span>
                      </div>
                    </td>
                    {matrix.dates.map((d) => {
                      const members = row.cells[d] ?? [];
                      if (members.length === 0) {
                        return (
                          <td key={d} className="py-2 px-2 text-center text-[10px] text-slate-400 bg-slate-50/60 border-r border-slate-100">
                            —
                          </td>
                        );
                      }
                      return (
                        <td
                          key={d}
                          className="p-1.5 border-r border-slate-100 align-top space-y-1"
                        >
                          {members.map((cell) => {
                            const heat =
                              cell.strain_su >= 3.0
                                ? 'border-l-rose-500 bg-rose-50/40'
                                : cell.strain_su >= 2.0
                                  ? 'border-l-amber-500 bg-amber-50/40'
                                  : 'border-l-emerald-500 bg-white';
                            return (
                              <div
                                key={cell.id}
                                className={`border border-slate-200 border-l-[3px] ${heat} rounded p-1.5 hover:border-navy-400 transition-colors group`}
                              >
                                <div className="flex items-start justify-between gap-1">
                                  <div className="text-left flex-1 min-w-0 min-h-[28px] py-0.5">
                                    <div className="font-bold text-navy-900 tabular-nums flex items-center gap-1 truncate">
                                      {cell.pinned && <Pin className="w-3 h-3 text-brass-600 shrink-0" />}
                                      {cell.dual_charge && <GitMerge className="w-3 h-3 text-amber-700 shrink-0" />}
                                      <PersonnelLink
                                        personnelId={cell.personnel_id}
                                        seed={{
                                          id: cell.personnel_id,
                                          name_en: cell.officer_name,
                                          label: cell.officer_label,
                                          rank: cell.rank,
                                          station_id: stationId,
                                        }}
                                        label={cell.officer_label}
                                        className="font-bold text-navy-900 truncate"
                                        stopPropagation
                                      />
                                    </div>
                                    {cell.member_role && cell.member_role !== 'SOLO' && (
                                      <div className="text-xs font-semibold text-navy-800 bg-navy-100/80 rounded px-1 mt-0.5 inline-block">
                                        {cell.member_role}
                                      </div>
                                    )}
                                  </div>
                                  <button
                                    type="button"
                                    onClick={() => openOverride(cell)}
                                    className="min-w-[28px] min-h-[28px] inline-flex items-center justify-center rounded text-slate-600 hover:text-navy-900 hover:bg-slate-200 shrink-0"
                                    aria-label={`Override ${cell.officer_label}`}
                                    title="Override member"
                                  >
                                    <Edit3 className="w-3.5 h-3.5" />
                                  </button>
                                </div>
                                <div className="flex items-center justify-between text-xs text-slate-600 mt-1 tabular-nums">
                                  <span>{cell.strain_su.toFixed(1)} SU</span>
                                  <span className="flex items-center gap-1">
                                    {cell.source !== 'ENGINE' && (
                                      <span className="px-1 rounded bg-amber-100 text-amber-900 font-bold">
                                        {cell.source === 'UNDERSTUDY' ? 'UND' : 'OVR'}
                                      </span>
                                    )}
                                    <button
                                      type="button"
                                      onClick={() => setSelectedAssign(cell)}
                                      aria-label={`Explain assignment for ${cell.officer_label}`}
                                      className="min-w-[24px] min-h-[24px] inline-flex items-center justify-center rounded text-slate-600 hover:text-navy-900 hover:bg-slate-200"
                                    >
                                      <HelpCircle className="w-3.5 h-3.5" />
                                    </button>
                                  </span>
                                </div>
                              </div>
                            );
                          })}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {/* SU Heat Strip Legend */}
          <div className="px-4 py-2 bg-slate-50 border-t border-slate-200 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-600">
            <div className="flex items-center gap-4">
              <span className="flex items-center gap-1">
                <span className="w-2.5 h-2.5 rounded-sm bg-emerald-500" /> Low Strain (&lt;2 SU)
              </span>
              <span className="flex items-center gap-1">
                <span className="w-2.5 h-2.5 rounded-sm bg-amber-500" /> Moderate (2–2.9 SU)
              </span>
              <span className="flex items-center gap-1">
                <span className="w-2.5 h-2.5 rounded-sm bg-rose-500" /> High Night Strain (≥3 SU)
              </span>
            </div>
            <span>
              <Pin className="w-3 h-3 inline text-brass-600" /> Continuity Anchor Shield • Click cell for Why?
            </span>
          </div>
        </Card>
      )}

      {/* Approvals & Version Diff */}
      {tab === 'approvals' && roster && (
        <div className="space-y-4">
          <Card title={t('command.workflowState')} subtitle="DRAFT → PROPOSED → APPROVED → PUBLISHED (immutable hash snapshot)">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div className="flex items-center gap-2">
                {(['DRAFT', 'PROPOSED', 'APPROVED', 'PUBLISHED'] as const).map((st, idx) => (
                  <React.Fragment key={st}>
                    <div
                      className={`px-3 py-1.5 rounded-md text-xs font-bold border ${
                        roster.state === st
                          ? 'bg-navy-900 text-white border-navy-900'
                          : 'bg-slate-50 text-slate-500 border-slate-200'
                      }`}
                    >
                      {st}
                    </div>
                    {idx < 3 && <span className="text-slate-300">→</span>}
                  </React.Fragment>
                ))}
              </div>
              <div className="flex items-center gap-2">
                <Button size="sm" onClick={() => handleTransition('submit')}>
                  {t('command.submitForApproval')}
                </Button>
                <Button size="sm" variant="secondary" onClick={() => handleTransition('approve')}>
                  {t('command.approveRoster')}
                </Button>
                <Button
                  size="sm"
                  variant="success"
                  disabled={publishBlocked}
                  onClick={() => handleTransition('publish')}
                >
                  <Lock className="w-3.5 h-3.5" />
                  {t('command.publishRoster')}
                </Button>
              </div>
            </div>
            {publishBlocked && (
              <div className="mt-3 text-xs bg-rose-50 border border-rose-200 text-rose-800 rounded p-2.5">
                {t('command.publishBlocked')} (Current Δ = {roster.conservation_delta}, open drifts = {roster.open_drifts})
              </div>
            )}
          </Card>

          <Card title="Version History & Modification Diff">
            <div className="divide-y divide-slate-100">
              {roster.history.map((h) => (
                <div key={h.version} className="py-3 flex flex-wrap items-start justify-between gap-2 text-xs">
                  <div className="space-y-0.5">
                    <div className="flex items-center gap-2">
                      <Badge tone="navy">v{h.version}</Badge>
                      <span className="font-bold text-navy-900">{h.action}</span>
                      <span className="text-slate-500">by {h.actor}</span>
                      {h.reason_code && <Badge tone="warning">{h.reason_code}</Badge>}
                    </div>
                    <p className="text-slate-700">{h.summary}</p>
                    {h.reason_text && (
                      <p className="text-[11px] text-slate-500 italic">“{h.reason_text}”</p>
                    )}
                  </div>
                  <div className="text-right tabular-nums text-[11px] text-slate-400">
                    <div>{h.at.slice(0, 16).replace('T', ' ')}</div>
                    {h.burden_delta !== undefined && (
                      <div className="text-amber-700 font-semibold">+{h.burden_delta} SU burden Δ</div>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </Card>
        </div>
      )}

      {/* Leave Queue */}
      {tab === 'leaves' && (
        <Card title="Leave Approval Queue" subtitle="Review and approve or reject station leave requests. Approved leave automatically updates availability and balance.">
          {leaves.length === 0 ? (
            <div className="py-8 text-center text-xs text-slate-500">No leave requests found for this station.</div>
          ) : (
            <div className="space-y-3">
              {leaves.map((lv) => (
                <div
                  key={lv.id}
                  className="border border-slate-200 rounded-lg p-3.5 flex flex-wrap items-center justify-between gap-3 text-xs"
                >
                  <div>
                    <div className="flex items-center gap-2">
                      <PersonnelLink
                        personnelId={lv.personnel_id}
                        seed={{
                          id: lv.personnel_id,
                          name_en: lv.officer_name || lv.officer_label,
                          label: lv.officer_label,
                          station_id: lv.station_id,
                        }}
                        label={`${lv.officer_label}${lv.officer_name ? ` — ${lv.officer_name}` : ''}`}
                        className="font-bold text-navy-900"
                      />
                      <Badge tone="info">{lv.kind}</Badge>
                      <Badge
                        tone={
                          lv.state === 'APPROVED'
                            ? 'success'
                            : lv.state === 'REJECTED'
                              ? 'danger'
                              : 'warning'
                        }
                      >
                        {lv.state}
                      </Badge>
                    </div>
                    <div className="text-slate-600 mt-1 tabular-nums">
                      {lv.from_date} → {lv.to_date} ({lv.days} day{lv.days > 1 ? 's' : ''})
                      {lv.reason ? ` • ${lv.reason}` : ''}
                    </div>
                  </div>
                  {lv.state === 'PENDING' && (
                    <div className="flex items-center gap-2">
                      <Button size="sm" variant="success" onClick={() => handleLeaveDecision(lv.id, 'approve')}>
                        <CheckCircle2 className="w-3.5 h-3.5" />
                        Approve
                      </Button>
                      <Button size="sm" variant="danger" onClick={() => handleLeaveDecision(lv.id, 'reject')}>
                        Reject
                      </Button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </Card>
      )}

      {/* Rules, Templates & Continuity Pins */}
      {tab === 'settings' && ruleDraft && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          <div className="lg:col-span-7 space-y-4">
            <Card
              title={`${t('command.rulesEditorTitle')} — v${currentStation?.rule_config_version ?? 1}`}
              subtitle="Validated against RuleConfig schema. Saving bumps rule_config_version and records audit entry."
              actions={
                <Button variant="primary" size="sm" onClick={handleSaveRules}>
                  Save Rules
                </Button>
              }
            >
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 text-xs">
                <div>
                  <label htmlFor="rule-min-rest" className="font-semibold text-slate-700 block mb-1">Min Rest Hours (G5)</label>
                  <input
                    id="rule-min-rest"
                    type="number"
                    value={ruleDraft.min_rest_hours}
                    onChange={(e) => setRuleDraft({ ...ruleDraft, min_rest_hours: Number(e.target.value) })}
                    className="w-full rounded border border-slate-300 px-2.5 py-2 tabular-nums"
                  />
                </div>
                <div>
                  <label htmlFor="rule-post-night" className="font-semibold text-slate-700 block mb-1">Post-Night Rest (G6)</label>
                  <input
                    id="rule-post-night"
                    type="number"
                    value={ruleDraft.post_night_rest_hours}
                    onChange={(e) => setRuleDraft({ ...ruleDraft, post_night_rest_hours: Number(e.target.value) })}
                    className="w-full rounded border border-slate-300 px-2.5 py-2 tabular-nums"
                  />
                </div>
                <div>
                  <label htmlFor="rule-max-consec" className="font-semibold text-slate-700 block mb-1">Max Consec. Nights (G7)</label>
                  <input
                    id="rule-max-consec"
                    type="number"
                    value={ruleDraft.max_consecutive_nights}
                    onChange={(e) => setRuleDraft({ ...ruleDraft, max_consecutive_nights: Number(e.target.value) })}
                    className="w-full rounded border border-slate-300 px-2.5 py-2 tabular-nums"
                  />
                </div>
                <div>
                  <label htmlFor="rule-override-chars" className="font-semibold text-slate-700 block mb-1">Override Min Chars</label>
                  <input
                    id="rule-override-chars"
                    type="number"
                    value={ruleDraft.override_reason_min_chars}
                    onChange={(e) => setRuleDraft({ ...ruleDraft, override_reason_min_chars: Number(e.target.value) })}
                    className="w-full rounded border border-slate-300 px-2.5 py-2 tabular-nums"
                  />
                </div>
                <div>
                  <label htmlFor="rule-coff-expiry" className="font-semibold text-slate-700 block mb-1">C-OFF Expiry (days)</label>
                  <input
                    id="rule-coff-expiry"
                    type="number"
                    value={ruleDraft.coff_expiry_days}
                    onChange={(e) => setRuleDraft({ ...ruleDraft, coff_expiry_days: Number(e.target.value) })}
                    className="w-full rounded border border-slate-300 px-2.5 py-2 tabular-nums"
                  />
                </div>
                <div>
                  <label htmlFor="rule-general-floor" className="font-semibold text-slate-700 block mb-1">Min General Floor</label>
                  <input
                    id="rule-general-floor"
                    type="number"
                    value={ruleDraft.min_general_floor}
                    onChange={(e) => setRuleDraft({ ...ruleDraft, min_general_floor: Number(e.target.value) })}
                    className="w-full rounded border border-slate-300 px-2.5 py-2 tabular-nums"
                  />
                </div>
              </div>

              <div className="mt-4 pt-3 border-t border-slate-100">
                <div className="text-xs font-bold text-navy-900 mb-2">
                  {t('command.courtScaling')} (Confirmed default: SUN=0, SAT2=0, SAT4=1, HOLIDAY=0)
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
                  {(['SUN', 'SAT2', 'SAT4', 'HOLIDAY'] as const).map((k) => (
                    <div key={k} className="bg-slate-50 border border-slate-200 rounded p-2">
                      <label htmlFor={`rule-court-${k}`} className="block text-xs font-bold text-slate-600 mb-1">{k}</label>
                      <input
                        id={`rule-court-${k}`}
                        type="number"
                        step="0.5"
                        min="0"
                        max="2"
                        value={ruleDraft.court_scaling[k]}
                        onChange={(e) =>
                          setRuleDraft({
                            ...ruleDraft,
                            court_scaling: { ...ruleDraft.court_scaling, [k]: Number(e.target.value) },
                          })
                        }
                        className="w-full rounded border border-slate-300 px-2 py-1.5 bg-white tabular-nums font-bold"
                      />
                    </div>
                  ))}
                </div>
              </div>

              <div className="mt-4 pt-3 border-t border-slate-100">
                <div className="text-xs font-bold text-navy-900 mb-2">
                  Fairness Score Weights (Σ ={' '}
                  {Object.values(ruleDraft.weights)
                    .reduce((a, b) => a + b, 0)
                    .toFixed(2)}
                  ) — Override burden NEVER included
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-6 gap-2 text-xs">
                  {(['L', 'N', 'R', 'C', 'K', 'E'] as const).map((k) => (
                    <div key={k}>
                      <label htmlFor={`rule-weight-${k}`} className="block text-xs font-bold text-slate-600 mb-1">{k}</label>
                      <input
                        id={`rule-weight-${k}`}
                        type="number"
                        step="0.05"
                        value={ruleDraft.weights[k]}
                        onChange={(e) =>
                          setRuleDraft({
                            ...ruleDraft,
                            weights: { ...ruleDraft.weights, [k]: Number(e.target.value) },
                          })
                        }
                        className="w-full rounded border border-slate-300 px-2 py-1.5 tabular-nums"
                      />
                    </div>
                  ))}
                </div>
              </div>
            </Card>
          </div>

          <div className="lg:col-span-5 space-y-4">
            <Card
              title={t('command.continuityPins')}
              subtitle="Specialist posts (Station Writer, CCTNS, Special Branch) stay with their assigned officer unless on leave or released in Roster Studio."
            >
              <div className="space-y-2 text-xs">
                {pins.map((p) => (
                  <div key={`${p.post_code}-${p.personnel_id}`} className="border border-slate-200 rounded p-2.5 flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <div className="font-bold text-navy-900 flex items-center gap-1.5">
                        <Pin className="w-3 h-3 text-brass-600 shrink-0" />
                        <span className="truncate">{p.post_label || p.post_code}</span>
                      </div>
                      <PersonnelLink
                        personnelId={p.personnel_id}
                        seed={{
                          id: p.personnel_id,
                          label: p.officer_label || p.personnel_id,
                          station_id: p.station_id,
                          pinned_post: p.post_label || p.post_code,
                        }}
                        label={p.officer_label || p.personnel_id}
                        className="text-slate-600"
                      />
                    </div>
                    <Badge tone={p.role === 'ANCHOR' ? 'brass' : 'info'}>
                      {p.role === 'ANCHOR' ? 'Fixed Post' : 'Rotating'}
                    </Badge>
                  </div>
                ))}
              </div>
            </Card>

            <Card title={t('command.templatesReq')} bodyClassName="p-0">
              <div className="max-h-72 overflow-y-auto divide-y divide-slate-100 text-xs">
                {templates.map((tpl) => (
                  <div key={tpl.id} className="px-3.5 py-2 flex items-center justify-between gap-2">
                    <div>
                      <div className="font-semibold text-navy-900">
                        {tpl.name_en} <span className="text-[10px] font-mono text-slate-400">({tpl.code})</span>
                      </div>
                      <div className="text-[10px] text-slate-500">
                        {tpl.start_t}–{tpl.end_t} • {tpl.allowed_ranks.join('/')} • {tpl.strain_su} SU
                      </div>
                    </div>
                    <Badge tone={tpl.criticality === 'CRITICAL_HANDOVER' ? 'danger' : 'neutral'}>
                      {tpl.criticality.replace('_', ' ')}
                    </Badge>
                  </div>
                ))}
              </div>
            </Card>
          </div>
        </div>
      )}

      {/* Live Rotation Simulator (Operational Digital Twin) */}
      {tab === 'simulator' && (
        <LiveRotationSimulator
          stationId={stationId}
          rosterId={roster ? Number(roster.id) : null}
          onApplied={() => void loadAll()}
        />
      )}

      {/* Out-of-District Deployments */}
      {tab === 'ood' && <OutOfDistrictPanel stationId={stationId} />}

      {/* Why? Explainability Drawer */}
      <WhyExplainDrawer
        rosterId={roster?.id ?? null}
        assignment={selectedAssign}
        onClose={() => setSelectedAssign(null)}
        onRequestSwap={(a, preferredId) => {
          setSelectedAssign(null);
          void openOverride(a, preferredId);
        }}
      />

      {/* Interactive Roster Generation Studio Pop-up */}
      <RosterGeneratorModal
        open={studioOpen}
        onClose={() => setStudioOpen(false)}
        stationId={stationId}
        initialStartDate={startDate}
        initialPeriod={period}
        onGenerated={(created, meta) => {
          setRoster(created);
          setTab('roster');
          if (meta?.published) {
            flash(
              'ok',
              `${created.period} roster v${created.version} published (${created.start_date} → ${created.end_date}). Officers' duties for the next 7 days are now updated.`,
            );
          } else if (meta?.publishError) {
            flash(
              'err',
              `Roster draft v${created.version} generated, but auto-publish paused: ${meta.publishError}`,
            );
          } else {
            flash(
              'ok',
              `${created.period} roster draft v${created.version} generated (${created.start_date} → ${created.end_date}) with full per-officer explanations.`,
            );
          }
          window.dispatchEvent(new Event('df:refresh'));
          void loadAll();
        }}
      />

      {/* Override Modal */}
      <OverrideModal
        target={overrideTarget}
        candidates={candidates}
        chosenCandId={chosenCandId}
        onSelectCandidate={(id) => {
          setChosenCandId(id);
          setOverrideError(null);
        }}
        reasonCode={reasonCode}
        onReasonCodeChange={setReasonCode}
        reasonText={reasonText}
        onReasonTextChange={setReasonText}
        forceSoft={forceSoft}
        onForceSoftChange={setForceSoft}
        ruleDraft={ruleDraft}
        overrideError={overrideError}
        onClose={() => setOverrideTarget(null)}
        onSubmit={handleSubmitOverride}
      />
    </div>
  );
};
