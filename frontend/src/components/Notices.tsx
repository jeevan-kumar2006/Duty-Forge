import { useEffect, useRef, useState } from 'react';
import { AlertTriangle, Megaphone, Pause, Play, X } from 'lucide-react';
import { rawRequest } from '../api/client';
import { useI18n } from '../i18n';
import type { NotificationItem } from '../types/api';

type Recipient = { id: string; name: string; role: string; station?: string };

export function ComposeNotice() {
  const { lang } = useI18n();
  const kn = lang === 'kn';
  const dialog = useRef<HTMLDialogElement>(null);
  const [options, setOptions] = useState<Recipient[]>([]);
  const [role, setRole] = useState('');
  const [recipient, setRecipient] = useState('');
  const [important, setImportant] = useState(false);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [sms, setSms] = useState(false);
  const [queued, setQueued] = useState(0);
  const [sent, setSent] = useState(0);
  const group = options.filter(r => r.role === role);
  const field = 'block w-full border border-slate-300 rounded-md mt-1 p-2 bg-white text-sm font-normal';
  async function open() {
    setSms(false); setQueued(0); setSent(0); setError(''); setOptions([]); setRole(''); setRecipient('');
    setMessage(''); setImportant(false);
    dialog.current?.showModal();
    setBusy(true);
    try {
      const rows = await rawRequest<Recipient[]>('/notices/recipients');
      setOptions(rows);
      if (!rows.length) setError(kn ? 'ಸ್ವೀಕರಿಸುವವರು ಲಭ್ಯವಿಲ್ಲ.' : 'No eligible accounts in your scope.');
    } catch (e) { setError(String(e)); } finally { setBusy(false); }
  }
  async function send() {
    if (busy || !recipient || !message.trim()) return;
    setBusy(true); setError('');
    try {
      const result = await rawRequest<{count:number; sms_queued:number}>('/notices', {
        method: 'POST', body: JSON.stringify({
          role, recipient: recipient === '*' ? null : recipient,
          sms, message: message.trim(), priority: important ? 'important' : 'normal',
        }),
      });
      setQueued(result.sms_queued); setSent(result.count);
    } catch (e) { setError(String(e)); } finally { setBusy(false); }
  }
  return <>
    <button type="button" disabled={busy} onClick={open} className="inline-flex gap-1 items-center text-xs font-semibold text-navy-900 underline">
      <Megaphone size={14}/>{kn ? 'ಹೊಸ ಸೂಚನೆ' : 'New notice'}
    </button>
    <dialog ref={dialog} aria-labelledby="notice-title" className="m-auto w-[min(28rem,94vw)] rounded-xl p-5 shadow-2xl backdrop:bg-slate-950/50 text-slate-900"
      onCancel={e => { if (busy) e.preventDefault(); }}>
      <div className="flex items-center justify-between mb-4">
        <h2 id="notice-title" className="font-bold">{kn ? 'ಹೊಸ ಸೂಚನೆ' : 'New notice'}</h2>
        <button type="button" aria-label="Close" disabled={busy} onClick={()=>dialog.current?.close()}><X size={18}/></button>
      </div>
      {sent ? <p role="status" className="text-emerald-800 text-sm">
        {kn ? `${sent} ಖಾತೆಗಳಿಗೆ ಸೂಚನೆ ಕಳುಹಿಸಲಾಗಿದೆ.` : `Notice sent to ${sent} ${sent === 1 ? 'account' : 'accounts'}.`}
        {sms && <span className="block mt-2">SMS queued for {queued} of {sent}. {queued < sent && 'Check linked officer numbers and the allowlist.'}</span>}
      </p> : <form className="space-y-4 text-xs font-semibold text-left" onSubmit={e=>{e.preventDefault(); void send();}}>
        <label className="block">{kn ? 'ಹುದ್ದೆ' : 'Recipient role'}
          <select className={field} required value={role} onChange={e=>{setRole(e.target.value);setRecipient('');}}>
            <option value="">{kn ? 'ಹುದ್ದೆ ಆಯ್ಕೆಮಾಡಿ' : 'Choose a role'}</option>
            {[...new Set(options.map(r=>r.role))].map(r=><option key={r}>{r}</option>)}
          </select>
        </label>
        <label className="block">{kn ? 'ಸ್ವೀಕರಿಸುವವರು' : 'Send to'}
          <select required disabled={!role} className={field} value={recipient} onChange={e=>setRecipient(e.target.value)}>
            <option value="">{kn ? 'ಆಯ್ಕೆಮಾಡಿ' : 'Choose recipients'}</option>
            {role && <option value="*">{kn ? 'ಎಲ್ಲರೂ' : 'All eligible'} {role} ({group.length})</option>}
            {group.map(r=><option key={r.id} value={r.id}>{r.name}{r.station && ' · '+r.station}</option>)}
          </select>
        </label>
        <label className="block">{kn ? 'ಸಂದೇಶ' : 'Message'} ({message.length}/360)
          <textarea required maxLength={360} rows={4} className={field} value={message} onChange={e=>setMessage(e.target.value)}/>
        </label>
        <label className="flex gap-2 items-center text-rose-800"><input type="checkbox" checked={important} onChange={e=>setImportant(e.target.checked)}/>
          {kn ? 'ಮುಖ್ಯ ಸೂಚನೆ • ಕೆಂಪು ಪಟ್ಟಿಯಲ್ಲಿ ತೋರಿಸಿ' : 'Important · show a red banner until read'}
        </label>
        <label className="flex items-start gap-2">
          <input type="checkbox" checked={sms} onChange={e=>setSms(e.target.checked)}/>
          Also send an SMS alert to linked, allowed phones. Message details stay in the app.
        </label>
        {error && <p role="alert" className="text-rose-800">{error}</p>}
        <button type="submit" className="bg-navy-900 text-white px-4 py-2 rounded-md disabled:opacity-50" disabled={busy || !recipient || !message.trim()}>
          {busy ? '…' : kn ? 'ಸೂಚನೆ ಕಳುಹಿಸಿ' : 'Send notice'}
        </button>
      </form>}
    </dialog>
  </>;
}

