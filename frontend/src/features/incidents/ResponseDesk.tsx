import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import { AlertTriangle, ChevronRight, Plus, RefreshCw } from 'lucide-react';
import { api, rawRequest, ApiError } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import { useEntityInspector, summaryToPreviewSeed } from '../../context/EntityInspectorContext';
import { useI18n } from '../../i18n';
import { Button } from '../../components/ui';
import { StationLink } from '../../components/EntityPreview';
import type { DistrictStationSummary } from '../../types/api';

const DistrictMap = lazy(()=>import('./DistrictMap'));
const field = 'rounded-md border border-slate-300 bg-white px-3 min-h-[36px] py-1.5 min-w-0 text-xs';
const link = 'inline-flex items-center gap-1 min-h-[32px] px-1 text-navy-800 font-semibold underline underline-offset-2 hover:text-navy-950';
type Point = [number,number];
export type Incident = {
  id:string; station_id:number; category:string; priority:string; description:string; location:string;
  latitude:number|null; longitude:number|null; version:number; status:string; owner:string|null;
  created_at:string; updated_at:string; closure_note?:string; assignment_id?:string;
};
type Candidate = {id:string; name:string; conflict:string|null};
type History = {id:string; status:string; at:string};
type Props = {district?:boolean; stationId?:number; onGrid?:(id:number)=>void};
const active = (i:Incident)=>!['Resolved','Cancelled'].includes(i.status);
const stamp = (iso:string)=>new Date(iso).toLocaleString('en-IN',{day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit'});
const relativeAge = (iso:string)=>{
  const mins = Math.max(0, Math.floor((Date.now() - Date.parse(iso)) / 60000));
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ${mins % 60}m ago`;
  const days = Math.floor(hrs / 24);
  return `${days}d ${hrs % 24}h ago`;
};
const message = (e:unknown)=>e instanceof Error ? e.message : 'Unable to load incidents';
const requestId = () => crypto.getRandomValues(new Uint32Array(4)).join('-');

async function loadQueue() {
  const rows:Incident[]=[];
  while (true) {
    const page = await rawRequest<Incident[]>('/incidents?limit=200&offset='+rows.length);
    rows.push(...page);
    if (page.length<200) return rows;
  }
}

export function ResponseDesk({district,stationId,onGrid}:Props) {
  const {user, offlineDemo}=useAuth();
  const {openStation} = useEntityInspector();
  const {lang, t}=useI18n();
  const kn=lang==='kn';
  const demo=offlineDemo;
  const responder=user?.role==='PERSONNEL';
  const intake=!demo && !responder && import.meta.env.VITE_INCIDENT_INTAKE!=='false';
  const [stations,setStations]=useState<DistrictStationSummary[]>([]);
  const [queue,setQueue]=useState<Incident[]>([]);
  const [selected,setSelected]=useState<number|undefined>(stationId);
  const [sub,setSub]=useState('');
  const [short,setShort]=useState(false);
  const [open,setOpen]=useState(false);
  const [closed,setClosed]=useState(false);
  const [iid,setId]=useState('');
  const [draft,setDraft]=useState(false);
  const [pin,setPin]=useState<Point>();
  const [sync,setSync]=useState('');
  const [error,setError]=useState('');
  const [failure,setFailure]=useState('');
  const [busy,setBusy]=useState(false);
  const [revision,refresh]=useState(0);
  const [history,setHistory]=useState<History[]>([]);
  const [note,setNote]=useState('');
  const [options,setOptions]=useState<Candidate[]>([]);
  const [skill,setSkill]=useState('');
  const [hours,setHours]=useState(2);
  const [windowData,setWindowData]=useState<{starts:string;ends:string;skill:string}>();
  const [person,setPerson]=useState('');
  const pending=useRef({key:'',id:''});
  const item=queue.find(i=>i.id===iid);
  const filters=stations.filter(s=>(!sub || String(s.subdivision_id)===sub) && (!short || s.vacant>0)
    && (!open || (s.open_incident_count ?? 0)>0));
  const station=filters.find(s=>s.station_id===selected);
  const shown=queue.filter(i=>(!district || filters.some(s=>s.station_id===i.station_id)));
  const rows=shown.filter(i=>(!selected || i.station_id===selected) && (closed || active(i)));
  const name=(s:DistrictStationSummary)=>kn && !s.name_kn.includes('?') ? s.name_kn : s.name_en;

  useEffect(()=>{
    let alive=true;
    let seq=0;
    const load=async()=>{
      const current=++seq;
      try {
        const [districtRows,incidents]=await Promise.all([
          district ? api.getDistrictDashboard() : [], demo ? [] : loadQueue(),
        ]);
        if (!alive || current!==seq) return;
        setStations(demo && user?.role==='DYSP' ? districtRows.filter(s=>s.subdivision_id===user.subdivision_id) : districtRows);
        setQueue(incidents);
        setSync(new Date().toLocaleTimeString());
        setError('');
      } catch(e) {
        if (!alive || current!==seq) return;
        if (e instanceof ApiError && [401,403].includes(e.status)) {setQueue([]);setStations([])}
        setError(message(e));
      }
    };
    void load();
    let debounce:number;
    const signal=()=>{clearTimeout(debounce);debounce=window.setTimeout(load,180)};
    window.addEventListener('df:refresh',signal);
    const poll=window.setInterval(()=>{if(!document.hidden) void load()},30000);
    return ()=>{alive=false;clearInterval(poll);clearTimeout(debounce);window.removeEventListener('df:refresh',signal)};
  },[revision,district,demo,user]);

  useEffect(()=>{
    let alive=true;
    setHistory([]);setPerson('');setWindowData(undefined);setOptions([]);setNote('');
    if(item) rawRequest<History[]>('/incidents/'+item.id+'/history')
      .then(h=>{if(alive)setHistory(h)}).catch(e=>{if(alive)setFailure(message(e))});
    return ()=>{alive=false};
  },[item?.id,item?.version]);

  function chooseStation(id?:number) {
    if (draft || busy) return;
    setSelected(id);setId('');setFailure('');
  }
  function chooseIncident(id:string) {
    if (draft || busy) return;
    setId(id);
    if(district) setSelected(queue.find(i=>i.id===id)?.station_id);
    setFailure('');
  }
  async function save(path:string,body:object) {
    if (busy || demo) return;
    const key=path+JSON.stringify(body);
    if (pending.current.key!==key) pending.current={key,id:requestId()};
    setBusy(true);setFailure('');
    try {
      const result=await rawRequest<Incident>('/incidents'+path,{method:'POST',
        body:JSON.stringify({...body,client_request_id:pending.current.id})});
      pending.current={key:'',id:''};
      setQueue(old=>[result,...old.filter(i=>i.id!==result.id)]);
      setId(result.id);setDraft(false);setPin(undefined);
      if (!active(result)) {setClosed(true);setOpen(false)}
      refresh(v=>v+1);
      window.dispatchEvent(new Event('df:refresh'));
    } catch(e) {
      setFailure(message(e));
      if(e instanceof ApiError && e.status===409) {
        setWindowData(undefined);setOptions([]);setPerson('');refresh(v=>v+1);
      }
    } finally {setBusy(false)}
  }
  function step(action:string) {
    if (item) void save('/'+iid+'/transitions',{action,expected_version:item.version,note});
  }
  async function find() {
    setBusy(true);setFailure('');setPerson('');setOptions([]);setWindowData(undefined);
    const data={skill,starts:new Date().toISOString(),ends:new Date(Date.now()+hours*3600000).toISOString()};
    try {
      const result=await rawRequest<Candidate[]>('/incidents/'+iid+'/candidates?'+new URLSearchParams(data));
      setWindowData(data);setOptions(result);
    } catch(e) {setFailure(message(e))}
    finally {setBusy(false)}
  }
  const count=filters.filter(s=>s.latitude!=null && s.longitude!=null).length;
  const eligible=options.filter(p=>!p.conflict);
  const createButton=intake && !!selected && !draft &&
    <Button type="button" variant="primary" size="sm" disabled={busy} onClick={()=>{setDraft(true);setId('');setFailure('')}}>
      <Plus size={14}/>{kn?'ಘಟನೆ ದಾಖಲಿಸಿ':'New incident'}</Button>;

  return <section className="no-print rounded-xl border border-slate-200 bg-white shadow-sm text-sm text-slate-800 overflow-hidden">
    <header className="flex flex-wrap items-center justify-between gap-3 p-4 border-b border-slate-200">
      <h2 className="font-bold text-navy-900 flex gap-2 items-center"><AlertTriangle size={17} className="text-amber-700"/>
        {responder?'My emergency responses':district?(kn?'ಜಿಲ್ಲಾ ನಕ್ಷೆ':'District response'):'Station emergencies'}</h2>
      <div className="flex flex-wrap gap-3 items-center text-xs text-slate-600">
        {demo?'Offline demo · read only':sync?'Last sync '+sync:'Connecting…'}
        <button type="button" className={link} onClick={()=>refresh(v=>v+1)}><RefreshCw className="inline" size={13}/> {t('app.refresh')}</button>
        {!district && createButton}
      </div>
    </header>
    {error && <p role="alert" className="p-3 bg-amber-50">Data may be stale. {error} <button className={link} onClick={()=>refresh(v=>v+1)}>Retry</button></p>}
    {district && <div className="p-4 space-y-3">
      <fieldset disabled={draft || busy} className="flex flex-wrap gap-4 items-center text-xs">
        <select aria-label="Subdivision" className={field} value={sub} onChange={e=>{setSub(e.target.value);chooseStation()}}>
          <option value="">All subdivisions</option>
          {[...new Map(stations.map(s=>[s.subdivision_id,s.subdivision_name]))].map(([id,label])=><option key={id} value={id}>{label}</option>)}
        </select>
        <label><input type="checkbox" checked={short} onChange={e=>{setShort(e.target.checked);chooseStation()}}/> Vacant posts</label>
        {!demo && <label><input type="checkbox" checked={open} onChange={e=>{setOpen(e.target.checked);chooseStation()}}/> Active incidents</label>}
        <button className={link} onClick={()=>{setSub('');setShort(false);setOpen(false);chooseStation()}}>Reset</button>
        <span>{count} mapped · {filters.length-count} unmapped</span>
        {stations.some(s=>s.location_source==='synthetic') && <strong className="text-amber-800">Synthetic locations</strong>}
      </fieldset>
      <div className={import.meta.env.VITE_DISTRICT_MAP!=='false' && import.meta.env.VITE_MAPBOX_ACCESS_TOKEN?.startsWith('pk.') ? 'grid lg:grid-cols-[minmax(0,1fr)_310px] gap-4' : 'space-y-3'}>
        <div>
          {draft && <p className="bg-navy-50 border border-navy-200 text-navy-900 rounded-md p-2 text-xs">Click the map to place a pin or enter a location below.</p>}
          {sync && import.meta.env.VITE_DISTRICT_MAP==='false' && <p>Map disabled · Use the station list.</p>}
          {sync && import.meta.env.VITE_DISTRICT_MAP!=='false' && <Suspense fallback={<p>Loading map…</p>}>
            <DistrictMap stations={filters} incidents={shown.filter(active)} selected={selected} focus={item}
              picking={draft} pin={pin} pick={setPin} selectStation={chooseStation} selectIncident={chooseIncident}
              canCreateIncident={intake && !draft && !busy}
              onMoreInfo={(s) => openStation(s.station_id, summaryToPreviewSeed(s))}
              onNewIncident={(s) => {
                setSelected(s.station_id);
                setDraft(true);
                setId('');
                setFailure('');
              }}/>
          </Suspense>}
        </div>
        <div className={import.meta.env.VITE_MAPBOX_ACCESS_TOKEN?.startsWith('pk.') ? 'space-y-2' : 'grid sm:grid-cols-2 gap-2'}>
          {!filters.length && sync && <p>{stations.length?'No matching stations':'No authorized stations'}</p>}
          {filters.map(s=><button type="button" key={s.station_id} disabled={draft || busy} aria-pressed={selected===s.station_id}
            className={'w-full text-left border p-3 rounded-lg '+(selected===s.station_id?'border-navy-800 bg-navy-50':'border-slate-200 hover:bg-slate-50')}
            onClick={()=>chooseStation(s.station_id)}>
            <strong>{name(s)}</strong>
            <span className="block text-xs mt-1">{s.actual} actual / {s.sanctioned} sanctioned · {Math.abs(s.vacant)} {s.vacant<0?'surplus':'vacant'}</span>
            <span className="text-xs text-slate-600">{s.open_incident_count??'—'} active incidents {s.latitude==null?' · Location unavailable':''}</span>
          </button>)}
          {station && <div className="p-3 bg-slate-50 rounded-lg space-y-2 text-xs">
            <StationLink
              stationId={station.station_id}
              seed={summaryToPreviewSeed(station)}
              label={<strong>{name(station)}</strong>}
            />
            <p>{station.deficit} unfilled duties · {station.open_drifts} open drifts · Deployed {station.deployed??'N/A'}</p>
            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="button"
                variant="primary"
                size="sm"
                disabled={draft || busy}
                onClick={() => openStation(station.station_id, summaryToPreviewSeed(station))}
              >
                More Info
                <ChevronRight size={13} />
              </Button>
              {createButton}
              <button className={link} disabled={draft || busy} onClick={()=>onGrid?.(station.station_id)}>View station in grid</button>
            </div>
          </div>}
        </div>
      </div>
    </div>}
    {failure && <p className="bg-rose-50 p-3 text-rose-800" role="alert">{failure}</p>}
    {draft && <form className="p-4 space-y-3 bg-slate-50 border-t" onSubmit={e=>{
      e.preventDefault();
      void save('',{...Object.fromEntries(new FormData(e.currentTarget)),station_id:selected,longitude:pin?.[0],latitude:pin?.[1]});
    }}>
      <strong>New incident · {station ? name(station) : 'Station '+selected}</strong>
      <fieldset disabled={busy} className="grid gap-3 md:grid-cols-2">
        <select className={field} aria-label="Category" name="category">{['Traffic','Medical','Fire','Public order','Other'].map(v=><option key={v}>{v}</option>)}</select>
        <select className={field} aria-label="Priority" name="priority">{['Normal','High','Critical'].map(v=><option key={v}>{v}</option>)}</select>
        <input className={field} aria-label="Location" placeholder="Location or landmark" name="location" required={!pin} maxLength={300}/>
        <input className={field} aria-label="Description" placeholder="Incident description" name="description" required maxLength={2000}/>
        {pin && <button type="button" className={link} onClick={()=>setPin(undefined)}>Remove pin ({pin[1].toFixed(5)}, {pin[0].toFixed(5)})</button>}
      </fieldset>
      <Button type="submit" variant="primary" disabled={busy}>Record incident</Button>
      <Button type="button" variant="secondary" disabled={busy} className="ml-2" onClick={()=>{setDraft(false);setPin(undefined);setFailure('')}}>{t('app.cancel')}</Button>
    </form>}
    {!demo && !draft && <div className="border-t grid lg:grid-cols-2 divide-y lg:divide-y-0 lg:divide-x divide-slate-200">
      <div className="p-4 space-y-2.5">
        <div className="flex items-center justify-between gap-2 text-xs">
          <strong className="text-navy-900">{kn?'ಘಟನೆಗಳು':'Incident queue'} ({rows.length})</strong>
          <div className="flex items-center gap-3">
            {district && selected && <button className={link} onClick={()=>chooseStation()}>All stations</button>}
            <label className="inline-flex items-center gap-1.5 text-slate-600 cursor-pointer"><input type="checkbox" checked={closed} onChange={e=>{setClosed(e.target.checked);setId('')}}/> Include closed</label>
          </div>
        </div>
        {!rows.length && sync && <p className="text-xs text-slate-500 py-4 text-center">No active incidents in this view.</p>}
        <div className="max-h-96 overflow-auto divide-y divide-slate-100 rounded-lg border border-slate-200">
          {rows.map(r=><button disabled={busy} key={r.id} onClick={()=>chooseIncident(r.id)}
            className={'text-left w-full py-3 px-3 space-y-1 transition-colors '+(iid===r.id?'bg-sky-50/90 border-l-2 border-l-navy-800':'bg-white hover:bg-slate-50')}>
            <span className="flex items-center justify-between gap-2">
              <strong className="text-xs text-navy-950">{r.category} <span className="font-mono text-slate-500 font-normal">#{r.id.slice(0,8)}</span></strong>
              <span className={`text-[11px] font-semibold px-2 py-0.5 rounded-full ${r.priority==='Critical'?'bg-rose-100 text-rose-800':r.priority==='High'?'bg-amber-100 text-amber-800':'bg-slate-100 text-slate-700'}`}>{r.priority} · {r.status}</span>
            </span>
            <span className="block text-xs text-slate-700 truncate">{r.location || 'Pinned location'} · {r.owner??'Unassigned'}</span>
            <span className="block text-[11px] text-slate-500 tabular-nums">{relativeAge(r.created_at)} · Updated {stamp(r.updated_at)}</span>
          </button>)}
        </div>
      </div>
      {item ? <fieldset disabled={busy} className="p-4 space-y-3 bg-slate-50/70 min-w-0">
        <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-slate-200">
          <div className="flex items-center gap-2">
            <strong className="text-sm text-navy-950">{item.category}</strong>
            <span className="text-xs font-mono text-slate-500">#{item.id.slice(0,8)}</span>
          </div>
          <div className="flex items-center gap-1.5">
            <span className={`text-[11px] font-semibold px-2 py-0.5 rounded-full ${item.priority==='Critical'?'bg-rose-100 text-rose-800':item.priority==='High'?'bg-amber-100 text-amber-800':'bg-slate-200 text-slate-700'}`}>{item.priority}</span>
            <span className="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-navy-100 text-navy-900">{item.status}</span>
          </div>
        </div>
        <div className="space-y-1.5 text-xs">
          <p className="text-slate-800 leading-relaxed break-words">{item.description}</p>
          <p className="text-slate-600"><span className="font-semibold text-slate-700">Location:</span> {item.location || 'Pinned location'} {item.latitude!=null && item.longitude!=null && <span className="font-mono text-[11px] text-slate-500">({item.latitude.toFixed(4)}, {item.longitude.toFixed(4)})</span>}</p>
          {item.assignment_id && <p className="text-[11px] text-slate-500 font-mono">Dispatch Ref #{item.assignment_id.slice(0,8)}</p>}
          {item.closure_note && <p className="text-slate-700 bg-white border border-slate-200 rounded p-2"><span className="font-semibold">Closure note:</span> {item.closure_note}</p>}
        </div>
        {item.status==='Open' && intake && <>
          <div className="flex gap-2 flex-wrap">
            <select className={field} aria-label="Required skill" value={skill} onChange={e=>{setSkill(e.target.value);setWindowData(undefined)}}>
              <option value="">Any skill</option>{['DRIVER','CRIME','CCTNS','SB','SW','COMPUTER','LO'].map(v=><option key={v}>{v}</option>)}
            </select>
            <select className={field} aria-label="Response duration" value={hours} onChange={e=>{setHours(+e.target.value);setWindowData(undefined)}}>
              {[1,2,4,8,12].map(n=><option key={n} value={n}>{n} h from now</option>)}
            </select>
            <Button type="button" variant="primary" onClick={find}>Find responders</Button>
          </div>
          {windowData && <>
            <details><summary className="cursor-pointer">{options.length-eligible.length} unavailable · View conflicts</summary>
              <ul className="max-h-36 overflow-auto text-xs">{options.filter(p=>p.conflict).map(p=><li key={p.id}>{p.name} · {p.conflict}</li>)}</ul>
            </details>
            {eligible.length ? <div className="flex flex-wrap gap-2">
              <select aria-label="Responder" className={field} value={person} onChange={e=>setPerson(e.target.value)}>
                <option value="">Choose responder</option>{eligible.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
              <Button type="button" variant="primary" disabled={!person} onClick={()=>save('/'+iid+'/assign',{...windowData,responder_id:person,expected_version:item.version})}>Assign</Button>
            </div> : <button className={link} disabled={history.some(h=>h.status==='Escalated')} onClick={()=>step('Escalated')}>No eligible responder · Escalate to SP</button>}
          </>}
        </>}
        {responder && item.status==='Assigned' && <Button type="button" variant="primary" size="sm" onClick={()=>step('Acknowledged')}>Acknowledge Dispatch</Button>}
        {responder && item.status==='Acknowledged' && <Button type="button" variant="primary" size="sm" onClick={()=>step('Responding')}>Start Response</Button>}
        {!responder && active(item) && <div className="flex gap-2 flex-wrap pt-1">
          <input className={field} value={note} maxLength={2000} aria-label="Closure note" placeholder="Resolution or cancellation reason" onChange={e=>setNote(e.target.value)}/>
          {item.status==='Responding' && <Button type="button" variant="primary" size="sm" disabled={!note.trim()} onClick={()=>step('Resolved')}>Resolve</Button>}
          <Button type="button" variant="danger" size="sm" disabled={!note.trim()} onClick={()=>step('Cancelled')}>Cancel incident</Button>
        </div>}
        {history.length > 0 && <div className="pt-2 border-t border-slate-200">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1.5">Timeline</div>
          <ol className="text-xs text-slate-600 space-y-1 tabular-nums">{history.map(h=><li key={h.id} className="flex items-center justify-between gap-2"><span>{h.status}</span><span className="text-slate-500">{stamp(h.at)}</span></li>)}</ol>
        </div>}
      </fieldset> : (
        <div className="p-6 flex items-center justify-center bg-slate-50/40 text-xs text-slate-500 text-center">
          {rows.length > 0
            ? 'Select an incident from the queue to view details and update status.'
            : 'No incident selected.'}
        </div>
      )}
    </div>}
  </section>;
}
