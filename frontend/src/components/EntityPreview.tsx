import React, { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Building2, ChevronRight, MapPin, Shield, User } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import {
  useEntityInspector,
  type StationPreviewData,
} from '../context/EntityInspectorContext';
import { useI18n } from '../i18n';
import type { Personnel } from '../types/api';
import { Badge, type BadgeTone } from './ui';

const OPEN_DELAY_MS = 180;
const CLOSE_DELAY_MS = 150;
const CARD_WIDTH = 288;

function statusTone(status?: string): BadgeTone {
  switch (status) {
    case 'AVAILABLE':
      return 'success';
    case 'ACTIVE_DUTY':
      return 'navy';
    case 'ABSENT':
      return 'danger';
    case 'POST_NIGHT_REST':
    case 'W_OFF':
    case 'C_OFF':
    case 'CL':
    case 'EL':
      return 'warning';
    case 'TRAINING':
    case 'OOD':
    case 'SPL_DUTY':
      return 'info';
    default:
      return 'neutral';
  }
}

function useHoverPopover() {
  const triggerRef = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ top: number; left: number; placement: 'bottom' | 'top' }>({
    top: 0,
    left: 0,
    placement: 'bottom',
  });
  const openTimer = useRef<number | null>(null);
  const closeTimer = useRef<number | null>(null);

  const clearTimers = useCallback(() => {
    if (openTimer.current !== null) {
      window.clearTimeout(openTimer.current);
      openTimer.current = null;
    }
    if (closeTimer.current !== null) {
      window.clearTimeout(closeTimer.current);
      closeTimer.current = null;
    }
  }, []);

  const computePos = useCallback(() => {
    const el = triggerRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const spaceBelow = vh - rect.bottom;
    const placement: 'bottom' | 'top' = spaceBelow < 220 && rect.top > 220 ? 'top' : 'bottom';
    const rawLeft = rect.left + rect.width / 2 - CARD_WIDTH / 2;
    const left = Math.max(12, Math.min(vw - CARD_WIDTH - 12, rawLeft));
    const top = placement === 'bottom' ? rect.bottom + 8 : rect.top - 8;
    setPos({ top, left, placement });
  }, []);

  const scheduleOpen = useCallback(() => {
    clearTimers();
    openTimer.current = window.setTimeout(() => {
      computePos();
      setOpen(true);
    }, OPEN_DELAY_MS);
  }, [clearTimers, computePos]);

  const scheduleClose = useCallback(() => {
    clearTimers();
    closeTimer.current = window.setTimeout(() => {
      setOpen(false);
    }, CLOSE_DELAY_MS);
  }, [clearTimers]);

  const keepOpen = useCallback(() => {
    if (closeTimer.current !== null) {
      window.clearTimeout(closeTimer.current);
      closeTimer.current = null;
    }
  }, []);

  const closeNow = useCallback(() => {
    clearTimers();
    setOpen(false);
  }, [clearTimers]);

  useEffect(() => {
    if (!open) return;
    const onScrollOrResize = () => computePos();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') closeNow();
    };
    window.addEventListener('scroll', onScrollOrResize, true);
    window.addEventListener('resize', onScrollOrResize);
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('scroll', onScrollOrResize, true);
      window.removeEventListener('resize', onScrollOrResize);
      window.removeEventListener('keydown', onKey);
    };
  }, [open, computePos, closeNow]);

  useEffect(() => clearTimers, [clearTimers]);

  return { triggerRef, open, pos, scheduleOpen, scheduleClose, keepOpen, closeNow };
}

export interface PersonnelLinkProps {
  personnelId?: string | null;
  label: React.ReactNode;
  seed?: Partial<Personnel>;
  className?: string;
  stopPropagation?: boolean;
}

