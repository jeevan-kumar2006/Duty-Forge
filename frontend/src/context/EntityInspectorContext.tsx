import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../api/client';
import { useAuth } from './AuthContext';
import type {
  DistrictStationSummary,
  Personnel,
  Station,
  StationOverview,
  StationStrengthDetail,
} from '../types/api';

export interface StationPreviewData {
  station_id: number;
  code?: string;
  name_en: string;
  name_kn?: string;
  subdivision_name?: string;
  sanctioned: number;
  actual: number;
  vacant: number;
  available?: number;
  deployed?: number | null;
  deficit?: number;
  gini?: number;
  open_drifts: number;
  open_incident_count?: number;
  auxiliary_hg?: number;
  latest_roster_state?: string | null;
}

export type InspectorTarget =
  | { kind: 'personnel'; id: string; seed?: Partial<Personnel> }
  | { kind: 'station'; id: number; seed?: Partial<StationPreviewData> };

interface CacheEntry<T> {
  data: T;
  expiresAt: number;
}

const CACHE_TTL_MS = 60_000;

interface EntityInspectorContextValue {
  current: InspectorTarget | null;
  canGoBack: boolean;
  stations: Station[];
  openPersonnel: (id: string, seed?: Partial<Personnel>) => void;
  openStation: (id: number, seed?: Partial<StationPreviewData>) => void;
  goBack: () => void;
  close: () => void;
  fetchPersonnelPreview: (id: string, seed?: Partial<Personnel>) => Promise<Personnel | null>;
  fetchStationPreview: (id: number, seed?: Partial<StationPreviewData>) => Promise<StationPreviewData | null>;
  getStationName: (stationId: number, lang?: 'en' | 'kn') => string;
  openStationBoard?: (stationId: number) => void;
}

const EntityInspectorContext = createContext<EntityInspectorContextValue | null>(null);

