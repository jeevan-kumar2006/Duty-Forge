import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  Calendar,
  CheckCircle2,
  Play,
  RotateCcw,
  ShieldAlert,
  Sparkles,
  Users,
} from 'lucide-react';
import { api } from '../../api/client';
import type { Personnel } from '../../types/api';
import { Badge, Button, Card, StatTile } from '../../components/ui';
import { todayIst } from '../../utils/date';

interface SimMove {
  slot_id: string;
  tpl_code: string;
  date_iso: string;
  removed_officer_id: string;
  removed_label: string;
  replacement_officer_id: string | null;
  replacement_label: string | null;
  action: string;
  reason_plain: string;
  workload_su: number;
  hops: number;
}

interface SimStep {
  stage: string;
  title: string;
  detail: string;
  affected_officer_ids: string[];
  affected_slot_ids: string[];
  tone: 'info' | 'warning' | 'danger' | 'success';
}

interface WeeklyOffDay {
  date_iso: string;
  eligible_pool: number;
  mandatory_required: number;
  relief_capacity: number;
  granted_officer_ids: string[];
  granted_labels: string[];
  remaining_slack: number;
  safe: boolean;
  note: string;
}

interface WeeklyOffPlanData {
  ok: boolean;
  pattern: string;
  requested_count: number;
  granted_count: number;
  deferred_officer_ids: string[];
  escalated_reasons: string[];
  unsafe_blocked: boolean;
  summary: string;
  days: WeeklyOffDay[];
}

interface SimResultData {
  ok: boolean;
  scenario_label: string;
  preserved_assignments: number;
  changed_assignments: number;
  uncovered_slots: number;
  strength_before: Record<string, number>;
  strength_after: Record<string, number>;
  moves: SimMove[];
  timeline: SimStep[];
  recovery_options: string[];
  weekly_off_plan: WeeklyOffPlanData | null;
  elapsed_ms: number;
}

interface JudgesDemoSuite {
  demo_mode: boolean;
  resettable: boolean;
  setup: { pcs: number; mandatory_posts: number; daily_relief_capacity: number; baseline_covered: number };
  weekly_off_stagger: WeeklyOffPlanData;
  unexpected_leave: SimResultData;
  external_deployments: SimResultData;
  insufficient_replacements: SimResultData;
}

interface Props {
  stationId: number;
  rosterId?: number | null;
  onApplied?: () => void;
}