export const PersonnelLink: React.FC<PersonnelLinkProps> = ({
  personnelId,
  label,
  seed,
  className = '',
  stopPropagation = false,
}) => {
  const { user } = useAuth();
  const { lang } = useI18n();
  const { openPersonnel, fetchPersonnelPreview, getStationName } = useEntityInspector();
  const { triggerRef, open, pos, scheduleOpen, scheduleClose, keepOpen, closeNow } = useHoverPopover();
  const [data, setData] = useState<Partial<Personnel> | null>(seed ?? null);
  const [loading, setLoading] = useState(false);

  const canInspect =
    Boolean(personnelId) &&
    (user?.role !== 'PERSONNEL' || user?.personnel_id === personnelId);

  useEffect(() => {
    if (!open || !canInspect || !personnelId) return;
    let alive = true;
    setLoading(!seed?.name_en);
    void fetchPersonnelPreview(personnelId, seed).then((res) => {
      if (!alive) return;
      if (res) setData(res);
      setLoading(false);
    });
    return () => {
      alive = false;
    };
  }, [open, canInspect, personnelId, seed, fetchPersonnelPreview]);

  if (!canInspect || !personnelId) {
    return <span className={className}>{label}</span>;
  }

  const displayName =
    lang === 'kn' && data?.name_kn && !data.name_kn.includes('?')
      ? data.name_kn
      : data?.name_en ?? (typeof label === 'string' ? label : personnelId);

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        onMouseEnter={scheduleOpen}
        onMouseLeave={scheduleClose}
        onFocus={scheduleOpen}
        onBlur={scheduleClose}
        onClick={(e) => {
          if (stopPropagation) e.stopPropagation();
          closeNow();
          openPersonnel(personnelId, data ?? seed);
        }}
        className={`inline text-left font-medium text-inherit hover:text-navy-800 hover:underline decoration-dotted decoration-navy-400 underline-offset-2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-navy-700 rounded-sm cursor-pointer transition-colors ${className}`}
      >
        {label}
      </button>

      {open &&
        createPortal(
          <div
            role="tooltip"
            onMouseEnter={keepOpen}
            onMouseLeave={scheduleClose}
            style={{
              position: 'fixed',
              left: pos.left,
              top: pos.top,
              width: CARD_WIDTH,
              transform: pos.placement === 'top' ? 'translateY(-100%)' : undefined,
            }}
            className="no-print z-[60] rounded-xl border border-slate-200 bg-white shadow-xl p-3 text-xs text-slate-700 animate-in fade-in duration-100"
          >
            {loading && !data?.name_en ? (
              <div className="py-3 text-center text-slate-500">Loading officer preview…</div>
            ) : (
              <div className="space-y-2.5">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <User className="w-3.5 h-3.5 text-navy-700 shrink-0" />
                      <span className="font-bold text-navy-900 truncate">{displayName}</span>
                    </div>
                    <div className="text-[11px] text-slate-500 mt-0.5 tabular-nums">
                      {data?.rank ? `${data.rank}` : 'Officer'}
                      {data?.belt_no ? ` · Belt ${data.belt_no}` : ''}
                      {data?.station_id ? ` · ${getStationName(data.station_id, lang)}` : ''}
                    </div>
                  </div>
                  {data?.current_status && (
                    <Badge tone={statusTone(data.current_status)}>
                      {data.current_status.replace(/_/g, ' ')}
                    </Badge>
                  )}
                </div>

                <div className="grid grid-cols-2 gap-1.5 bg-slate-50 border border-slate-100 rounded-lg p-2 tabular-nums">
                  <div>
                    <div className="text-[10px] uppercase tracking-wide text-slate-500">28-Day Load</div>
                    <div className="font-bold text-navy-900">
                      {typeof data?.su_28d === 'number' ? data.su_28d.toFixed(1) : '—'}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] uppercase tracking-wide text-slate-500">Night Shifts</div>
                    <div className="font-bold text-navy-900">
                      {typeof data?.nights_28d === 'number' ? data.nights_28d : '—'}
                    </div>
                  </div>
                </div>

                {(data?.pinned_post || (data?.skills && data.skills.length > 0)) && (
                  <div className="flex flex-wrap gap-1">
                    {data.pinned_post && (
                      <Badge tone="brass">
                        <Shield className="w-2.5 h-2.5" />
                        Pin: {data.pinned_post}
                      </Badge>
                    )}
                    {(data.skills ?? []).slice(0, 4).map((sk) => (
                      <Badge key={sk} tone="neutral">
                        {sk}
                      </Badge>
                    ))}
                  </div>
                )}

                <div className="pt-1.5 border-t border-slate-100 flex items-center justify-between text-[11px] font-semibold text-navy-700">
                  <span>Click for full profile & ledger</span>
                  <ChevronRight className="w-3.5 h-3.5" />
                </div>
              </div>
            )}
          </div>,
          document.body,
        )}
    </>
  );
};

export interface StationLinkProps {
  stationId?: number | null;
  label: React.ReactNode;
  seed?: Partial<StationPreviewData>;
  className?: string;
  stopPropagation?: boolean;
}

