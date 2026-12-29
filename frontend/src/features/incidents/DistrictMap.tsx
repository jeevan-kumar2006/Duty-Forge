import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Building2, ChevronRight, Plus, X } from 'lucide-react';
import { useI18n } from '../../i18n';
import type { DistrictStationSummary } from '../../types/api';
import type { Incident } from './ResponseDesk';

type Point = [number, number];
type Props = {
  stations: DistrictStationSummary[];
  incidents: Incident[];
  selected?: number;
  focus?: Incident;
  pin?: Point;
  picking: boolean;
  canCreateIncident?: boolean;
  selectStation: (id:number) => void;
  selectIncident: (id:string) => void;
  onMoreInfo?: (station: DistrictStationSummary) => void;
  onNewIncident?: (station: DistrictStationSummary) => void;
  pick: (point:Point) => void;
};
type MapClick = {point:unknown; lngLat:{lng:number;lat:number}};
interface MapInstance {
  on(type:string, fn:(event:MapClick)=>void):void;
  addControl(control:unknown):void;
  addSource(id:string, source:unknown):void;
  getSource(id:string): {setData:(data:unknown)=>void} | undefined;
  addLayer(layer:unknown):void;
  queryRenderedFeatures(point:unknown, options:unknown): {properties:{key:string; kind:string}}[];
  fitBounds(bounds:[Point,Point], options:unknown):void;
  easeTo(options:unknown):void;
  remove():void;
  resize():void;
}
interface Marker {
  setLngLat(point:Point):Marker;
  addTo(map:MapInstance):Marker;
  remove():void;
}
interface GL {
  Marker: new (options:{element:HTMLElement;anchor:'bottom'})=>Marker;
  Map: new (options:unknown)=>MapInstance;
  NavigationControl: new ()=>unknown;
  supported: ()=>boolean;
}
const token = import.meta.env.VITE_MAPBOX_ACCESS_TOKEN as string | undefined;
const cdn = 'https://api.mapbox.com/mapbox-gl-js/v3.25.0/mapbox-gl';
let pending: Promise<GL> | undefined;
function loadGL() {
  if (!pending) pending = new Promise<GL>((resolve,reject) => {
    const css = document.createElement('link');
    css.rel = 'stylesheet';
    css.href = cdn + '.css';
    const script = document.createElement('script');
    script.src = cdn + '.js';
    script.onload = () => resolve((window as unknown as {mapboxgl: GL}).mapboxgl);
    script.onerror = () => { pending = undefined; script.remove(); css.remove(); reject(); };
    document.head.append(css, script);
  });
  return pending;
}
function point(row:{latitude?:number|null; longitude?:number|null}): Point | undefined {
  return row.longitude != null && row.latitude != null ? [row.longitude, row.latitude] : undefined;
}
function motionDuration(): number {
  return typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 350;
}
function fit(map:MapInstance, rows: Props['stations']) {
  const points = rows.map(point).filter((p):p is Point => !!p);
  if (!points.length) return;
  const x = points.map(p=>p[0]), y = points.map(p=>p[1]);
  map.fitBounds([[Math.min(...x),Math.min(...y)],[Math.max(...x),Math.max(...y)]],
    {padding:55,maxZoom:14,duration:motionDuration()});
}
const feature = (coordinates:Point, kind:string, key:string, color:string, label:string, selected=false) =>
  ({type:'Feature',id:kind+key,geometry:{type:'Point',coordinates},properties:{kind,key,color,label,selected}});

type StationPinProps = {
  map: MapInstance;
  gl: GL;
  station: DistrictStationSummary;
  position: Point;
  selected: boolean;
  popupOpen: boolean;
  canCreateIncident?: boolean;
  onSelect: () => void;
  onClosePopup: () => void;
  onMoreInfo?: () => void;
  onNewIncident?: () => void;
};