export const LiveRotationSimulator: React.FC<Props> = ({ stationId, rosterId, onApplied }) => {
  const [mode, setMode] = useState<'station' | 'demo'>('station');
  const [officers, setOfficers] = useState<Personnel[]>([]);
  const [selectedOfficer, setSelectedOfficer] = useState('');
  const [disruptionKind, setDisruptionKind] = useState<
    'LEAVE' | 'ABSENCE' | 'WEEKLY_OFF' | 'EMERGENCY' | 'OUT_OF_DISTRICT'
  >('LEAVE');
  const [startDate, setStartDate] = useState(() => todayIst());
  const [destination, setDestination] = useState('Bengaluru Escort');
  const [reason, setReason] = useState('Unexpected medical leave');
  const [running, setRunning] = useState(false);
  const [applying, setApplying] = useState(false);
  const [result, setResult] = useState<SimResultData | null>(null);
  const [weeklyOffOnly, setWeeklyOffOnly] = useState<WeeklyOffPlanData | null>(null);
  const [demoSuite, setDemoSuite] = useState<JudgesDemoSuite | null>(null);
  const [activeDemoTab, setActiveDemoTab] = useState<'wo' | 'leave' | 'ext' | 'insuff'>('wo');
  const [activeStepIdx, setActiveStepIdx] = useState(0);
  const [msg, setMsg] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);

  useEffect(() => {
    api
      .getPersonnel(stationId)
      .then((list) => {
        const regular = list.filter((p) => !p.is_auxiliary && p.active);
        setOfficers(regular);
        if (regular.length > 0 && !selectedOfficer) {
          const pc = regular.find((p) => p.rank === 'PC') ?? regular[0];
          setSelectedOfficer(pc.id);
        }
      })
      .catch(() => setOfficers([]));
  }, [stationId, selectedOfficer]);

  // Animate the 5-step operational timeline when a new simulation result arrives
  const activeSim: SimResultData | null =
    mode === 'station'
      ? result
      : demoSuite
        ? activeDemoTab === 'leave'
          ? demoSuite.unexpected_leave
          : activeDemoTab === 'ext'
            ? demoSuite.external_deployments
            : activeDemoTab === 'insuff'
              ? demoSuite.insufficient_replacements
              : null
        : null;

  useEffect(() => {
    if (!activeSim || activeSim.timeline.length === 0) return;
    setActiveStepIdx(0);
    let step = 0;
    const timer = window.setInterval(() => {
      step += 1;
      if (step >= activeSim.timeline.length) {
        window.clearInterval(timer);
      } else {
        setActiveStepIdx(step);
      }
    }, 650);
    return () => window.clearInterval(timer);
  }, [activeSim]);

  const handleRunStationSim = async () => {
    setRunning(true);
    setMsg(null);
    setWeeklyOffOnly(null);
    try {
      if (disruptionKind === 'WEEKLY_OFF') {
        const pcs = officers.filter((p) => p.rank === 'PC').slice(0, 5).map((p) => p.id);
        const wo = await api.planWeeklyOffs({
          station_id: stationId,
          start_date: startDate,
          days: 7,
          officer_ids: pcs,
          target_rank: 'PC',
        });
        setWeeklyOffOnly(wo);
        setResult(null);
      } else {
        const res = await api.runLiveSimulator({
          station_id: stationId,
          start_date: startDate,
          days: 7,
          scenario_label: `${disruptionKind.replace('_', ' ')} Simulation`,
          disruptions: [
            {
              kind: disruptionKind,
              officer_id: selectedOfficer,
              start_date: startDate,
              end_date: startDate,
              destination: disruptionKind === 'OUT_OF_DISTRICT' ? destination : '',
              reason,
              travel_hours: disruptionKind === 'OUT_OF_DISTRICT' ? 2 : 0,
              recovery_hours: disruptionKind === 'OUT_OF_DISTRICT' ? 12 : 0,
            },
          ],
        });
        setResult(res);
      }
    } catch (err) {
      setMsg({ kind: 'err', text: err instanceof Error ? err.message : 'Simulation failed.' });
    } finally {
      setRunning(false);
    }
  };

  const handleRunDemoSuite = async () => {
    setMode('demo');
    setRunning(true);
    setMsg(null);
    try {
      const suite = await api.runJudgesDemoScenario();
      setDemoSuite(suite);
      setActiveDemoTab('wo');
    } catch (err) {
      setMsg({ kind: 'err', text: err instanceof Error ? err.message : 'Unable to launch acceptance demo.' });
    } finally {
      setRunning(false);
    }
  };

  const handleApplyRecovery = async () => {
    if (!result) return;
    const validMoves = result.moves.filter((m) => m.replacement_officer_id);
    if (validMoves.length === 0) return;
    setApplying(true);
    setMsg(null);
    try {
      const res = await api.applySimulatedRecovery({
        station_id: stationId,
        roster_id: rosterId ?? undefined,
        moves: validMoves.map((m) => ({
          slot_key: m.slot_id,
          removed_officer_id: m.removed_officer_id,
          replacement_officer_id: m.replacement_officer_id!,
          reason: m.reason_plain,
        })),
        note: `SHO approved recovery: ${result.scenario_label}`,
      });
      setMsg({
        kind: 'ok',
        text: `Applied ${res.applied_moves} minimal recovery move(s) to Roster v${res.version}. Unaffected duties preserved.`,
      });
      window.dispatchEvent(new Event('df:refresh'));
      onApplied?.();
    } catch (err) {
      setMsg({ kind: 'err', text: err instanceof Error ? err.message : 'Unable to apply recovery.' });
    } finally {
      setApplying(false);
    }
  };

  const activeWo: WeeklyOffPlanData | null =
    mode === 'station' ? weeklyOffOnly : activeDemoTab === 'wo' ? (demoSuite?.weekly_off_stagger ?? null) : null;

  return (
    <div className="space-y-4">
      {/* Top Mode Switcher */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-navy-200 bg-navy-50/60 px-4 py-3">
        <div>
          <div className="text-sm font-bold text-navy-950 flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-brass-600" />
            Live Rotation Simulator (Operational Digital Twin)
          </div>
          <p className="text-xs text-slate-600 mt-0.5">
            Test leave, absence, staggered weekly offs, or external deployment on the real engine without touching live records.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            variant={mode === 'station' ? 'primary' : 'secondary'}
            onClick={() => setMode('station')}
          >
            Live Station Twin
          </Button>
          <Button
            size="sm"
            variant={mode === 'demo' ? 'primary' : 'secondary'}
            onClick={() => void handleRunDemoSuite()}
            disabled={running}
          >
            <Sparkles className="w-3.5 h-3.5" />
            90-Sec Judges Demo (7 PCs / 5 Posts)
          </Button>
        </div>
      </div>

      {msg && (
        <div
          role="status"
          className={`rounded-lg border px-4 py-2.5 text-xs font-medium flex items-center gap-2 ${
            msg.kind === 'ok'
              ? 'bg-emerald-50 border-emerald-300 text-emerald-900'
              : 'bg-rose-50 border-rose-300 text-rose-900'
          }`}
        >
          {msg.kind === 'ok' ? <CheckCircle2 className="w-4 h-4 shrink-0" /> : <AlertTriangle className="w-4 h-4 shrink-0" />}
          {msg.text}
        </div>
      )}

      {/* Mode A: Live Station Twin Controls */}
      {mode === 'station' && (
        <Card title="Configure Disruption Scenario" subtitle="Zero database changes until you explicitly click Approve & Apply.">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Disruption Type</label>
              <select
                value={disruptionKind}
                onChange={(e) => setDisruptionKind(e.target.value as typeof disruptionKind)}
                className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-2"
              >
                <option value="LEAVE">Unexpected Leave</option>
                <option value="ABSENCE">Sudden Absence</option>
                <option value="WEEKLY_OFF">5× Weekly Off Stagger (Capacity Plan)</option>
                <option value="EMERGENCY">Emergency Reinforcement Pull</option>
                <option value="OUT_OF_DISTRICT">Out-of-District Deployment</option>
              </select>
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Target Date</label>
              <input
                type="date"
                value={startDate}
                onChange={(e) => setStartDate(e.target.value)}
                className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-2 tabular-nums"
              />
            </div>
            {disruptionKind !== 'WEEKLY_OFF' && (
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Affected Officer</label>
                <select
                  value={selectedOfficer}
                  onChange={(e) => setSelectedOfficer(e.target.value)}
                  className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-2"
                >
                  {officers.map((o) => (
                    <option key={o.id} value={o.id}>
                      {o.label} — {o.name_en} ({o.rank})
                    </option>
                  ))}
                </select>
              </div>
            )}
            <div>
              <label className="block font-semibold text-slate-700 mb-1">
                {disruptionKind === 'OUT_OF_DISTRICT' ? 'Destination' : 'Operational Note'}
              </label>
              <input
                type="text"
                value={disruptionKind === 'OUT_OF_DISTRICT' ? destination : reason}
                onChange={(e) =>
                  disruptionKind === 'OUT_OF_DISTRICT'
                    ? setDestination(e.target.value)
                    : setReason(e.target.value)
                }
                className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-2"
              />
            </div>
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <Button variant="primary" size="sm" disabled={running} onClick={() => void handleRunStationSim()}>
              <Play className="w-3.5 h-3.5" />
              {running ? 'Simulating…' : 'Simulate Disruption'}
            </Button>
            {(result || weeklyOffOnly) && (
              <Button
                variant="secondary"
                size="sm"
                onClick={() => {
                  setResult(null);
                  setWeeklyOffOnly(null);
                  setMsg(null);
                }}
              >
                <RotateCcw className="w-3.5 h-3.5" />
                Reset Scenario
              </Button>
            )}
          </div>
        </Card>
      )}

      {/* Mode B: 90-Second Resettable Judges Demo */}
      {mode === 'demo' && demoSuite && (
        <Card
          title="Labelled Demo Mode — Real Engine Acceptance Suite"
          subtitle={`Setup: ${demoSuite.setup.pcs} PCs covering ${demoSuite.setup.mandatory_posts} mandatory posts (${demoSuite.setup.daily_relief_capacity} reserves/day). Zero live records altered.`}
          actions={
            <Button size="sm" variant="secondary" onClick={() => void handleRunDemoSuite()}>
              <RotateCcw className="w-3.5 h-3.5" />
              Reset Demo
            </Button>
          }
        >
          <div className="flex flex-wrap gap-2">
            <Button
              size="sm"
              variant={activeDemoTab === 'wo' ? 'primary' : 'secondary'}
              onClick={() => setActiveDemoTab('wo')}
            >
              1. 5 Weekly Offs → {demoSuite.weekly_off_stagger.pattern}
            </Button>
            <Button
              size="sm"
              variant={activeDemoTab === 'leave' ? 'primary' : 'secondary'}
              onClick={() => setActiveDemoTab('leave')}
            >
              2. Unexpected Leave (Auto-Recover)
            </Button>
            <Button
              size="sm"
              variant={activeDemoTab === 'ext' ? 'primary' : 'secondary'}
              onClick={() => setActiveDemoTab('ext')}
            >
              3. Overlapping External (2 PCs Out)
            </Button>
            <Button
              size="sm"
              variant={activeDemoTab === 'insuff' ? 'primary' : 'secondary'}
              onClick={() => setActiveDemoTab('insuff')}
            >
              4. Insufficient Pool (Honest Escalation)
            </Button>
          </div>
        </Card>
      )}

      {/* Capacity-Aware Weekly Off Stagger View (2+2+1) */}
      {activeWo && (
        <Card
          title={`Capacity-Aware Weekly Off Plan — Pattern: ${activeWo.pattern}`}
          subtitle={activeWo.summary}
        >
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-4">
            <StatTile label="Requests" value={activeWo.requested_count} tone="navy" />
            <StatTile label="Safely Staggered" value={activeWo.granted_count} tone="success" />
            <StatTile label="Stagger Pattern" value={activeWo.pattern} tone="navy" />
            <StatTile
              label="Escalated / Deferred"
              value={activeWo.deferred_officer_ids.length}
              tone={activeWo.deferred_officer_ids.length > 0 ? 'warning' : 'success'}
            />
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5 text-xs">
            {activeWo.days.map((d) => (
              <div
                key={d.date_iso}
                className={`rounded-lg border p-3 ${
                  d.granted_officer_ids.length > 0
                    ? 'border-emerald-300 bg-emerald-50/50'
                    : d.safe
                      ? 'border-slate-200 bg-slate-50/60'
                      : 'border-rose-300 bg-rose-50/60'
                }`}
              >
                <div className="flex items-center justify-between gap-1 font-bold text-navy-900">
                  <span className="inline-flex items-center gap-1 tabular-nums">
                    <Calendar className="w-3.5 h-3.5 text-navy-700" />
                    {d.date_iso}
                  </span>
                  <Badge tone={d.granted_officer_ids.length > 0 ? 'success' : 'neutral'}>
                    {d.granted_officer_ids.length} off
                  </Badge>
                </div>
                <div className="text-[11px] text-slate-600 mt-1 tabular-nums">
                  Pool {d.eligible_pool} · Mandatory {d.mandatory_required} · Relief cap {d.relief_capacity}
                </div>
                {d.granted_labels.length > 0 ? (
                  <ul className="mt-2 space-y-1">
                    {d.granted_labels.map((lbl) => (
                      <li key={lbl} className="font-semibold text-emerald-900">
                        • {lbl}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="mt-2 text-[11px] text-slate-500">{d.note}</p>
                )}
              </div>
            ))}
          </div>
          {activeWo.escalated_reasons.length > 0 && (
            <div className="mt-3 rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950 space-y-1">
              {activeWo.escalated_reasons.map((r, i) => (
                <div key={i} className="flex items-center gap-1.5">
                  <ShieldAlert className="w-4 h-4 shrink-0 text-amber-700" />
                  <span>{r}</span>
                </div>
              ))}
            </div>
          )}
        </Card>
      )}

      {/* Animated 5-Stage Disruption Timeline & Minimal Recovery Chain */}
      {activeSim && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            <StatTile
              label="Available Strength"
              value={`${activeSim.strength_before.available ?? 0} → ${activeSim.strength_after.available ?? 0}`}
              hint={`Regular staff: ${activeSim.strength_before.total_regular ?? 0}`}
              tone="navy"
            />
            <StatTile
              label="Preserved Duties"
              value={activeSim.preserved_assignments}
              hint="Untouched — never regenerated"
              tone="success"
            />
            <StatTile
              label="Minimal Changes"
              value={activeSim.changed_assignments}
              hint={`Solved in ${activeSim.elapsed_ms} ms`}
            />
            <StatTile
              label="Uncovered / Escalated"
              value={activeSim.uncovered_slots}
              hint={activeSim.ok ? 'Full coverage restored' : 'Honest escalation required'}
              tone={activeSim.uncovered_slots > 0 ? 'danger' : 'success'}
            />
          </div>

          {/* Interactive Animated Timeline */}
          <Card title={activeSim.scenario_label} subtitle="Click any stage to inspect the operational transition.">
            <div className="grid grid-cols-1 md:grid-cols-5 gap-2">
              {activeSim.timeline.map((step, idx) => {
                const active = idx <= activeStepIdx;
                const current = idx === activeStepIdx;
                return (
                  <button
                    key={step.stage}
                    type="button"
                    onClick={() => setActiveStepIdx(idx)}
                    className={`text-left rounded-lg border p-3 transition-all text-xs ${
                      current
                        ? 'border-navy-700 bg-navy-50 ring-2 ring-navy-200'
                        : active
                          ? 'border-slate-300 bg-white'
                          : 'border-slate-200 bg-slate-50 opacity-50'
                    }`}
                  >
                    <div className="font-bold text-navy-900">{step.title}</div>
                    <p className="text-[11px] text-slate-600 mt-1 leading-snug">{step.detail}</p>
                  </button>
                );
              })}
            </div>
          </Card>

          {/* Affected Officers Only — Replacement Chain */}
          <Card
            title="Affected Posts & Minimal Replacement Chain"
            subtitle="Only impacted officers are highlighted. Every assignment states who, where, when, and why."
            actions={
              mode === 'station' && activeSim.changed_assignments > 0 ? (
                <Button size="sm" variant="primary" disabled={applying} onClick={() => void handleApplyRecovery()}>
                  <CheckCircle2 className="w-3.5 h-3.5" />
                  {applying ? 'Applying…' : 'Approve & Apply Recovery'}
                </Button>
              ) : undefined
            }
          >
            {activeSim.moves.length === 0 ? (
              <div className="py-6 text-center text-xs text-slate-500">
                No scheduled posts were disrupted on this date — all duties remain intact.
              </div>
            ) : (
              <div className="space-y-2.5">
                {activeSim.moves.map((m, idx) => (
                  <div
                    key={`${m.slot_id}-${idx}`}
                    className={`rounded-lg border p-3 flex flex-wrap items-center justify-between gap-3 text-xs ${
                      m.replacement_officer_id
                        ? 'border-emerald-200 bg-emerald-50/40'
                        : 'border-rose-300 bg-rose-50/60'
                    }`}
                  >
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-2 font-bold text-navy-950">
                        <Badge tone="navy">{m.tpl_code}</Badge>
                        <span className="tabular-nums text-slate-600">{m.date_iso}</span>
                        <span className="text-rose-800 line-through">{m.removed_label}</span>
                        <ArrowRight className="w-3.5 h-3.5 text-slate-400" />
                        {m.replacement_label ? (
                          <span className="text-emerald-900 inline-flex items-center gap-1">
                            <Users className="w-3.5 h-3.5" />
                            {m.replacement_label}
                          </span>
                        ) : (
                          <Badge tone="danger">UNCOVERED — ESCALATE</Badge>
                        )}
                      </div>
                      <p className="text-slate-700">{m.reason_plain}</p>
                    </div>
                    <Badge tone={m.replacement_officer_id ? 'success' : 'danger'}>
                      {m.replacement_officer_id ? `Workload ${m.workload_su} pts` : 'Action Needed'}
                    </Badge>
                  </div>
                ))}
              </div>
            )}

            {activeSim.recovery_options.length > 0 && (
              <div className="mt-3 pt-3 border-t border-slate-100 text-xs text-slate-700 space-y-1">
                <div className="font-bold text-navy-900">Recommended Next Step</div>
                {activeSim.recovery_options.map((opt, i) => (
                  <div key={i}>• {opt}</div>
                ))}
              </div>
            )}
          </Card>
        </div>
      )}
    </div>
  );
};