export function ImportantNotice({items, read}: {items: NotificationItem[]; read:(id:string)=>void}) {
  const { lang } = useI18n();
  const kn = lang === 'kn';
  const [paused, setPaused] = useState(false);
  const [index, setIndex] = useState(0);
  const unseen = items.filter(n=>n.important && !n.read);
  const first = unseen[0]?.id;
  useEffect(()=>{setIndex(0);setPaused(false);},[first]);
  if (!unseen.length) return null;
  const n = unseen[index % unseen.length];
  return <aside className="no-print bg-red-800 text-white px-4 py-2 flex flex-wrap gap-3 items-center text-xs">
    <strong className="flex items-center gap-1 uppercase"><AlertTriangle size={16}/>{kn ? 'ಮುಖ್ಯ' : 'Important'}</strong>
    <div className="notice-track min-w-0 flex-1 basis-48 overflow-hidden" aria-live="polite">
      <div key={n.id} className={paused ? 'break-words' : 'notice-scroll'}><b>{n.title}</b> · {n.body}</div>
    </div>
    <button type="button" className="notice-motion p-1" aria-label={paused?'Resume scrolling':'Pause and expand'} onClick={()=>setPaused(!paused)}>
      {paused?<Play size={15}/>:<Pause size={15}/>}
    </button>
    {unseen.length>1 && <button type="button" onClick={()=>setIndex((index+1)%unseen.length)}>{index%unseen.length+1}/{unseen.length} →</button>}
    <button type="button" className="font-semibold underline" onClick={()=>read(n.id)}>{kn ? 'ಓದಲಾಗಿದೆ' : 'Mark as read'}</button>
  </aside>;
}