function StationPin({
  map,
  gl,
  station,
  position,
  selected,
  popupOpen,
  canCreateIncident,
  onSelect,
  onClosePopup,
  onMoreInfo,
  onNewIncident,
}: StationPinProps) {
  const {lang} = useI18n();
  const [element] = useState(() => document.createElement('div'));
  const [lng, lat] = position;
  const name = lang === 'kn' && station.name_kn && !station.name_kn.includes('?')
    ? station.name_kn : station.name_en;
  const vacancies = Math.max(0, station.vacant);

  useEffect(() => {
    const marker = new gl.Marker({element, anchor:'bottom'}).setLngLat([lng,lat]).addTo(map);
    // Mapbox owns the wrapper's position. The button handles keyboard interaction.
    element.removeAttribute('role');
    element.removeAttribute('aria-label');
    element.removeAttribute('tabindex');
    return () => marker.remove();
  }, [gl, map, element, lng, lat]);

  useEffect(() => {
    element.style.zIndex = popupOpen ? '30' : selected ? '2' : '1';
  }, [element, selected, popupOpen]);

  return createPortal(
    <div className="relative">
      {popupOpen && (
        <div
          role="dialog"
          aria-label={`${name} summary`}
          onClick={(e) => e.stopPropagation()}
          onMouseDown={(e) => e.stopPropagation()}
          className="no-print absolute bottom-full left-1/2 -translate-x-1/2 mb-2.5 w-64 rounded-xl border border-slate-200 bg-white shadow-2xl p-3 text-left text-xs text-slate-700 pointer-events-auto"
        >
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <div className="flex items-center gap-1.5 font-bold text-navy-900">
                <Building2 className="w-3.5 h-3.5 text-navy-700 shrink-0" />
                <span className="truncate">{name}</span>
              </div>
              <div className="text-[11px] text-slate-500 mt-0.5 truncate">
                {station.code} · {station.subdivision_name}
              </div>
            </div>
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onClosePopup();
              }}
              aria-label="Close station popup"
              className="rounded p-1 text-slate-400 hover:text-slate-700 hover:bg-slate-100"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>

          <div className="grid grid-cols-2 gap-1.5 mt-2.5 bg-slate-50 border border-slate-100 rounded-lg p-2 tabular-nums">
            <div>
              <div className="text-[10px] uppercase text-slate-500">Strength</div>
              <div className="font-bold text-navy-900">
                {station.actual}
                <span className="text-[10px] font-normal text-slate-400">/{station.sanctioned}</span>
              </div>
            </div>
            <div>
              <div className="text-[10px] uppercase text-slate-500">
                {station.vacant < 0 ? 'Surplus' : 'Vacant'}
              </div>
              <div
                className={`font-bold ${
                  station.vacant > 5
                    ? 'text-rose-700'
                    : station.vacant > 0
                      ? 'text-amber-700'
                      : 'text-emerald-700'
                }`}
              >
                {Math.abs(station.vacant)}
              </div>
            </div>
            <div>
              <div className="text-[10px] uppercase text-slate-500">Active Incidents</div>
              <div
                className={`font-bold ${
                  (station.open_incident_count ?? 0) > 0 ? 'text-rose-700' : 'text-slate-700'
                }`}
              >
                {station.open_incident_count ?? 0}
              </div>
            </div>
            <div>
              <div className="text-[10px] uppercase text-slate-500">Unfilled / Drifts</div>
              <div className="font-bold text-navy-900">
                {station.deficit} /{' '}
                <span className={station.open_drifts > 0 ? 'text-rose-700' : 'text-emerald-700'}>
                  {station.open_drifts}
                </span>
              </div>
            </div>
          </div>

          <div className="mt-2.5 flex items-center gap-1.5">
            {onMoreInfo && (
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  onMoreInfo();
                }}
                className="flex-1 inline-flex items-center justify-center gap-1 rounded-md bg-navy-900 hover:bg-navy-800 text-white px-2.5 py-1.5 text-xs font-semibold transition-colors"
              >
                More Info
                <ChevronRight className="w-3.5 h-3.5" />
              </button>
            )}
            {canCreateIncident && onNewIncident && (
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  onClosePopup();
                  onNewIncident();
                }}
                className="inline-flex items-center justify-center gap-1 rounded-md border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 px-2 py-1.5 text-xs font-medium transition-colors"
                title="Record new incident at this station"
              >
                <Plus className="w-3.5 h-3.5" />
              </button>
            )}
          </div>
          <div className="w-2.5 h-2.5 bg-white border-r border-b border-slate-200 rotate-45 absolute left-1/2 -translate-x-1/2 -bottom-1.5" />
        </div>
      )}

      <button type="button" aria-pressed={selected}
        aria-label={name + ' · ' + vacancies + ' vacant posts'}
        className="group relative block rounded-full focus-visible:outline focus-visible:outline-2 focus-visible:outline-navy-900"
        onClick={event => {event.stopPropagation(); onSelect()}}>
        <svg aria-hidden="true" width="34" height="44" viewBox="0 0 34 44" className="drop-shadow-md">
          <path d="M17 42C14 38 1.5 25 1.5 17a15.5 15.5 0 1 1 31 0C32.5 25 20 38 17 42Z"
            fill={vacancies ? 'var(--status-warning)' : 'var(--status-success)'} stroke={selected ? 'var(--text-primary)' : 'var(--bg-surface)'} strokeWidth="2.5"/>
          <text x="17" y="21" textAnchor="middle" fill="white" fontSize="13" fontWeight="700">{vacancies}</text>
        </svg>
        {!popupOpen && (
          <span className={'absolute bottom-full left-1/2 -translate-x-1/2 mb-1 rounded bg-slate-900 text-white px-2 py-1 text-xs whitespace-nowrap pointer-events-none ' +
            (selected ? '' : 'hidden group-hover:block group-focus-visible:block')}>{name}</span>
        )}
      </button>
    </div>, element);
}

