import React, { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, MapPin, Plus, AlertTriangle } from 'lucide-react';
import { api } from '../../api/client';
import type { Personnel } from '../../types/api';
import { Badge, Button, Card } from '../../components/ui';
import { PersonnelLink } from '../../components/EntityPreview';

interface OodRow {
  id: number;
  station_id: number;
  personnel_id: string;
  label: string;
  name_en: string;
  rank: string;
  kind: 'SCHEDULED' | 'EMERGENCY';
  destination: string;
  authority: string;
  purpose?: string | null;
  depart_at: string;
  return_at: string;
  travel_hours: number;
  recovery_hours: number;
  status: string;
  returned_at?: string | null;
  officer_ood_count: number;
}

export const OutOfDistrictPanel: React.FC<{ stationId: number }> = ({ stationId }) => {
  const [rows, setRows] = useState<OodRow[]>([]);
  const [officers, setOfficers] = useState<Personnel[]>([]);
  const [saving, setSaving] = useState(false);
  const [toast, setToast] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);
  const [form, setForm] = useState({
    personnel_id: '',
    kind: 'SCHEDULED' as 'SCHEDULED' | 'EMERGENCY',
    destination: '',
    authority: 'SP Shivamogga Order',
    purpose: '',
    depart_at: new Date().toISOString().slice(0, 16),
    return_at: new Date(Date.now() + 24 * 3600 * 1000).toISOString().slice(0, 16),
    travel_hours: 2,
    recovery_hours: 12,
  });

  const load = useCallback(async () => {
    const [deps, ppl] = await Promise.all([
      api.getOutOfDistrictDeployments(stationId).catch(() => []),
      api.getPersonnel(stationId).catch(() => []),
    ]);
    setRows(deps);
    const activeReg = ppl.filter((p) => !p.is_auxiliary && p.active);
    setOfficers(activeReg);
    if (activeReg.length > 0) {
      setForm((f) => (f.personnel_id ? f : { ...f, personnel_id: activeReg[0].id }));
    }
  }, [stationId]);

  useEffect(() => {
    void load();
    const onRefresh = () => void load();
    window.addEventListener('df:refresh', onRefresh);
    return () => window.removeEventListener('df:refresh', onRefresh);
  }, [load]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!form.personnel_id || !form.destination.trim()) return;
    setSaving(true);
    setToast(null);
    try {
      await api.createOutOfDistrictDeployment({
        station_id: stationId,
        personnel_id: form.personnel_id,
        kind: form.kind,
        destination: form.destination.trim(),
        authority: form.authority.trim(),
        purpose: form.purpose.trim() || undefined,
        depart_at: new Date(form.depart_at).toISOString(),
        return_at: new Date(form.return_at).toISOString(),
        travel_hours: form.travel_hours,
        recovery_hours: form.recovery_hours,
      });
      setForm((f) => ({ ...f, destination: '', purpose: '' }));
      setToast({ kind: 'ok', text: 'Out-of-district deployment recorded. Officer reserved across all schedules including travel & recovery rest.' });
      window.dispatchEvent(new Event('df:refresh'));
      await load();
    } catch (err) {
      setToast({ kind: 'err', text: err instanceof Error ? err.message : 'Unable to schedule out-of-district deployment.' });
    } finally {
      setSaving(false);
    }
  };

  const handleReturn = async (id: number) => {
    try {
      await api.markOutOfDistrictReturned(id);
      setToast({ kind: 'ok', text: 'Officer marked returned; post-travel recovery rest remains protected.' });
      window.dispatchEvent(new Event('df:refresh'));
      await load();
    } catch (err) {
      setToast({ kind: 'err', text: err instanceof Error ? err.message : 'Unable to mark return.' });
    }
  };

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
      <div className="lg:col-span-5">
        <Card
          title="Schedule Out-of-District Deployment"
          subtitle="Reserves officer across rosters, leave, and emergencies with travel & recovery buffers."
        >
          {toast && (
            <div
              role="status"
              className={`mb-3 rounded-lg border px-3 py-2 text-xs flex items-center gap-2 ${
                toast.kind === 'ok'
                  ? 'bg-emerald-50 border-emerald-200 text-emerald-900'
                  : 'bg-rose-50 border-rose-200 text-rose-900'
              }`}
            >
              {toast.kind === 'ok' ? <CheckCircle2 className="w-4 h-4 shrink-0" /> : <AlertTriangle className="w-4 h-4 shrink-0" />}
              {toast.text}
            </div>
          )}
          <form onSubmit={handleCreate} className="space-y-3 text-xs">
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Officer</label>
              <select
                value={form.personnel_id}
                onChange={(e) => setForm((f) => ({ ...f, personnel_id: e.target.value }))}
                className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-2"
                required
              >
                {officers.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.label} — {o.name_en} ({o.rank})
                  </option>
                ))}
              </select>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Type</label>
                <select
                  value={form.kind}
                  onChange={(e) => setForm((f) => ({ ...f, kind: e.target.value as 'SCHEDULED' | 'EMERGENCY' }))}
                  className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-2"
                >
                  <option value="SCHEDULED">Scheduled</option>
                  <option value="EMERGENCY">Emergency</option>
                </select>
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Authorizing Officer</label>
                <input
                  type="text"
                  value={form.authority}
                  onChange={(e) => setForm((f) => ({ ...f, authority: e.target.value }))}
                  className="w-full rounded-md border border-slate-300 px-2.5 py-2"
                  required
                />
              </div>
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Destination &amp; Purpose</label>
              <input
                type="text"
                placeholder="e.g., Bengaluru High Court Escort / Mysuru VIP Bandobast"
                value={form.destination}
                onChange={(e) => setForm((f) => ({ ...f, destination: e.target.value }))}
                className="w-full rounded-md border border-slate-300 px-2.5 py-2"
                required
              />
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Departure</label>
                <input
                  type="datetime-local"
                  value={form.depart_at}
                  onChange={(e) => setForm((f) => ({ ...f, depart_at: e.target.value }))}
                  className="w-full rounded-md border border-slate-300 px-2 py-1.5 tabular-nums"
                  required
                />
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Expected Return</label>
                <input
                  type="datetime-local"
                  value={form.return_at}
                  onChange={(e) => setForm((f) => ({ ...f, return_at: e.target.value }))}
                  className="w-full rounded-md border border-slate-300 px-2 py-1.5 tabular-nums"
                  required
                />
              </div>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Travel Buffer (hrs)</label>
                <input
                  type="number"
                  min={0}
                  max={48}
                  value={form.travel_hours}
                  onChange={(e) => setForm((f) => ({ ...f, travel_hours: Number(e.target.value) || 0 }))}
                  className="w-full rounded-md border border-slate-300 px-2.5 py-1.5 tabular-nums"
                />
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Recovery Rest (hrs)</label>
                <input
                  type="number"
                  min={0}
                  max={48}
                  value={form.recovery_hours}
                  onChange={(e) => setForm((f) => ({ ...f, recovery_hours: Number(e.target.value) || 0 }))}
                  className="w-full rounded-md border border-slate-300 px-2.5 py-1.5 tabular-nums"
                />
              </div>
            </div>
            <Button type="submit" variant="primary" disabled={saving} className="w-full">
              <Plus className="w-3.5 h-3.5" />
              {saving ? 'Reserving…' : 'Reserve Out-of-District Deployment'}
            </Button>
          </form>
        </Card>
      </div>

      <div className="lg:col-span-7">
        <Card
          title="Out-of-District Deployments & Rotation History"
          subtitle="Active external deployments automatically appear on the Strength Board and block conflicting duties."
        >
          {rows.length === 0 ? (
            <div className="py-8 text-center text-xs text-slate-500">
              No out-of-district deployments recorded for this station yet.
            </div>
          ) : (
            <div className="space-y-2.5">
              {rows.map((r) => (
                <div
                  key={r.id}
                  className="rounded-lg border border-slate-200 p-3 flex flex-wrap items-center justify-between gap-2 text-xs"
                >
                  <div className="space-y-0.5 min-w-0">
                    <div className="flex flex-wrap items-center gap-2 font-bold text-navy-900">
                      <PersonnelLink personnelId={r.personnel_id} label={`${r.label} (${r.name_en})`} />
                      <Badge tone={r.kind === 'EMERGENCY' ? 'danger' : 'info'}>{r.kind}</Badge>
                      <Badge tone={r.status === 'ACTIVE' ? 'warning' : 'success'}>{r.status}</Badge>
                    </div>
                    <div className="text-slate-700 inline-flex items-center gap-1">
                      <MapPin className="w-3.5 h-3.5 text-slate-500 shrink-0" />
                      <span>{r.destination}</span>
                      <span className="text-slate-400">·</span>
                      <span>Authority: {r.authority}</span>
                    </div>
                    <div className="text-[11px] text-slate-500 tabular-nums">
                      {r.depart_at.slice(0, 16).replace('T', ' ')} → {r.return_at.slice(0, 16).replace('T', ' ')} · Travel {r.travel_hours}h · Recovery {r.recovery_hours}h · Total OOD turns: {r.officer_ood_count}
                    </div>
                  </div>
                  {r.status === 'ACTIVE' && (
                    <Button size="sm" variant="secondary" onClick={() => void handleReturn(r.id)}>
                      Mark Returned
                    </Button>
                  )}
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>
    </div>
  );
};