export const EntityInspectorProvider: React.FC<{
  stations: Station[];
  onOpenStationBoard?: (stationId: number) => void;
  children: React.ReactNode;
}> = ({ stations, onOpenStationBoard, children }) => {
  const { user } = useAuth();
  const [stack, setStack] = useState<InspectorTarget[]>([]);

  const personnelCache = useRef(new Map<string, CacheEntry<Personnel>>());
  const personnelInFlight = useRef(new Map<string, Promise<Personnel | null>>());
  const stationCache = useRef(new Map<number, CacheEntry<StationPreviewData>>());
  const stationInFlight = useRef(new Map<number, Promise<StationPreviewData | null>>());

  const clearCaches = useCallback(() => {
    personnelCache.current.clear();
    stationCache.current.clear();
  }, []);

  useEffect(() => {
    clearCaches();
    setStack([]);
  }, [user?.id, clearCaches]);

  useEffect(() => {
    const onRefresh = () => clearCaches();
    window.addEventListener('df:refresh', onRefresh);
    return () => window.removeEventListener('df:refresh', onRefresh);
  }, [clearCaches]);

  const openPersonnel = useCallback(
    (id: string, seed?: Partial<Personnel>) => {
      if (!id) return;
      if (user?.role === 'PERSONNEL' && user.personnel_id !== id) return;
      setStack((prev) => {
        const top = prev[prev.length - 1];
        if (top?.kind === 'personnel' && top.id === id) return prev;
        return [...prev, { kind: 'personnel', id, seed }];
      });
    },
    [user?.role, user?.personnel_id],
  );

  const openStation = useCallback((id: number, seed?: Partial<StationPreviewData>) => {
    if (!id) return;
    setStack((prev) => {
      const top = prev[prev.length - 1];
      if (top?.kind === 'station' && top.id === id) return prev;
      return [...prev, { kind: 'station', id, seed }];
    });
  }, []);

  const goBack = useCallback(() => {
    setStack((prev) => (prev.length > 1 ? prev.slice(0, -1) : []));
  }, []);

  const close = useCallback(() => {
    setStack([]);
  }, []);

  const fetchPersonnelPreview = useCallback(
    async (id: string, seed?: Partial<Personnel>): Promise<Personnel | null> => {
      if (!id) return null;
      if (user?.role === 'PERSONNEL' && user.personnel_id !== id) return null;

      const now = Date.now();
      const cached = personnelCache.current.get(id);
      if (cached && cached.expiresAt > now) return cached.data;

      const existing = personnelInFlight.current.get(id);
      if (existing) return existing;

      const req = api
        .getPersonnelById(id)
        .then((data) => {
          const merged: Personnel = { ...seed, ...data } as Personnel;
          personnelCache.current.set(id, { data: merged, expiresAt: Date.now() + CACHE_TTL_MS });
          return merged;
        })
        .catch(() => {
          if (seed && seed.name_en) {
            return seed as Personnel;
          }
          return null;
        })
        .finally(() => {
          personnelInFlight.current.delete(id);
        });

      personnelInFlight.current.set(id, req);
      return req;
    },
    [user?.role, user?.personnel_id],
  );

  const fetchStationPreview = useCallback(
    async (id: number, seed?: Partial<StationPreviewData>): Promise<StationPreviewData | null> => {
      if (!id) return null;
      const now = Date.now();
      const cached = stationCache.current.get(id);
      if (cached && cached.expiresAt > now) {
        return seed ? { ...cached.data, ...seed } : cached.data;
      }

      // If seed already has full district summary metrics, cache and return immediately
      if (
        seed &&
        typeof seed.sanctioned === 'number' &&
        typeof seed.actual === 'number' &&
        typeof seed.vacant === 'number' &&
        typeof seed.open_drifts === 'number' &&
        seed.name_en
      ) {
        const ready = seed as StationPreviewData;
        stationCache.current.set(id, { data: ready, expiresAt: now + CACHE_TTL_MS });
        return ready;
      }

      const existing = stationInFlight.current.get(id);
      if (existing) return existing;

      const req = Promise.allSettled([api.getStationOverview(id), api.getStationStrength(id)])
        .then(([ovRes, strRes]) => {
          const ov: StationOverview | null = ovRes.status === 'fulfilled' ? ovRes.value : null;
          const str: StationStrengthDetail | null = strRes.status === 'fulfilled' ? strRes.value : null;
          const stMeta = stations.find((s) => s.id === id);

          if (!ov && !str && !stMeta && !seed) return null;

          const data: StationPreviewData = {
            station_id: id,
            code: seed?.code ?? str?.station_code ?? stMeta?.code,
            name_en: seed?.name_en ?? ov?.name_en ?? str?.name_en ?? stMeta?.name_en ?? `Station #${id}`,
            name_kn: seed?.name_kn ?? ov?.name_kn ?? str?.name_kn ?? stMeta?.name_kn,
            subdivision_name: seed?.subdivision_name ?? stMeta?.subdivision_name,
            sanctioned: seed?.sanctioned ?? str?.sanctioned_total ?? 0,
            actual: seed?.actual ?? str?.actual_total ?? ov?.actual_regular ?? 0,
            vacant: seed?.vacant ?? str?.vacant_total ?? 0,
            available: seed?.available,
            deployed: seed?.deployed,
            deficit: seed?.deficit,
            gini: seed?.gini ?? ov?.gini,
            open_drifts: seed?.open_drifts ?? ov?.open_drifts ?? 0,
            open_incident_count: seed?.open_incident_count,
            auxiliary_hg: ov?.auxiliary_hg ?? str?.auxiliary_hg_count,
            latest_roster_state: ov?.latest_roster?.state ?? null,
          };
          stationCache.current.set(id, { data, expiresAt: Date.now() + CACHE_TTL_MS });
          return data;
        })
        .finally(() => {
          stationInFlight.current.delete(id);
        });

      stationInFlight.current.set(id, req);
      return req;
    },
    [stations],
  );

  const getStationName = useCallback(
    (stationId: number, lang: 'en' | 'kn' = 'en') => {
      const st = stations.find((s) => s.id === stationId);
      if (!st) return `Station #${stationId}`;
      return lang === 'kn' && st.name_kn && !st.name_kn.includes('?') ? st.name_kn : st.name_en;
    },
    [stations],
  );

  const value = useMemo<EntityInspectorContextValue>(
    () => ({
      current: stack.length > 0 ? stack[stack.length - 1] : null,
      canGoBack: stack.length > 1,
      stations,
      openPersonnel,
      openStation,
      goBack,
      close,
      fetchPersonnelPreview,
      fetchStationPreview,
      getStationName,
      openStationBoard: onOpenStationBoard,
    }),
    [
      stack,
      stations,
      openPersonnel,
      openStation,
      goBack,
      close,
      fetchPersonnelPreview,
      fetchStationPreview,
      getStationName,
      onOpenStationBoard,
    ],
  );

  return (
    <EntityInspectorContext.Provider value={value}>
      {children}
    </EntityInspectorContext.Provider>
  );
};

export function useEntityInspector(): EntityInspectorContextValue {
  const ctx = useContext(EntityInspectorContext);
  if (!ctx) {
    throw new Error('useEntityInspector must be used within EntityInspectorProvider');
  }
  return ctx;
}

export function summaryToPreviewSeed(s: DistrictStationSummary): Partial<StationPreviewData> {
  return {
    station_id: s.station_id,
    code: s.code,
    name_en: s.name_en,
    name_kn: s.name_kn,
    subdivision_name: s.subdivision_name,
    sanctioned: s.sanctioned,
    actual: s.actual,
    vacant: s.vacant,
    available: s.available,
    deployed: s.deployed,
    deficit: s.deficit,
    gini: s.gini,
    open_drifts: s.open_drifts,
    open_incident_count: s.open_incident_count,
  };
}
