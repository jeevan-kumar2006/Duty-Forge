import React, { useEffect, useState, useCallback, useMemo } from 'react';
import {
  Play,
  Pin,
  GitMerge,
  AlertTriangle,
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
import { Badge, Button, Card, Drawer, Modal, StatTile } from '../../components/ui';
import { DeploymentDonut, GiniIndicator, UnfilledFunnelChart } from '../../components/Charts';

type Tab = 'overview' | 'requirements' | 'roster' | 'unfilled' | 'approvals' | 'leaves' | 'settings';

function todayIst(): string {
  return new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' });
}

function addDaysIso(iso: string, days: number): string {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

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

  const flash = (kind: 'ok' | 'err', text: string) => {
    setToast({ kind, text });
    setTimeout(() => setToast(null), 4000);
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
    loadAll();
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

  const openOverride = async (a: RosterAssignment) => {
    setOverrideTarget(a);
    setOverrideError(null);
    setForceSoft(false);
    setReasonText('');
    setCandidates([]);
    try {
      const list = await api.getSlotCandidates(a.slot_id);
      setCandidates(list);
      setChosenCandId(list.find((c) => c.eligible)?.personnel_id ?? list[0]?.personnel_id ?? '');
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
      flash('ok', `Assignment updated (v${updated.version}). Affected officer will be notified.`);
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
      flash('ok', `Roster status updated to ${updated.state} (v${updated.version}).`);
    } catch (err) {
      flash('err', err instanceof Error ? err.message : 'Unable to update roster state.');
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
      STATION: '#102a43',
      BEAT_PATROL: '#c78a1e',
      SPL_EMERGENCY: '#e11d48',
      COURT: '#0284c7',
      INVESTIGATION: '#7c3aed',
      TRAINING: '#059669',
      TRAFFIC: '#d97706',
    };
    return Object.entries(counts).map(([k, v]) => ({
      label: k.replace('_', ' '),
      value: v,
      color: palette[k] ?? '#64748b',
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
    {
      key: 'unfilled',
      label: t('nav.unfilled'),
      icon: <AlertTriangle className="w-3.5 h-3.5" />,
      badge: roster?.unfilled.length || undefined,
    },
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
        <div className="flex flex-wrap gap-1.5">
          {tabs.map((item) => (
            <button
              key={item.key}
              onClick={() => setTab(item.key)}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-semibold ${
                tab === item.key
                  ? 'bg-navy-900 text-white'
                  : 'bg-white border border-slate-200 text-slate-700 hover:bg-slate-50'
              }`}
            >
              {item.icon}
              {item.label}
              {item.badge !== undefined && (
                <span className="ml-0.5 rounded-full bg-amber-500 text-white text-[10px] px-1.5 tabular-nums">
                  {item.badge}
                </span>
              )}
            </button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="date"
            value={startDate}
            onChange={(e) => setStartDate(e.target.value)}
            aria-label="Roster start date"
            className="rounded-md border border-slate-300 bg-white px-2 py-1 text-xs font-medium text-navy-900"
          />
          <select
            value={period}
            onChange={(e) => setPeriod(e.target.value as Roster['period'])}
            aria-label="Roster period"
            className="rounded-md border border-slate-300 bg-white px-2 py-1 text-xs font-medium text-navy-900"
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
          <Button variant="primary" size="sm" onClick={handleGenerate} disabled={generating}>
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
                end_date: addDaysIso(startDate, period === 'DAILY' ? 0 : period === 'MONTHLY' ? 29 : 6),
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
                  <label className="font-semibold text-slate-700 block mb-1">Duty Template</label>
                  <select
                    value={reqForm.template_id}
                    onChange={(e) => setReqForm((f) => ({ ...f, template_id: Number(e.target.value) }))}
                    className="w-full rounded border border-slate-300 px-2.5 py-1.5 bg-white"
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
                    <label className="font-semibold text-slate-700 block mb-1">Start Date</label>
                    <input
                      type="date"
                      value={reqForm.start_date}
                      onChange={(e) => setReqForm((f) => ({ ...f, start_date: e.target.value }))}
                      className="w-full rounded border border-slate-300 px-2.5 py-1.5"
                      required
                    />
                  </div>
                  <div>
                    <label className="font-semibold text-slate-700 block mb-1">End Date</label>
                    <input
                      type="date"
                      value={reqForm.end_date}
                      onChange={(e) => setReqForm((f) => ({ ...f, end_date: e.target.value }))}
                      className="w-full rounded border border-slate-300 px-2.5 py-1.5"
                      required
                    />
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="font-semibold text-slate-700 block mb-1">Headcount</label>
                    <input
                      type="number"
                      min={1}
                      max={20}
                      value={reqForm.headcount}
                      onChange={(e) => setReqForm((f) => ({ ...f, headcount: Number(e.target.value) }))}
                      className="w-full rounded border border-slate-300 px-2.5 py-1.5"
                      required
                    />
                  </div>
                  <div>
                    <label className="font-semibold text-slate-700 block mb-1">Priority</label>
                    <input
                      type="number"
                      min={1}
                      max={100}
                      value={reqForm.priority}
                      onChange={(e) => setReqForm((f) => ({ ...f, priority: Number(e.target.value) }))}
                      className="w-full rounded border border-slate-300 px-2.5 py-1.5"
                    />
                  </div>
                </div>
                <div>
                  <label className="font-semibold text-slate-700 block mb-1">Location / Post Note</label>
                  <input
                    type="text"
                    value={reqForm.location}
                    onChange={(e) => setReqForm((f) => ({ ...f, location: e.target.value }))}
                    placeholder="e.g. Station Main Gate / Sector 2"
                    className="w-full rounded border border-slate-300 px-2.5 py-1.5"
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
      {!roster && (tab === 'overview' || tab === 'roster' || tab === 'unfilled' || tab === 'approvals') && (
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
                                  <button
                                    onClick={() => setSelectedAssign(cell)}
                                    className="text-left flex-1 min-w-0"
                                    title="Open Why? Explainability"
                                  >
                                    <div className="font-bold text-navy-900 tabular-nums flex items-center gap-1 truncate">
                                      {cell.pinned && <Pin className="w-2.5 h-2.5 text-brass-600 shrink-0" />}
                                      {cell.dual_charge && <GitMerge className="w-2.5 h-2.5 text-amber-600 shrink-0" />}
                                      <span>{cell.officer_label}</span>
                                    </div>
                                    {cell.member_role && cell.member_role !== 'SOLO' && (
                                      <div className="text-[9px] font-semibold text-navy-700 bg-navy-100/80 rounded px-1 mt-0.5 inline-block">
                                        {cell.member_role}
                                      </div>
                                    )}
                                  </button>
                                  <button
                                    onClick={() => openOverride(cell)}
                                    className="p-0.5 rounded text-slate-400 hover:text-navy-900 hover:bg-slate-200"
                                    title="Override member"
                                  >
                                    <Edit3 className="w-3 h-3" />
                                  </button>
                                </div>
                                <div className="flex items-center justify-between text-[9px] text-slate-500 mt-1 tabular-nums">
                                  <span>{cell.strain_su.toFixed(1)} SU</span>
                                  <span className="flex items-center gap-0.5">
                                    {cell.source !== 'ENGINE' && (
                                      <span className="px-1 rounded bg-amber-100 text-amber-800 font-bold">
                                        {cell.source === 'UNDERSTUDY' ? 'UND' : 'OVR'}
                                      </span>
                                    )}
                                    <HelpCircle
                                      className="w-2.5 h-2.5 text-slate-400 group-hover:text-navy-700 cursor-pointer"
                                      onClick={() => setSelectedAssign(cell)}
                                    />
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

      {/* Unfilled Slots Root-Cause Funnel */}
      {tab === 'unfilled' && roster && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          {roster.unfilled.map((u) => (
            <Card
              key={u.slot_id}
              title={
                <span className="flex items-center gap-2">
                  <AlertTriangle className="w-4 h-4 text-amber-600" />
                  <span>{u.tpl_name}</span>
                  <Badge tone="danger">DOMINANT: {u.dominant_gate}</Badge>
                </span>
              }
              subtitle={`${u.station_name ?? 'Station'} • ${u.date} • ${u.shift} • Criticality: ${u.criticality}`}
            >
              <UnfilledFunnelChart steps={u.funnel} />
              <div className="mt-4 pt-3 border-t border-slate-100">
                <div className="text-[11px] font-bold uppercase text-slate-500 mb-1.5">
                  Actionable Suggestions
                </div>
                <ul className="space-y-1 text-xs text-slate-700 list-disc pl-4">
                  {u.suggestions.map((s) => (
                    <li key={s}>{s}</li>
                  ))}
                </ul>
              </div>
            </Card>
          ))}
        </div>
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
                      <span className="font-bold text-navy-900">
                        {lv.officer_label}
                        {lv.officer_name ? ` — ${lv.officer_name}` : ''}
                      </span>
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
                  <label className="font-semibold text-slate-700 block mb-1">Min Rest Hours (G5)</label>
                  <input
                    type="number"
                    value={ruleDraft.min_rest_hours}
                    onChange={(e) => setRuleDraft({ ...ruleDraft, min_rest_hours: Number(e.target.value) })}
                    className="w-full rounded border border-slate-300 px-2.5 py-1.5 tabular-nums"
                  />
                </div>
                <div>
                  <label className="font-semibold text-slate-700 block mb-1">Post-Night Rest (G6)</label>
                  <input
                    type="number"
                    value={ruleDraft.post_night_rest_hours}
                    onChange={(e) => setRuleDraft({ ...ruleDraft, post_night_rest_hours: Number(e.target.value) })}
                    className="w-full rounded border border-slate-300 px-2.5 py-1.5 tabular-nums"
                  />
                </div>
                <div>
                  <label className="font-semibold text-slate-700 block mb-1">Max Consec. Nights (G7)</label>
                  <input
                    type="number"
                    value={ruleDraft.max_consecutive_nights}
                    onChange={(e) => setRuleDraft({ ...ruleDraft, max_consecutive_nights: Number(e.target.value) })}
                    className="w-full rounded border border-slate-300 px-2.5 py-1.5 tabular-nums"
                  />
                </div>
                <div>
                  <label className="font-semibold text-slate-700 block mb-1">Override Min Chars</label>
                  <input
                    type="number"
                    value={ruleDraft.override_reason_min_chars}
                    onChange={(e) => setRuleDraft({ ...ruleDraft, override_reason_min_chars: Number(e.target.value) })}
                    className="w-full rounded border border-slate-300 px-2.5 py-1.5 tabular-nums"
                  />
                </div>
                <div>
                  <label className="font-semibold text-slate-700 block mb-1">C-OFF Expiry (days)</label>
                  <input
                    type="number"
                    value={ruleDraft.coff_expiry_days}
                    onChange={(e) => setRuleDraft({ ...ruleDraft, coff_expiry_days: Number(e.target.value) })}
                    className="w-full rounded border border-slate-300 px-2.5 py-1.5 tabular-nums"
                  />
                </div>
                <div>
                  <label className="font-semibold text-slate-700 block mb-1">Min General Floor</label>
                  <input
                    type="number"
                    value={ruleDraft.min_general_floor}
                    onChange={(e) => setRuleDraft({ ...ruleDraft, min_general_floor: Number(e.target.value) })}
                    className="w-full rounded border border-slate-300 px-2.5 py-1.5 tabular-nums"
                  />
                </div>
              </div>

              <div className="mt-4 pt-3 border-t border-slate-100">
                <div className="text-xs font-bold text-navy-900 mb-2">
                  {t('command.courtScaling')} (Confirmed default: SUN=0, SAT2=0, SAT4=1, HOLIDAY=0)
                </div>
                <div className="grid grid-cols-4 gap-2 text-xs">
                  {(['SUN', 'SAT2', 'SAT4', 'HOLIDAY'] as const).map((k) => (
                    <div key={k} className="bg-slate-50 border border-slate-200 rounded p-2">
                      <label className="block text-[10px] font-bold text-slate-500 mb-1">{k}</label>
                      <input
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
                        className="w-full rounded border border-slate-300 px-2 py-1 bg-white tabular-nums font-bold"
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
                <div className="grid grid-cols-6 gap-2 text-xs">
                  {(['L', 'N', 'R', 'C', 'K', 'E'] as const).map((k) => (
                    <div key={k}>
                      <label className="block text-[10px] font-bold text-slate-500 mb-1">{k}</label>
                      <input
                        type="number"
                        step="0.05"
                        value={ruleDraft.weights[k]}
                        onChange={(e) =>
                          setRuleDraft({
                            ...ruleDraft,
                            weights: { ...ruleDraft.weights, [k]: Number(e.target.value) },
                          })
                        }
                        className="w-full rounded border border-slate-300 px-1.5 py-1 tabular-nums"
                      />
                    </div>
                  ))}
                </div>
              </div>
            </Card>
          </div>

          <div className="lg:col-span-5 space-y-4">
            <Card title={t('command.continuityPins')} subtitle="Pass 1 Anchor Shield — pinned posts never rotated.">
              <div className="space-y-2 text-xs">
                {pins.map((p) => (
                  <div key={`${p.post_code}-${p.personnel_id}`} className="border border-slate-200 rounded p-2.5 flex items-center justify-between">
                    <div>
                      <div className="font-bold text-navy-900 flex items-center gap-1.5">
                        <Pin className="w-3 h-3 text-brass-600" />
                        {p.post_label}
                      </div>
                      <div className="text-slate-600">{p.officer_label}</div>
                    </div>
                    <Badge tone={p.role === 'ANCHOR' ? 'brass' : 'info'}>{p.role}</Badge>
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

      {/* Why? Explainability Drawer */}
      <Drawer
        open={Boolean(selectedAssign)}
        onClose={() => setSelectedAssign(null)}
        title={t('command.whyTitle')}
        subtitle={
          selectedAssign
            ? `${selectedAssign.tpl_name} • ${selectedAssign.date} • ${selectedAssign.officer_label}`
            : ''
        }
      >
        {selectedAssign && (
          <>
            <div className="bg-slate-50 border border-slate-200 rounded-lg p-3 flex items-center justify-between">
              <div>
                <div className="text-xs text-slate-500">Assigned Officer (Pass {selectedAssign.explain.pass})</div>
                <div className="text-base font-bold text-navy-900">
                  {selectedAssign.officer_label} — {selectedAssign.officer_name}
                </div>
                {selectedAssign.partner_label && (
                  <div className="text-xs text-navy-700 font-semibold mt-0.5">
                    Paired Partner: {selectedAssign.partner_label} (G12 Valid)
                  </div>
                )}
              </div>
              <div className="text-right">
                <div className="text-[10px] uppercase text-slate-500">Score</div>
                <div className="text-2xl font-bold text-emerald-700 tabular-nums">
                  {selectedAssign.explain.score.toFixed(3)}
                </div>
              </div>
            </div>

            <div>
              <h4 className="text-xs font-bold uppercase text-navy-900 mb-2">
                {t('command.passedGates')}
              </h4>
              <div className="space-y-1.5">
                {Object.entries(selectedAssign.explain.gates).map(([gate, desc]) => (
                  <div
                    key={gate}
                    className="flex items-center gap-2 text-xs bg-emerald-50/70 border border-emerald-200 rounded px-2.5 py-1.5"
                  >
                    <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 shrink-0" />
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
                {Object.entries(selectedAssign.explain.terms).map(([term, val]) => (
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
                {selectedAssign.explain.runner_ups.map((ru) => (
                  <div key={ru.id} className="border border-slate-200 rounded-lg p-3 text-xs">
                    <div className="flex items-center justify-between">
                      <span className="font-bold text-navy-900">{ru.label ?? ru.id}</span>
                      <span className="font-mono font-bold text-slate-700 tabular-nums">
                        {ru.score.toFixed(3)}{' '}
                        <span className="text-rose-600">
                          ({(ru.score - selectedAssign.explain.score).toFixed(3)})
                        </span>
                      </span>
                    </div>
                    <div className="text-[11px] text-slate-600 mt-1">{ru.why_lost}</div>
                    <div className="flex flex-wrap gap-1.5 mt-2">
                      {Object.entries(ru.delta).map(([k, d]) => (
                        <span
                          key={k}
                          className="px-1.5 py-0.5 rounded bg-rose-50 text-rose-700 border border-rose-200 font-mono text-[10px] font-semibold"
                        >
                          Δ{k}: {d > 0 ? `+${d.toFixed(2)}` : d.toFixed(2)}
                        </span>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div className="text-[10px] font-mono text-slate-400 border-t border-slate-200 pt-2">
              engine v{selectedAssign.explain.engine_version} • rules v{selectedAssign.explain.rule_config_version} • hash {selectedAssign.explain.snapshot_hash.slice(0, 16)}…
            </div>
          </>
        )}
      </Drawer>

      {/* Override Modal */}
      <Modal
        open={Boolean(overrideTarget)}
        onClose={() => setOverrideTarget(null)}
        title={t('command.overrideTitle')}
        subtitle={
          overrideTarget
            ? `Replacing ${overrideTarget.officer_label} on ${overrideTarget.tpl_name} (${overrideTarget.date}). Hard gates CANNOT be forced.`
            : ''
        }
        footer={
          <>
            <Button onClick={() => setOverrideTarget(null)}>{t('app.cancel')}</Button>
            <Button
              variant="primary"
              disabled={Boolean(chosenCand?.hard_gate_failed)}
              onClick={handleSubmitOverride}
            >
              {t('command.submitOverride')}
            </Button>
          </>
        }
      >
        <div className="space-y-3 text-xs">
          <div>
            <label className="font-semibold text-slate-700 block mb-1">Select Replacement Candidate</label>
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
                    onChange={() => {
                      setChosenCandId(c.personnel_id);
                      setOverrideError(null);
                    }}
                    className="mt-0.5"
                  />
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-bold text-navy-900">
                        {c.label} — {c.name} ({c.rank})
                      </span>
                      <span className="font-mono text-[11px] tabular-nums">
                        {c.eligible ? `Score ${c.score.toFixed(2)}` : 'BLOCKED'}
                      </span>
                    </div>
                    {c.hard_gate_failed && (
                      <div className="text-[11px] text-rose-700 font-semibold mt-0.5 flex items-center gap-1">
                        <ShieldX className="w-3 h-3 shrink-0" />
                        HARD GATE: {c.hard_gate_failed}
                      </div>
                    )}
                    {c.soft_rule_warning && (
                      <div className="text-[11px] text-amber-700 font-medium mt-0.5 flex items-center gap-1">
                        <AlertTriangle className="w-3 h-3 shrink-0" />
                        SOFT RULE: {c.soft_rule_warning}
                      </div>
                    )}
                  </div>
                </label>
              ))}
            </div>
          </div>

          {chosenCand?.soft_rule_warning && (
            <label className="flex items-center gap-2 p-2.5 bg-amber-50 border border-amber-300 rounded text-amber-900 font-medium">
              <input
                type="checkbox"
                checked={forceSoft}
                onChange={(e) => setForceSoft(e.target.checked)}
              />
              <span>{t('command.forceSoftRule')}</span>
            </label>
          )}

          <div>
            <label className="font-semibold text-slate-700 block mb-1">{t('command.reasonCode')}</label>
            <select
              value={reasonCode}
              onChange={(e) => setReasonCode(e.target.value)}
              className="w-full rounded border border-slate-300 px-2.5 py-1.5 bg-white"
            >
              {(ruleDraft?.reason_codes ?? ['OPERATIONAL', 'MEDICAL', 'ADMIN_ORDER']).map((rc) => (
                <option key={rc} value={rc}>
                  {rc}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="font-semibold text-slate-700 block mb-1">
              {t('command.reasonText', { min: ruleDraft?.override_reason_min_chars ?? 10 })}
            </label>
            <textarea
              rows={2}
              value={reasonText}
              onChange={(e) => setReasonText(e.target.value)}
              className="w-full rounded border border-slate-300 px-2.5 py-1.5"
              placeholder="Provide operational reason for this reassignment..."
            />
          </div>

          {overrideError && (
            <div
              className={`rounded-md p-2.5 border font-medium ${
                overrideError.hard
                  ? 'bg-rose-50 border-rose-300 text-rose-800'
                  : 'bg-amber-50 border-amber-300 text-amber-900'
              }`}
            >
              {overrideError.msg}
            </div>
          )}
        </div>
      </Modal>
    </div>
  );
};