export default function DistrictMap(props:Props) {
  const host = useRef<HTMLDivElement>(null);
  const map = useRef<MapInstance>();
  const library = useRef<GL>();
  const latest = useRef(props);
  latest.current = props;
  const [ready,setReady] = useState(false);
  const [failed,setFailed] = useState(false);
  const [attempt,setAttempt] = useState(0);
  const [popupStationId, setPopupStationId] = useState<number | null>(null);

  useEffect(() => {
    if (props.picking) setPopupStationId(null);
  }, [props.picking]);

  useEffect(() => {
    if (popupStationId === null) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setPopupStationId(null);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [popupStationId]);
  useEffect(()=>{
    if (!token?.startsWith('pk.')) return;
    let disposed = false;
    let observer:ResizeObserver | undefined;
    setFailed(false);
    setReady(false);
    const timeout = setTimeout(()=>setFailed(true),15000);
    loadGL().then(gl=>{
      if (disposed || !host.current) return;
      if (!gl.supported()) throw Error();
      library.current=gl;
      const m = new gl.Map({container:host.current, accessToken:token,
        style:'mapbox://styles/mapbox/light-v11',center:[75.57,13.93],zoom:11});
      map.current=m;
      observer=new ResizeObserver(()=>m.resize());
      observer.observe(host.current);
      m.addControl(new gl.NavigationControl());
      m.on('error',()=>{if (!disposed) setFailed(true)});
      m.on('load',()=>{
        if (disposed) return;
        clearTimeout(timeout);
        m.addSource('operations',{type:'geojson',data:{type:'FeatureCollection',features:[]}});
        m.addLayer({id:'dots',type:'circle',source:'operations',paint:{
          'circle-radius':15,'circle-color':['get','color'],'circle-stroke-width':3,
          'circle-stroke-color':['case',['get','selected'],'#0f172a','#ffffff']}});
        m.addLayer({id:'numbers',type:'symbol',source:'operations',layout:{
          'text-field':['get','label'],'text-size':13,'text-allow-overlap':true},paint:{'text-color':'#ffffff'}});
        fit(m,latest.current.stations);
        setReady(true);
        m.on('click',e=>{
          const p=latest.current;
          if (p.picking) return p.pick([e.lngLat.lng,e.lngLat.lat]);
          const hit=m.queryRenderedFeatures(e.point,{layers:['dots']})[0]?.properties;
          if (hit?.kind==='incident') {
            setPopupStationId(null);
            p.selectIncident(hit.key);
          } else {
            setPopupStationId(null);
          }
        });
      });
    }).catch(()=>{if (!disposed) setFailed(true)});
    return ()=>{disposed=true;clearTimeout(timeout);observer?.disconnect();map.current?.remove();map.current=undefined};
  },[attempt]);

  const {stations,incidents,selected,pin,focus}=props;
  useEffect(()=>{
    if (!ready) return;
    const features: ReturnType<typeof feature>[] = [];
    for (const item of incidents) {
      const xy=point(item);
      if (xy) features.push(feature(xy,'incident',item.id,'#be123c','!',item.id===focus?.id));
    }
    if (pin) features.push(feature(pin,'pin','','#1d4ed8','+'));
    map.current?.getSource('operations')?.setData({type:'FeatureCollection',features});
  },[ready,stations,incidents,selected,pin,focus]);
  const target=point(focus ?? {}) ?? point(stations.find(s=>s.station_id===selected) ?? {});
  useEffect(()=>{
    if (ready && target) map.current?.easeTo({center:target,duration:motionDuration()});
  },[ready,selected,focus?.id,target?.[0],target?.[1]]);

  if (!token?.startsWith('pk.')) return <p className="rounded-lg border bg-slate-50 p-5">
    Map unavailable. Set VITE_MAPBOX_ACCESS_TOKEN to a public Mapbox token and restart Vite. The station list remains available.</p>;
  return <div className="relative">
    <div ref={host} aria-label="District map" className="h-80 md:h-[420px] rounded-lg bg-slate-100"/>
    {ready && stations.map(station => {
      const position = point(station);
      if (!position || !map.current || !library.current) return null;
      return <StationPin key={station.station_id} map={map.current} gl={library.current}
        station={station} position={position} selected={selected===station.station_id}
        popupOpen={!props.picking && popupStationId === station.station_id}
        canCreateIncident={props.canCreateIncident}
        onSelect={() => {
          if (props.picking) {
            props.pick(position);
          } else {
            props.selectStation(station.station_id);
            setPopupStationId(station.station_id);
          }
        }}
        onClosePopup={() => setPopupStationId(null)}
        onMoreInfo={props.onMoreInfo ? () => props.onMoreInfo!(station) : undefined}
        onNewIncident={props.onNewIncident ? () => props.onNewIncident!(station) : undefined}/>;
    })}
    <button type="button" className="absolute left-3 top-3 rounded bg-white border border-slate-200 px-3 min-h-[36px] text-xs font-semibold text-navy-900 shadow" onClick={()=>map.current && fit(map.current,stations)}>Fit stations</button>
    {failed && <div role="alert" className="absolute inset-x-2 bottom-9 bg-white p-3 shadow">
      Map tiles unavailable. <button className="underline" onClick={()=>setAttempt(v=>v+1)}>Retry map</button></div>}
    <p className="py-2 text-xs">Numbers show vacant posts · Green 0 · Amber shortage · Red ! active incident</p>
  </div>;
}
