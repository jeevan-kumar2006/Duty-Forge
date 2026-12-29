import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Lock,
  MapPin,
  Radio,
  RefreshCw,
  Send,
  ShieldCheck,
  Trash2,
} from 'lucide-react';
import { api } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import { summaryToPreviewSeed } from '../../context/EntityInspectorContext';
import { useI18n } from '../../i18n';
import type {
  DistrictStationSummary,
  HarvestPlan,
  SpecialDeploymentEvent,
} from '../../types/api';
import { Badge, Button, Card } from '../../components/ui';
import { PersonnelLink, StationLink } from '../../components/EntityPreview';
import { todayIst } from '../../utils/date';

interface SpecialDeploymentPanelProps {
  stations: DistrictStationSummary[];
}

function toIsoWithOffset(localDateTime: string): string {
  if (!localDateTime) return new Date().toISOString();
  const d = new Date(localDateTime);
  return Number.isNaN(d.getTime()) ? new Date().toISOString() : d.toISOString();
}

function toLocalInput(iso: string): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 16);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export const SpecialDeploymentPanel: React.FC<SpecialDeploymentPanelProps> = ({ stations }) => {
  const { user, offlineDemo } = useAuth();
  const { lang } = useI18n();
  const kn = lang === 'kn';
  const canMutate = ['SP', 'DYSP', 'SYSADMIN'].includes(user?.role ?? '') && !offlineDemo;

  const [form, setForm] = useState(() => {
    const day = todayIst();
    return {
      name: 'Town Hall VIP Special Deployment',
      location: 'Town Hall, Shivamogga',
      start: `${day}T10:00`,
      end: `${day}T16:00`,
      transit_hours: 2,
      pc: 6,
      hc: 2,
      asi: 0,
    };
  });

  const [selectedStationIds, setSelectedStationIds] = useState<number[]>([]);
  const [plan, setPlan] = useState<HarvestPlan | null>(null);
  const [events, setEvents] = useState<SpecialDeploymentEvent[]>([]);
  const [simulating, setSimulating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [busyEventId, setBusyEventId] = useState<number | null>(null);
  const [lastSynced, setLastSynced] = useState<string>('');
  const [toast, setToast] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);

  const hasSimulatedRef = useRef(false);
  const formRef = useRef(form);
  const selectedIdsRef = useRef(selectedStationIds);
  formRef.current = form;
  selectedIdsRef.current = selectedStationIds;

  const flash = useCallback((kind: 'ok' | 'err', text: string) => {
    setToast({ kind, text });
    window.setTimeout(() => {
      setToast((prev) => (prev?.text === text ? null : prev));
    }, 4500);
  }, []);

  const buildQuota = (f: typeof form) => {
    const q: Record<string, number> = {};
    if (f.pc > 0) q.PC = f.pc;
    if (f.hc > 0) q.HC = f.hc;
    if (f.asi > 0) q.ASI = f.asi;
    return q;
  };

  const runPreview = useCallback(async (overrideForm?: typeof form, quiet = false) => {
    const f = overrideForm ?? formRef.current;
    const quota = buildQuota(f);
    if (Object.keys(quota).length === 0) {
      if (!quiet) flash('err', 'Specify at least 1 PC, HC, or ASI in the deployment quota.');
      return;
    }
    if (!quiet) setSimulating(true);
    try {
      const res = await api.simulateHarvest({
        name: f.name.trim() || 'Special Deployment',
        during_start: toIsoWithOffset(f.start),
        during_end: toIsoWithOffset(f.end),
        transit_hours: f.transit_hours,
        quota,
        station_ids: selectedIdsRef.current.length > 0 ? selectedIdsRef.current : undefined,
      });
      setPlan(res);
      hasSimulatedRef.current = true;
      setLastSynced(new Date().toLocaleTimeString());
    } catch (err) {
      if (!quiet) {
        flash('err', err instanceof Error ? err.message : 'Unable to preview deployment allocation.');
      }
    } finally {
      if (!quiet) setSimulating(false);
    }
  }, [flash]);

  const loadEvents = useCallback(async () => {
    try {
      const rows = await api.listSpecialDeployments();
      setEvents(rows);
      setLastSynced(new Date().toLocaleTimeString());
    } catch (err) {
      flash('err', err instanceof Error ? err.message : 'Unable to load active deployments.');
    }
  }, [flash]);

  useEffect(() => {
    void loadEvents();
  }, [loadEvents]);

  // Real-time SSE sync: listen for df:refresh emitted by useSSE
  useEffect(() => {
    let debounce: number | undefined;
    const onRefresh = () => {
      if (debounce) window.clearTimeout(debounce);
      debounce = window.setTimeout(() => {
        void loadEvents();
        if (hasSimulatedRef.current) {
          void runPreview(undefined, true);
        }
      }, 250);
    };
    window.addEventListener('df:refresh', onRefresh);
    return () => {
      if (debounce) window.clearTimeout(debounce);
      window.removeEventListener('df:refresh', onRefresh);
    };
  }, [loadEvents, runPreview]);

  const handleSave = async (andCommit: boolean) => {
    if (!canMutate) return;
    const quota = buildQuota(form);
    if (!form.name.trim() || !form.location.trim()) {
      flash('err', 'Event name and location are required.');
      return;
    }
    if (Object.keys(quota).length === 0) {
      flash('err', 'Enter a positive quota for PC, HC, or ASI.');
      return;
    }
    setSaving(true);
    try {
      const payload = {
        name: form.name.trim(),
        location: form.location.trim(),
        during_start: toIsoWithOffset(form.start),
        during_end: toIsoWithOffset(form.end),
        transit_hours: form.transit_hours,
        quota,
      };
      const created = await api.createSpecialDeployment(payload);
      if (andCommit) {
        const committed = await api.commitSpecialDeployment(created.id, payload);
        setPlan(committed);
        hasSimulatedRef.current = true;
        flash('ok', `Deployment "${created.name}" committed and officers notified in real time.`);
      } else {
        flash('ok', `Deployment plan "${created.name}" saved.`);
      }
      await loadEvents();
      window.dispatchEvent(new Event('df:refresh'));
    } catch (err) {
      flash('err', err instanceof Error ? err.message : 'Unable to save special deployment.');
    } finally {
      setSaving(false);
    }
  };

  const handleCommitExisting = async (ev: SpecialDeploymentEvent) => {
    if (!canMutate) return;
    setBusyEventId(ev.id);
    try {
      const committed = await api.commitSpecialDeployment(ev.id, {
        name: ev.name,
        during_start: ev.during_start,
        during_end: ev.during_end,
        transit_hours: ev.transit_hours,
        quota: ev.quota,
      });
      setPlan(committed);
      hasSimulatedRef.current = true;
      flash('ok', `Committed "${ev.name}" — notifications sent to drawn officers.`);
      await loadEvents();
      window.dispatchEvent(new Event('df:refresh'));
    } catch (err) {
      flash('err', err instanceof Error ? err.message : 'Unable to commit deployment.');
    } finally {
      setBusyEventId(null);
    }
  };

  const handleDeleteExisting = async (ev: SpecialDeploymentEvent) => {
    if (!canMutate) return;
    setBusyEventId(ev.id);
    try {
      await api.deleteSpecialDeployment(ev.id);
      flash('ok', `Removed deployment "${ev.name}".`);
      await loadEvents();
      window.dispatchEvent(new Event('df:refresh'));
    } catch (err) {
      flash('err', err instanceof Error ? err.message : 'Unable to delete deployment.');
    } finally {
      setBusyEventId(null);
    }
  };

  const handleLoadIntoPreview = (ev: SpecialDeploymentEvent) => {
    const nextForm = {
      name: ev.name,
      location: ev.location,
      start: toLocalInput(ev.during_start),
      end: toLocalInput(ev.during_end),
      transit_hours: ev.transit_hours,
      pc: Number(ev.quota.PC ?? 0),
      hc: Number(ev.quota.HC ?? 0),
      asi: Number(ev.quota.ASI ?? 0),
    };
    setForm(nextForm);
    void runPreview(nextForm);
  };

  const toggleStationFilter = (id: number) => {
    setSelectedStationIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id],
    );
  };

  return (
    <div className="space-y-4">
      {/* Live Status Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-4 py-2.5 text-xs">
        <div className="flex items-center gap-2">
          <Badge tone={offlineDemo ? 'warning' : 'success'}>
            <Radio className="w-3 h-3" />
            {offlineDemo ? 'Offline Demo' : 'Live Sync'}
          </Badge>
          <span className="text-slate-600">
            {kn
              ? 'ರಜೆ, ರೋಸ್ಟರ್ ಅಥವಾ ತುರ್ತು ಬದಲಾವಣೆಗಳಾದಾಗ ತಕ್ಷಣವೇ ನವೀಕರಿಸುತ್ತದೆ.'
              : 'Updates automatically whenever leave, rosters, or emergencies change.'}
          </span>
        </div>
        <div className="flex items-center gap-3">
          {lastSynced && <span className="text-slate-500 tabular-nums">Synced {lastSynced}</span>}
          <Button
            size="sm"
            variant="secondary"
            onClick={() => {
              void loadEvents();
              if (hasSimulatedRef.current) void runPreview();
            }}
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh
          </Button>
        </div>
      </div>

      {toast && (
        <div
          role={toast.kind === 'err' ? 'alert' : 'status'}
          className={`rounded-lg px-4 py-2 text-xs font-medium flex items-center gap-2 border ${
            toast.kind === 'ok'
              ? 'bg-emerald-50 border-emerald-300 text-emerald-900'
              : 'bg-rose-50 border-rose-300 text-rose-900'
          }`}
        >
          {toast.kind === 'ok' ? (
            <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
          ) : (
            <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0" />
          )}
          {toast.text}
        </div>
      )}

      {/* Planner Form */}
      <Card
        title={
          <span className="inline-flex items-center gap-2">
            <ShieldCheck className="w-4 h-4 text-navy-800" />
            {kn ? 'ವಿಶೇಷ ನಿಯೋಜನೆ ಯೋಜಕ' : 'Special Deployment Planner'}
          </span>
        }
        subtitle={
          kn
            ? 'ಕನಿಷ್ಠ ಠಾಣಾ ಭದ್ರತೆ (SHO + Sentry + ERSS) ಕಾಯ್ದುಕೊಂಡು ಹೆಚ್ಚುವರಿ ಸಿಬ್ಬಂದಿಯನ್ನು ನೈಜ ಸಮಯದಲ್ಲಿ ನಿಯೋಜಿಸಿ.'
            : 'Pull extra staff from stations while keeping minimum station security (SHO + Sentry + ERSS) protected.'
        }
      >
        <div className="space-y-3 text-xs">
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3">
            <div className="lg:col-span-2">
              <label htmlFor="sd-name" className="font-semibold text-slate-700 block mb-1">
                Event Name
              </label>
              <input
                id="sd-name"
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                className="w-full rounded-md border border-slate-300 px-2.5 py-2"
                placeholder="e.g., Town Hall VIP Security"
              />
            </div>
            <div className="lg:col-span-2">
              <label htmlFor="sd-location" className="font-semibold text-slate-700 block mb-1">
                Location
              </label>
              <input
                id="sd-location"
                value={form.location}
                onChange={(e) => setForm({ ...form, location: e.target.value })}
                className="w-full rounded-md border border-slate-300 px-2.5 py-2"
                placeholder="e.g., Nehru Stadium, Shivamogga"
              />
            </div>
            <div>
              <label htmlFor="sd-start" className="font-semibold text-slate-700 block mb-1">
                Start
              </label>
              <input
                id="sd-start"
                type="datetime-local"
                value={form.start}
                onChange={(e) => setForm({ ...form, start: e.target.value })}
                className="w-full rounded-md border border-slate-300 px-2.5 py-2 tabular-nums"
              />
            </div>
            <div>
              <label htmlFor="sd-end" className="font-semibold text-slate-700 block mb-1">
                End
              </label>
              <input
                id="sd-end"
                type="datetime-local"
                value={form.end}
                onChange={(e) => setForm({ ...form, end: e.target.value })}
                className="w-full rounded-md border border-slate-300 px-2.5 py-2 tabular-nums"
              />
            </div>
            <div>
              <label htmlFor="sd-transit" className="font-semibold text-slate-700 block mb-1">
                Travel Time (hrs)
              </label>
              <input
                id="sd-transit"
                type="number"
                min={0}
                max={24}
                value={form.transit_hours}
                onChange={(e) => setForm({ ...form, transit_hours: Math.max(0, Number(e.target.value)) })}
                className="w-full rounded-md border border-slate-300 px-2.5 py-2 tabular-nums"
              />
            </div>
            <div className="grid grid-cols-3 gap-2">
              <div>
                <label htmlFor="sd-pc" className="font-semibold text-slate-700 block mb-1">
                  PC
                </label>
                <input
                  id="sd-pc"
                  type="number"
                  min={0}
                  value={form.pc}
                  onChange={(e) => setForm({ ...form, pc: Math.max(0, Number(e.target.value)) })}
                  className="w-full rounded-md border border-slate-300 px-2 py-2 tabular-nums"
                />
              </div>
              <div>
                <label htmlFor="sd-hc" className="font-semibold text-slate-700 block mb-1">
                  HC
                </label>
                <input
                  id="sd-hc"
                  type="number"
                  min={0}
                  value={form.hc}
                  onChange={(e) => setForm({ ...form, hc: Math.max(0, Number(e.target.value)) })}
                  className="w-full rounded-md border border-slate-300 px-2 py-2 tabular-nums"
                />
              </div>
              <div>
                <label htmlFor="sd-asi" className="font-semibold text-slate-700 block mb-1">
                  ASI
                </label>
                <input
                  id="sd-asi"
                  type="number"
                  min={0}
                  value={form.asi}
                  onChange={(e) => setForm({ ...form, asi: Math.max(0, Number(e.target.value)) })}
                  className="w-full rounded-md border border-slate-300 px-2 py-2 tabular-nums"
                />
              </div>
            </div>
          </div>

          {stations.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 pt-1">
              <span className="text-slate-600 font-semibold">Pull Staff From:</span>
              <button
                type="button"
                onClick={() => setSelectedStationIds([])}
                className={`px-2 py-1 rounded border text-[11px] font-medium ${
                  selectedStationIds.length === 0
                    ? 'bg-navy-900 text-white border-navy-900'
                    : 'bg-white text-slate-700 border-slate-300 hover:bg-slate-50'
                }`}
              >
                All ({stations.length})
              </button>
              {stations.map((st) => {
                const active = selectedStationIds.includes(st.station_id);
                return (
                  <button
                    key={st.station_id}
                    type="button"
                    onClick={() => toggleStationFilter(st.station_id)}
                    className={`px-2 py-1 rounded border text-[11px] font-medium ${
                      active
                        ? 'bg-navy-900 text-white border-navy-900'
                        : 'bg-white text-slate-700 border-slate-300 hover:bg-slate-50'
                    }`}
                  >
                    {st.name_en}
                  </button>
                );
              })}
            </div>
          )}

          <div className="flex flex-wrap items-center justify-end gap-2 pt-2 border-t border-slate-100">
            <Button
              type="button"
              variant="secondary"
              disabled={simulating || saving}
              onClick={() => void runPreview()}
            >
              <RefreshCw className={`w-3.5 h-3.5 ${simulating ? 'animate-spin' : ''}`} />
              {simulating ? 'Checking…' : 'Check Available Staff'}
            </Button>
            {canMutate && (
              <>
                <Button
                  type="button"
                  variant="secondary"
                  disabled={saving || simulating}
                  onClick={() => void handleSave(false)}
                >
                  Save Plan
                </Button>
                <Button
                  type="button"
                  variant="primary"
                  disabled={saving || simulating}
                  onClick={() => void handleSave(true)}
                >
                  <Send className="w-3.5 h-3.5" />
                  {saving ? 'Deploying…' : 'Save & Deploy'}
                </Button>
              </>
            )}
          </div>
        </div>
      </Card>

      {/* Live Preview Results */}
      {plan && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3 bg-emerald-50 border border-emerald-200 rounded-lg px-4 py-2.5 text-xs">
            <div className="flex items-center gap-2 font-semibold text-emerald-900">
              <Lock className="w-4 h-4 text-emerald-700 shrink-0" />
              <span>
                {plan.all_skeletons_locked
                  ? 'Minimum Station Staff Protected (SHO + Sentry + ERSS)'
                  : 'Low Staff Warning — Check Station Balance'}{' '}
                · Selected:{' '}
                {Object.entries(plan.quota ?? {})
                  .map(([k, q]) => `${plan.drawn_total?.[k] ?? 0}/${q} ${k}`)
                  .join(', ') || '0'}
              </span>
            </div>
            <Badge tone="neutral">{Number(plan.latency_ms ?? 0).toFixed(1)} ms</Badge>
          </div>

          {(plan.unmet ?? []).length > 0 && (
            <div className="bg-amber-50 border border-amber-300 rounded-lg p-3 text-xs text-amber-900 flex items-start gap-2">
              <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
              <div>
                <strong>Short of Required Staff:</strong>{' '}
                {(plan.unmet ?? []).map((u) => `${u.count} ${u.rank} — ${u.reason}`).join(' | ')}
              </div>
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {(plan.stations ?? []).map((st) => {
              const summary = stations.find((s) => s.station_id === st.station_id);
              const drawnList = st.drawn ?? [];
              return (
                <Card
                  key={st.station_id}
                  title={
                    <StationLink
                      stationId={st.station_id}
                      seed={
                        summary
                          ? summaryToPreviewSeed(summary)
                          : { station_id: st.station_id, name_en: st.station_name }
                      }
                      label={st.station_name}
                      className="font-semibold text-navy-900"
                    />
                  }
                  actions={
                    <Badge tone={st.skeleton_locked ? 'success' : 'danger'}>
                      <Lock className="w-2.5 h-2.5" />
                      {st.skeleton_locked ? 'Minimum Safe' : 'Low Staff'}
                    </Badge>
                  }
                >
                  <div className="grid grid-cols-4 gap-1.5 text-center text-xs mb-3 tabular-nums">
                    <div className="bg-slate-50 rounded p-1.5 border border-slate-200">
                      <div className="text-[10px] text-slate-500">Available</div>
                      <div className="font-bold text-navy-900">{st.free_before ?? st.actual}</div>
                    </div>
                    <div className="bg-slate-50 rounded p-1.5 border border-slate-200">
                      <div className="text-[10px] text-slate-500">Min Needed</div>
                      <div className="font-bold text-navy-900">{st.skeleton_required}</div>
                    </div>
                    <div className="bg-slate-50 rounded p-1.5 border border-slate-200">
                      <div className="text-[10px] text-slate-500">Selected</div>
                      <div className="font-bold text-emerald-700">{drawnList.length}</div>
                    </div>
                    <div className="bg-slate-50 rounded p-1.5 border border-slate-200">
                      <div className="text-[10px] text-slate-500">Left Over</div>
                      <div className="font-bold text-navy-900">{st.post_harvest_slack}</div>
                    </div>
                  </div>
                  {drawnList.length === 0 ? (
                    <div className="text-xs text-slate-500 italic">
                      0 selected — kept at station to maintain minimum coverage.
                    </div>
                  ) : (
                    <div className="flex flex-wrap gap-1.5">
                      {drawnList.map((o) => (
                        <span
                          key={o.personnel_id}
                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-navy-50 border border-navy-200 text-[11px] font-mono text-navy-900"
                        >
                          <PersonnelLink
                            personnelId={o.personnel_id}
                            seed={{
                              id: o.personnel_id,
                              label: o.label,
                              name_en: o.name_en,
                              rank: o.rank,
                              su_28d: o.su_28d,
                              station_id: st.station_id,
                            }}
                            label={o.label}
                            className="font-mono font-semibold text-navy-900"
                          />
                          <span className="text-slate-500">({Number(o.su_28d ?? 0).toFixed(1)} load)</span>
                        </span>
                      ))}
                    </div>
                  )}
                </Card>
              );
            })}
          </div>
        </div>
      )}

      {/* Active Persisted Special Deployments */}
      <Card
        title={kn ? 'ಸಕ್ರಿಯ ವಿಶೇಷ ನಿಯೋಜನೆಗಳು' : `Scheduled Special Deployments (${events.length})`}
        subtitle="Saved and deployed teams updated live across command screens."
      >
        {events.length === 0 ? (
          <div className="py-6 text-center text-xs text-slate-500">
            No special deployments scheduled yet. Check available staff above and click <strong>Save Plan</strong> or <strong>Save &amp; Deploy</strong>.
          </div>
        ) : (
          <div className="space-y-2.5 text-xs">
            {events.map((ev) => {
              const officers = ev.drawn_officers ?? [];
              const quotaEntries = Object.entries(ev.quota ?? {});
              return (
              <div
                key={ev.id}
                className="rounded-lg border border-slate-200 p-3 flex flex-col gap-2 bg-white hover:bg-slate-50/60"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="space-y-0.5 min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-bold text-navy-900 text-sm">{ev.name}</span>
                      <Badge tone={ev.committed ? 'success' : 'warning'}>
                        {ev.committed ? `Deployed (${ev.draws_count ?? officers.length} staff)` : 'Draft Plan'}
                      </Badge>
                    </div>
                    <div className="flex flex-wrap items-center gap-3 text-slate-600">
                      <span className="inline-flex items-center gap-1">
                        <MapPin className="w-3 h-3" />
                        {ev.location}
                      </span>
                      <span className="inline-flex items-center gap-1 tabular-nums">
                        <Clock className="w-3 h-3" />
                        {new Date(ev.during_start).toLocaleString('en-IN', { dateStyle: 'short', timeStyle: 'short' })}
                        {' → '}
                        {new Date(ev.during_end).toLocaleString('en-IN', { dateStyle: 'short', timeStyle: 'short' })}
                      </span>
                      <span className="tabular-nums">
                        Needed:{' '}
                        <strong>
                          {quotaEntries.map(([k, v]) => `${v} ${k}`).join(', ') || '—'}
                        </strong>
                      </span>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Button
                      size="sm"
                      variant="secondary"
                      disabled={busyEventId === ev.id}
                      onClick={() => handleLoadIntoPreview(ev)}
                    >
                      Check Again
                    </Button>
                    {canMutate && !ev.committed && (
                      <Button
                        size="sm"
                        variant="primary"
                        disabled={busyEventId === ev.id}
                        onClick={() => void handleCommitExisting(ev)}
                      >
                        <Send className="w-3 h-3" />
                        Deploy Now
                      </Button>
                    )}
                    {canMutate && (
                      <Button
                        size="sm"
                        variant="danger"
                        disabled={busyEventId === ev.id}
                        onClick={() => void handleDeleteExisting(ev)}
                        aria-label={`Delete ${ev.name}`}
                      >
                        <Trash2 className="w-3 h-3" />
                      </Button>
                    )}
                  </div>
                </div>

                {officers.length > 0 && (
                  <div className="flex flex-wrap gap-1.5 pt-1.5 border-t border-slate-100">
                    {officers.map((o) => (
                      <span
                        key={o.personnel_id}
                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-slate-100 border border-slate-200 text-[11px] font-mono text-navy-900"
                      >
                        <PersonnelLink
                          personnelId={o.personnel_id}
                          seed={{
                            id: o.personnel_id,
                            label: o.label,
                            name_en: o.name_en,
                            rank: o.rank,
                            su_28d: o.su_28d,
                            station_id: o.station_id,
                          }}
                          label={o.label}
                          className="font-mono font-semibold text-navy-900"
                        />
                      </span>
                    ))}
                  </div>
                )}
              </div>
              );
            })}
          </div>
        )}
      </Card>
    </div>
  );
};
