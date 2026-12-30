import { useEffect, useRef, useState } from 'react';
import { api, rawRequest } from '../api/client';

import type { SmsMode } from '../api/smsMode';
type Result = { status: string; last_error?: string; batch_id?: string };
type Log = Result & { id: number; phone_masked: string; template_code: string };
type Contact = { id: string; name: string; allowed: boolean; last4: string };
type Props = { stationId: number; role: string; enabled: boolean; onChange: (v: boolean) => void };

const describe = (r: Result) => r.status === 'SENT'
  ? 'Accepted by TextBee. Delivery pending verification. ' + (r.batch_id || '')
  : r.status + (r.last_error ? ' - ' + r.last_error : '');

export function SmsPanel({ stationId, role, enabled, onChange }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const [mode, setMode] = useState<SmsMode>();
  const [logs, setLogs] = useState<Log[]>([]);
  const [contacts, setContacts] = useState<Contact[]>([]);
  const [id, setId] = useState('');
  const [phone, setPhone] = useState('');
  const [busy, setBusy] = useState(false);
  const [info, setInfo] = useState('');
  const edit = ['SW', 'SHO', 'ACTING_PSI', 'SYSADMIN'].includes(role);
  const test = ['SHO', 'ACTING_PSI', 'SP', 'SYSADMIN'].includes(role);
  const field = 'w-full border border-slate-300 rounded-md bg-white p-2 text-sm';
  const button = 'bg-navy-900 text-white rounded-md px-3 py-2 disabled:opacity-50';
  useEffect(() => {
    const refresh = () => api.getSmsMode().then(r => onChange(r.enabled)).catch(() => onChange(false));
    const timer = window.setInterval(refresh, 30000);
    window.addEventListener('focus', refresh);
    return () => { clearInterval(timer); window.removeEventListener('focus', refresh); };
  }, [onChange]);
  async function run(action?: () => Promise<string>) {
    if (busy) return;
    setBusy(true);
    setInfo('');
    try {
      if (action) setInfo(await action());
      const status = await api.getSmsMode();
      setMode(status);
      onChange(status.enabled);
      const [recent, people] = await Promise.all([
        role === 'SW' ? [] : rawRequest<unknown>('/sms/logs?limit=10'),
        edit ? rawRequest<unknown>('/notifications/sms/contacts?station_id=' + stationId) : [],
      ]);
      if (!Array.isArray(recent) || !recent.every(r => r && typeof r.status === 'string' &&
          typeof r.template_code === 'string' && typeof r.phone_masked === 'string') ||
          !Array.isArray(people) || !people.every(c => c && typeof c.id === 'string' &&
          typeof c.name === 'string' && typeof c.allowed === 'boolean')) {
        throw new Error('Unexpected SMS logs or contacts. Check the backend version and refresh status.');
      }
      setLogs(recent);
      setContacts(people);
    } catch (e) {
      setMode(undefined);
      setLogs([]);
      setContacts([]);
      setInfo(previous => [previous, e instanceof Error ? e.message : String(e)].filter(Boolean).join(' '));
    } finally { setBusy(false); }
  }
  return <>
    <button type="button" className={'rounded-md border px-2 py-1 text-xs font-semibold ' +
      (enabled ? 'bg-rose-100 text-rose-800' : 'bg-white text-slate-800')}
      onClick={() => { setPhone(''); setId(''); setMode(undefined); setContacts([]); setLogs([]); ref.current?.showModal(); void run(); }}>
      {enabled ? 'SMS LIVE' : 'SMS'}
    </button>
    <dialog ref={ref} className="m-auto w-[min(28rem,94vw)] max-h-[85dvh] rounded-xl p-5 text-left text-sm text-slate-800 shadow-xl backdrop:bg-black/40" aria-label="SMS settings">
      <div className="flex justify-between mb-3"><strong>TextBee SMS</strong>
        <button onClick={() => ref.current?.close()}>Close</button></div>
      {mode && <div className="space-y-3">
        <p>{mode.allowed_count} allowed numbers. Device selection is {mode.device}.</p>
        {mode.problems.length > 0 && <div className="rounded bg-amber-50 p-3 text-xs">
          <strong>Edit backend/.env and restart the server</strong>
          {mode.problems.map(p => <div key={p}>{p}</div>)}</div>}
        <p className="text-xs">Live mode enables automatic SMS for allowed contacts across this server until disabled or restarted.</p>
        <button disabled={busy || (!enabled && !!mode.problems.length)} className={button}
          onClick={() => void run(async () => { const m = await api.setSmsMode(!enabled); onChange(m.enabled); return m.enabled ? 'Live SMS enabled' : 'Live SMS disabled'; })}>
          {enabled ? 'Disable live SMS' : 'Enable live SMS'}</button>
        {(edit || test) && <input className={field} aria-label="Allowed phone number" type="tel" value={phone}
          placeholder="Allowed phone number (+91...)" onChange={e => setPhone(e.target.value)}/>}
        {test && <button className={button} disabled={busy || !enabled || !phone.trim()}
          onClick={() => void run(async () => describe(await rawRequest<Result>('/notifications/sms/test',
            {method:'POST', body:JSON.stringify({phone})})))}>
          Send one test SMS</button>}
        {edit && <details>
          <summary className="cursor-pointer font-semibold">Link number to officer ({contacts.filter(c=>c.allowed).length} allowed)</summary>
          <p className="my-2 text-xs">This replaces the selected officer's profile phone with the number entered above. Confirm ownership first.</p>
          <select className={field} value={id} onChange={e=>setId(e.target.value)} aria-label="Officer">
            <option value="">Select officer</option>
            {contacts.map(c=><option value={c.id} key={c.id}>{c.name} ...{c.last4} {c.allowed ? '(allowed)' : ''}</option>)}
          </select>
          <button className={button + ' mt-2'} disabled={busy || !id || !phone.trim()}
            onClick={() => { if (window.confirm('Replace the selected officer’s phone number?')) void run(async () => {
              await rawRequest('/notifications/sms/contacts/' + id, {method:'PATCH',body:JSON.stringify({phone})});
              return 'Officer phone updated.';
            }); }}>Update officer phone</button>
        </details>}
      </div>}
      {!mode && !busy && <button className={button} onClick={() => void run(async () => {
        await api.setSmsMode(false);
        onChange(false);
        return 'Live SMS disabled.';
      })}>Disable live SMS</button>}
      <p className="my-3 break-words text-sm font-medium" role="status">{busy ? 'Checking...' : info}</p>
      <button className="underline" disabled={busy} onClick={()=>void run()}>Refresh status</button>
      {logs.map(l=><div className="border-t py-2 text-xs break-words" key={l.id}>
        <strong>{l.phone_masked} / {l.template_code}</strong><div>{describe(l)}</div></div>)}
    </dialog>
  </>;
}