export const StationLink: React.FC<StationLinkProps> = ({
  stationId,
  label,
  seed,
  className = '',
  stopPropagation = false,
}) => {
  const { lang } = useI18n();
  const { openStation, fetchStationPreview } = useEntityInspector();
  const { triggerRef, open, pos, scheduleOpen, scheduleClose, keepOpen, closeNow } = useHoverPopover();
  const [data, setData] = useState<Partial<StationPreviewData> | null>(seed ?? null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!open || !stationId) return;
    let alive = true;
    setLoading(!seed?.name_en);
    void fetchStationPreview(stationId, seed).then((res) => {
      if (!alive) return;
      if (res) setData(res);
      setLoading(false);
    });
    return () => {
      alive = false;
    };
  }, [open, stationId, seed, fetchStationPreview]);

  if (!stationId) {
    return <span className={className}>{label}</span>;
  }

  const displayName =
    lang === 'kn' && data?.name_kn && !data.name_kn.includes('?')
      ? data.name_kn
      : data?.name_en ?? (typeof label === 'string' ? label : `Station #${stationId}`);
  const vacant = data?.vacant ?? 0;

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        onMouseEnter={scheduleOpen}
        onMouseLeave={scheduleClose}
        onFocus={scheduleOpen}
        onBlur={scheduleClose}
        onClick={(e) => {
          if (stopPropagation) e.stopPropagation();
          closeNow();
          openStation(stationId, data ?? seed);
        }}
        className={`inline text-left font-medium text-inherit hover:text-navy-800 hover:underline decoration-dotted decoration-navy-400 underline-offset-2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-navy-700 rounded-sm cursor-pointer transition-colors ${className}`}
      >
        {label}
      </button>

      {open &&
        createPortal(
          <div
            role="tooltip"
            onMouseEnter={keepOpen}
            onMouseLeave={scheduleClose}
            style={{
              position: 'fixed',
              left: pos.left,
              top: pos.top,
              width: CARD_WIDTH,
              transform: pos.placement === 'top' ? 'translateY(-100%)' : undefined,
            }}
            className="no-print z-[60] rounded-xl border border-slate-200 bg-white shadow-xl p-3 text-xs text-slate-700"
          >
            {loading && !data?.name_en ? (
              <div className="py-3 text-center text-slate-500">Loading station preview…</div>
            ) : (
              <div className="space-y-2.5">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <Building2 className="w-3.5 h-3.5 text-navy-700 shrink-0" />
                      <span className="font-bold text-navy-900 truncate">{displayName}</span>
                    </div>
                    <div className="text-[11px] text-slate-500 mt-0.5 flex items-center gap-1">
                      {data?.code && <span className="font-mono">{data.code}</span>}
                      {data?.subdivision_name && (
                        <>
                          <span>·</span>
                          <MapPin className="w-2.5 h-2.5" />
                          <span className="truncate">{data.subdivision_name}</span>
                        </>
                      )}
                    </div>
                  </div>
                  <Badge tone={vacant > 5 ? 'danger' : vacant > 0 ? 'warning' : 'success'}>
                    {vacant < 0 ? `${Math.abs(vacant)} surplus` : `${vacant} vacant`}
                  </Badge>
                </div>

                <div className="grid grid-cols-3 gap-1.5 bg-slate-50 border border-slate-100 rounded-lg p-2 tabular-nums text-center">
                  <div>
                    <div className="text-[10px] uppercase text-slate-500">Actual</div>
                    <div className="font-bold text-navy-900">
                      {data?.actual ?? '—'}
                      <span className="text-[10px] font-normal text-slate-400">
                        /{data?.sanctioned ?? '—'}
                      </span>
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] uppercase text-slate-500">Mismatches</div>
                    <div
                      className={`font-bold ${(data?.open_drifts ?? 0) > 0 ? 'text-rose-700' : 'text-emerald-700'}`}
                    >
                      {data?.open_drifts ?? 0}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] uppercase text-slate-500">Fairness</div>
                    <div className="font-bold text-navy-900">
                      {typeof data?.gini === 'number' ? data.gini.toFixed(2) : '—'}
                    </div>
                  </div>
                </div>

                {(typeof data?.open_incident_count === 'number' || typeof data?.deficit === 'number') && (
                  <div className="flex flex-wrap gap-1.5 text-[11px]">
                    {typeof data.open_incident_count === 'number' && (
                      <Badge tone={data.open_incident_count > 0 ? 'danger' : 'neutral'}>
                        {data.open_incident_count} active incident{data.open_incident_count === 1 ? '' : 's'}
                      </Badge>
                    )}
                    {typeof data.deficit === 'number' && data.deficit > 0 && (
                      <Badge tone="warning">{data.deficit} unfilled</Badge>
                    )}
                  </div>
                )}

                <div className="pt-1.5 border-t border-slate-100 flex items-center justify-between text-[11px] font-semibold text-navy-700">
                  <span>Click for station details & roster</span>
                  <ChevronRight className="w-3.5 h-3.5" />
                </div>
              </div>
            )}
          </div>,
          document.body,
        )}
    </>
  );
};
