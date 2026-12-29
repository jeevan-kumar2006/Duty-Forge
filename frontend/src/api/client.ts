import type {
  TokenResponse,
  Station,
  StationBoard,
  Personnel,
  PersonnelLedger,
  RuleConfig,
  DutyTemplate,
  ContinuityPin,
  Roster,
  CandidateOption,
  LeaveRequest,
  LeaveBalance,
  ShockwaveReport,
  DominoPlan,
  DistrictStationSummary,
  ShortageRow,
  HarvestPlan,
  ForensicBurdenPoint,
  ReasonCluster,
  ForensicFlag,
  ReportJob,
  AuditEntry,
  AuditVerifyResult,
  NotificationItem,
  BroadcastItem,
  MyDutyItem,
  DriftFlag,
  OverrideAction,
  DutyStatus,
  AuthUser,
  BoardBucketGroup,
  RankStrength,
  Rank,
} from '../types/api';
import {
  DEMO_USERS,
  DEMO_STATIONS,
  DEMO_VINOBANAGAR_BOARD,
  DEMO_PERSONNEL,
  DEMO_TEMPLATES,
  DEMO_PINS,
  DEMO_ROSTER,
  DEMO_CANDIDATES,
  DEMO_LEAVES,
  DEMO_DOMINO_PLAN,
  DEMO_DISTRICT_SUMMARY,
  DEMO_SHORTAGES,
  DEMO_HARVEST_PLAN,
  DEMO_FORENSICS_BURDEN,
  DEMO_REASON_CLUSTERS,
  DEMO_FORENSIC_FLAGS,
  DEMO_AUDIT,
  DEMO_AUDIT_VERIFY,
  DEMO_NOTIFICATIONS,
  DEMO_BROADCASTS,
  DEMO_MY_DUTIES,
  DEMO_LEAVE_BALANCES,
  DEMO_LEDGER,
  DEFAULT_RULE_CONFIG,
} from './demoData';

// ── Response normalizers (backend OpenAPI shape → frontend view models) ─────

const REGULAR_RANKS: Exclude<Rank, 'HG'>[] = ['PI', 'PSI', 'ASI', 'HC', 'PC'];

function normalizeUser(raw: Record<string, unknown>): AuthUser {
  const stationIds = Array.isArray(raw.station_ids) ? (raw.station_ids as number[]) : [];
  const subdivisionIds = Array.isArray(raw.subdivision_ids) ? (raw.subdivision_ids as number[]) : [];
  const districtIds = Array.isArray(raw.district_ids) ? (raw.district_ids as number[]) : [];
  const displayName =
    (typeof raw.display_name === 'string' && raw.display_name) ||
    (typeof raw.name_en === 'string' && raw.name_en) ||
    String(raw.username ?? '');
  return {
    id: String(raw.id ?? ''),
    username: String(raw.username ?? ''),
    role: raw.role as AuthUser['role'],
    name_en: displayName,
    name_kn: typeof raw.name_kn === 'string' ? raw.name_kn : displayName,
    station_id: typeof raw.station_id === 'number' ? raw.station_id : stationIds[0] ?? null,
    subdivision_id:
      typeof raw.subdivision_id === 'number' ? raw.subdivision_id : subdivisionIds[0] ?? null,
    district_id: typeof raw.district_id === 'number' ? raw.district_id : districtIds[0] ?? null,
    personnel_id: typeof raw.personnel_id === 'string' ? raw.personnel_id : null,
    acting_for: typeof raw.acting_for === 'string' ? raw.acting_for : null,
    acting_for_name: typeof raw.acting_for_name === 'string' ? raw.acting_for_name : null,
  };
}

function normalizeTokenResponse(raw: Record<string, unknown>): TokenResponse {
  return {
    access_token: String(raw.access_token ?? ''),
    refresh_token: String(raw.refresh_token ?? ''),
    token_type: String(raw.token_type ?? 'bearer'),
    user: normalizeUser((raw.user ?? {}) as Record<string, unknown>),
  };
}

function toChips(items: unknown): BoardBucketGroup['chips'] {
  if (!Array.isArray(items)) return [];
  return items.map((it, idx) => {
    const o = (it ?? {}) as Record<string, unknown>;
    return {
      id: String(o.id ?? o.assignment_id ?? `c-${idx}`),
      label: String(o.label ?? o.belt_no ?? o.id ?? ''),
      detail:
        (typeof o.location === 'string' && o.location) ||
        (typeof o.detail === 'string' && o.detail) ||
        undefined,
      dual_charge: Boolean(o.dual_charge),
      pinned: Boolean(o.pinned),
      partner: typeof o.partner === 'string' ? o.partner : undefined,
      status: typeof o.status === 'string' ? (o.status as DutyStatus) : undefined,
      drift: typeof o.drift === 'string' ? o.drift : undefined,
    };
  });
}

function groupByTplOrRank(
  items: unknown,
  keyFn: (o: Record<string, unknown>) => { key: string; label_en: string; label_kn: string },
): BoardBucketGroup[] {
  if (!Array.isArray(items)) return [];
  const map = new Map<string, BoardBucketGroup>();
  for (let i = 0; i < items.length; i++) {
    const o = (items[i] ?? {}) as Record<string, unknown>;
    const { key, label_en, label_kn } = keyFn(o);
    if (!map.has(key)) {
      map.set(key, { label_en, label_kn, chips: [] });
    }
    map.get(key)!.chips.push(...toChips([o]));
  }
  return Array.from(map.values());
}

function normalizeBoard(raw: Record<string, unknown>): StationBoard {
  // If already in normalized frontend array format, return as-is
  if (Array.isArray(raw.strength) && Array.isArray(raw.cases)) {
    return raw as unknown as StationBoard;
  }

  const st = (raw.station ?? {}) as Record<string, unknown>;
  const strMap = (raw.strength ?? {}) as Record<string, Record<string, number>>;
  const strength: RankStrength[] = REGULAR_RANKS.map((rank) => {
    const sanctioned = Number(strMap.sanctioned?.[rank] ?? 0);
    const actual = Number(strMap.actual?.[rank] ?? 0);
    const ood = Number(strMap.ood?.[rank] ?? 0);
    const vacant = Number(strMap.vacant?.[rank] ?? sanctioned - actual);
    const present = Number(strMap.present?.[rank] ?? actual - ood);
    return {
      rank,
      sanctioned,
      actual,
      ood,
      vacant,
      present,
      available: present,
      deployed: Math.max(0, actual - ood),
    };
  });

  const casesDict = (raw.cases ?? {}) as Record<string, number>;
  const cases: StationBoard['cases'] = (['FIR', 'UDR', 'KP_ACT', 'DP', 'FA'] as const).map(
    (head) => ({ head, n: Number(casesDict[head] ?? 0) }),
  );

  const sup = (raw.supervision ?? {}) as Record<string, unknown>;
  const piObj = sup.pi as Record<string, unknown> | null;
  const actingObj = sup.acting_psi as Record<string, unknown> | null;

  const leaveDict = (raw.leave ?? {}) as Record<string, unknown[]>;
  const onLeave: BoardBucketGroup[] = [
    { label_en: 'W/OFF', label_kn: 'W/OFF', chips: toChips(leaveDict.W_OFF) },
    { label_en: 'ABSENT', label_kn: 'ಗೈರು (ABSENT)', chips: toChips(leaveDict.ABSENT) },
    { label_en: 'CL', label_kn: 'CL', chips: toChips(leaveDict.CL) },
    { label_en: 'EL', label_kn: 'EL', chips: toChips(leaveDict.EL) },
    { label_en: 'C-OFF', label_kn: 'C-OFF', chips: toChips(leaveDict.C_OFF) },
    { label_en: 'COM/Leave', label_kn: 'COM/Leave', chips: toChips(leaveDict.COM_LEAVE) },
  ];

  const rollcallPool = groupByTplOrRank(raw.rollcall_pool, (o) => {
    const r = String(o.rank ?? 'PC');
    return { key: r, label_en: r, label_kn: r };
  });

  const nightGroups = groupByTplOrRank(raw.night_duty, (o) => ({
    key: String(o.tpl_code ?? 'NIGHT'),
    label_en: String(o.tpl_name_en ?? o.tpl_code ?? 'Night Duty'),
    label_kn: String(o.tpl_name_kn ?? o.tpl_name_en ?? o.tpl_code ?? 'ರಾತ್ರಿ ಕರ್ತವ್ಯ'),
  }));
  const awayGroups = groupByTplOrRank(raw.away_and_night_status, (o) => {
    const stCode = String(o.status ?? 'AWAY');
    return { key: `st-${stCode}`, label_en: stCode.replace(/_/g, ' '), label_kn: stCode.replace(/_/g, ' ') };
  });

  const dayGroups = groupByTplOrRank(raw.day_duty, (o) => ({
    key: String(o.tpl_code ?? 'DAY'),
    label_en: String(o.tpl_name_en ?? o.tpl_code ?? 'Day Duty'),
    label_kn: String(o.tpl_name_kn ?? o.tpl_name_en ?? o.tpl_code ?? 'ಹಗಲು ಕರ್ತವ್ಯ'),
  }));

  const auxHgRaw = Array.isArray(raw.auxiliary_hg) ? (raw.auxiliary_hg as Record<string, unknown>[]) : [];
  const aux_hg = auxHgRaw.map((h) => ({
    label: String(h.label ?? h.belt_no ?? 'HG'),
    assignment: String(h.tpl_name_en ?? h.status ?? 'Auxiliary Pool'),
    paired_with: typeof h.partner === 'string' ? h.partner : undefined,
    status: String(h.status ?? 'AVAILABLE'),
  }));

  const cons = (raw.conservation ?? {}) as Record<string, unknown>;
  const rawDrifts = Array.isArray(raw.drifts) ? (raw.drifts as Record<string, unknown>[]) : [];
  const drifts: DriftFlag[] = rawDrifts
    .filter((d) => !d.resolved)
    .map((d, idx) => {
      const detailObj =
        d.detail && typeof d.detail === 'object' ? (d.detail as Record<string, unknown>) : null;
      const detailText =
        typeof d.detail === 'string'
          ? d.detail
          : String(detailObj?.message ?? detailObj?.rule ?? d.kind ?? '');
      return {
        id: Number(d.id ?? idx + 1),
        code: String(d.code ?? `D${idx + 1}`),
        station_id: Number(st.id ?? 1),
        block_start: String(raw.on_date ?? '2026-07-28') + 'T08:00:00Z',
        kind: (d.kind as DriftFlag['kind']) ?? 'MISSING',
        personnel_id: typeof d.personnel_id === 'string' ? d.personnel_id : null,
        officer_label: String(d.label ?? d.personnel_id ?? d.code ?? ''),
        rule_hit: String(detailObj?.rule ?? d.kind ?? ''),
        detail_en: detailText,
        detail_kn: detailText,
        suggested_action: String(detailObj?.fix ?? 'Resolve in Station Drift Panel.'),
      };
    });

  return {
    station_id: Number(st.id ?? raw.station_id ?? 1),
    station_code: String(st.code ?? 'VNGR'),
    station_name_en: String(st.name_en ?? ''),
    station_name_kn: String(st.name_kn ?? st.name_en ?? ''),
    date: String(raw.on_date ?? raw.date ?? '2026-07-28'),
    strength,
    cases,
    supervision: {
      pi: piObj ? String(piObj.label ?? piObj.name_en ?? '—') : String(sup.pi ?? '—'),
      station_charge: actingObj
        ? String(actingObj.label ?? actingObj.name_en ?? '—')
        : String(sup.note ?? '—'),
      acting: Boolean(actingObj),
    },
    rollcall_pool: rollcallPool,
    on_leave: onLeave,
    on_duty_night: [...nightGroups, ...awayGroups],
    day_duty: dayGroups,
    aux_hg,
    conservation: {
      delta: Number(cons.effective_delta ?? cons.delta ?? 0),
      actual_total: Number(cons.actual_total ?? 0),
      bucketed_total: Number(cons.bucketed_total ?? 0),
      missing: Array.isArray(cons.missing) ? (cons.missing as string[]) : [],
      double: Array.isArray(cons.double) ? (cons.double as string[]) : [],
      publishable: !Boolean(cons.publish_blocked),
    },
    drifts,
  };
}

function normalizeMyDuties(raw: unknown): MyDutyItem[] {
  const arr = Array.isArray(raw)
    ? raw
    : raw && typeof raw === 'object' && Array.isArray((raw as Record<string, unknown>).duties)
      ? ((raw as Record<string, unknown>).duties as unknown[])
      : [];
  return arr.map((it, idx) => {
    const o = (it ?? {}) as Record<string, unknown>;
    const win = typeof o.window === 'string' ? o.window : '';
    const [startPart, endPart] = win.includes('-') ? win.split('-') : [win, ''];
    const isNight = Boolean(o.is_night || o.shift === 'NIGHT');
    return {
      id: String(o.id ?? o.slot_id ?? `md-${idx}`),
      date: String(o.date ?? ''),
      shift: isNight ? 'NIGHT' : 'DAY',
      start_t: String(o.start_t ?? (startPart?.trim() || (isNight ? '20:00' : '08:00'))),
      end_t: String(o.end_t ?? (endPart?.trim() || (isNight ? '08:00' : '20:00'))),
      tpl_name: String(o.tpl_name ?? o.title_en ?? o.tpl_code ?? 'Duty'),
      category: (o.category as MyDutyItem['category']) ?? 'STATION',
      location: String(o.location ?? 'Station'),
      partner_label:
        typeof o.partner_label === 'string'
          ? o.partner_label
          : typeof o.partner === 'string'
            ? o.partner
            : null,
      reminder_active: Boolean(o.reminder_active),
      changed: Boolean(o.changed),
      strain_su: Number(o.strain_su ?? (isNight ? 2.5 : 1.0)),
    };
  });
}

const BASE = '/api/v1';

export class ApiError extends Error {
  status: number;
  detail: unknown;
  gateId?: string;
  isSoftRule?: boolean;
  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.status = status;
    this.detail = detail;
    if (detail && typeof detail === 'object') {
      const d = detail as Record<string, unknown>;
      if (typeof d.gate_id === 'string') this.gateId = d.gate_id;
      if (typeof d.soft_rule === 'boolean') this.isSoftRule = d.soft_rule;
    }
  }
}

type OfflineListener = (offline: boolean) => void;
const offlineListeners = new Set<OfflineListener>();
let offlineMode = false;

export function isOfflineDemo(): boolean {
  return offlineMode;
}

export function onOfflineChange(fn: OfflineListener): () => void {
  offlineListeners.add(fn);
  fn(offlineMode);
  return () => offlineListeners.delete(fn);
}

function setOffline(val: boolean) {
  if (offlineMode !== val) {
    offlineMode = val;
    offlineListeners.forEach((fn) => fn(val));
  }
}

function getToken(): string | null {
  return localStorage.getItem('df_access_token');
}

function getRefreshToken(): string | null {
  return localStorage.getItem('df_refresh_token');
}

export function saveTokens(access: string, refresh?: string) {
  localStorage.setItem('df_access_token', access);
  if (refresh) localStorage.setItem('df_refresh_token', refresh);
}

export function clearTokens() {
  localStorage.removeItem('df_access_token');
  localStorage.removeItem('df_refresh_token');
  localStorage.removeItem('df_user');
}

let refreshInFlight: Promise<string | null> | null = null;

export async function refreshAccessToken(): Promise<string | null> {
  if (refreshInFlight) return refreshInFlight;
  const rt = getRefreshToken();
  if (!rt || rt.startsWith('demo-jwt-')) return null;

  refreshInFlight = (async () => {
    try {
      const refRes = await fetch(`${BASE}/auth/refresh`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: rt }),
      });
      if (!refRes.ok) return null;
      const data = (await refRes.json()) as TokenResponse;
      if (!data.access_token) return null;
      saveTokens(data.access_token, data.refresh_token);
      return data.access_token;
    } catch {
      return null;
    } finally {
      refreshInFlight = null;
    }
  })();

  return refreshInFlight;
}

export async function rawRequest<T>(
  path: string,
  options: RequestInit = {},
  retry = true,
): Promise<T> {
  const token = getToken();
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((options.headers as Record<string, string>) || {}),
  };
  if (token) headers['Authorization'] = `Bearer ${token}`;

  const res = await fetch(`${BASE}${path}`, { ...options, headers });

  if (res.status === 401 && retry && getRefreshToken()) {
    const newAccess = await refreshAccessToken();
    if (newAccess) {
      return rawRequest<T>(path, options, false);
    }
  }

  if (!res.ok) {
    let body: unknown = null;
    let msg = `HTTP ${res.status}`;
    try {
      body = await res.json();
      if (body && typeof body === 'object' && 'detail' in body) {
        const d = (body as Record<string, unknown>).detail;
        msg = typeof d === 'string' ? d : JSON.stringify(d);
      }
    } catch {
      msg = res.statusText || msg;
    }
    throw new ApiError(res.status, msg, body);
  }

  setOffline(false);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

async function withFallback<T>(fn: () => Promise<T>, fallback: () => T): Promise<T> {
  try {
    return await fn();
  } catch (err) {
    if (err instanceof ApiError) {
      // Preserve real HTTP errors (400/401/403/409/422) from a running backend
      if (err.status < 502 && err.status !== 500) {
        throw err;
      }
      // Proxy returns 500/502/503/504 when backend server isn't running
      if (err.status === 502 || err.status === 503 || err.status === 504) {
        setOffline(true);
        return fallback();
      }
      throw err;
    }
    // Network unreachable (TypeError: Failed to fetch)
    setOffline(true);
    return fallback();
  }
}

// Local mutable state for offline demo interactivity
let demoBoard: StationBoard = structuredClone(DEMO_VINOBANAGAR_BOARD);
let demoPersonnel: Personnel[] = structuredClone(DEMO_PERSONNEL);
let demoRoster: Roster = structuredClone(DEMO_ROSTER);
let demoLeaves: LeaveRequest[] = structuredClone(DEMO_LEAVES);
let demoBroadcasts: BroadcastItem[] = structuredClone(DEMO_BROADCASTS);
let demoNotifications: NotificationItem[] = structuredClone(DEMO_NOTIFICATIONS);
let demoStations: Station[] = structuredClone(DEMO_STATIONS);
let demoPins: ContinuityPin[] = structuredClone(DEMO_PINS);
let demoAudit: AuditEntry[] = structuredClone(DEMO_AUDIT);

export const api = {
  // Auth
  async login(username: string, password: string): Promise<TokenResponse> {
    return withFallback(
      async () => {
        const raw = await rawRequest<Record<string, unknown>>('/auth/login', {
          method: 'POST',
          body: JSON.stringify({ username, password }),
        });
        return normalizeTokenResponse(raw);
      },
      () => {
        const match = DEMO_USERS.find((u) => u.username === username);
        if (!match || password !== 'Demo@2026') {
          throw new ApiError(401, 'Invalid credentials');
        }
        return {
          access_token: `demo-jwt-${match.user.role}`,
          refresh_token: `demo-ref-${match.user.role}`,
          token_type: 'bearer',
          user: match.user,
        };
      },
    );
  },

  async logout(): Promise<void> {
    try {
      await rawRequest('/auth/logout', { method: 'POST' });
    } catch {
      // ignore on logout
    }
    clearTokens();
  },

  // Stations
  async getStations(): Promise<Station[]> {
    return withFallback(
      async () => {
        const rawList = await rawRequest<Record<string, unknown>[]>('/stations');
        const hydrated = await Promise.all(
          rawList.map(async (s) => {
            const id = Number(s.id);
            let rules = (s.rule_config_json as RuleConfig | undefined) ?? DEFAULT_RULE_CONFIG;
            let version = Number(s.rule_config_version ?? 1);
            if (!s.rule_config_json) {
              try {
                const rr = await rawRequest<{
                  station_id: number;
                  version: number;
                  rules: RuleConfig;
                }>(`/stations/${id}/rules`);
                rules = { ...DEFAULT_RULE_CONFIG, ...(rr.rules ?? {}) };
                version = Number(rr.version ?? version);
              } catch {
                // keep default rules if rules call forbidden for role
              }
            }
            return {
              id,
              subdivision_id: Number(s.subdivision_id ?? 1),
              subdivision_name:
                typeof s.subdivision_name === 'string' ? s.subdivision_name : undefined,
              code: String(s.code ?? ''),
              name_en: String(s.name_en ?? ''),
              name_kn: String(s.name_kn ?? s.name_en ?? ''),
              rule_config_json: rules,
              rule_config_version: version,
            } satisfies Station;
          }),
        );
        return hydrated;
      },
      () => demoStations,
    );
  },

  async getStationBoard(stationId: number, date: string): Promise<StationBoard> {
    return withFallback(
      async () => {
        const raw = await rawRequest<Record<string, unknown>>(
          `/stations/${stationId}/board?date=${encodeURIComponent(date)}`,
        );
        return normalizeBoard(raw);
      },
      () => {
        if (stationId === 1) return { ...demoBoard, date };
        const st = demoStations.find((s) => s.id === stationId) || demoStations[0];
        const summary = DEMO_DISTRICT_SUMMARY.find((d) => d.station_id === stationId);
        return {
          ...demoBoard,
          station_id: st.id,
          station_code: st.code,
          station_name_en: st.name_en,
          station_name_kn: st.name_kn,
          date,
          strength: summary?.by_rank ?? demoBoard.strength,
          drifts: [],
          conservation: {
            delta: 0,
            actual_total: summary?.actual ?? 43,
            bucketed_total: summary?.actual ?? 43,
            missing: [],
            double: [],
            publishable: true,
          },
        };
      },
    );
  },

  async updateRules(stationId: number, config: RuleConfig): Promise<Station> {
    return withFallback(
      async () => {
        const rr = await rawRequest<{
          station_id: number;
          version: number;
          rules: RuleConfig;
        }>(`/stations/${stationId}/rules`, {
          method: 'PUT',
          body: JSON.stringify(config),
        });
        const base = demoStations.find((s) => s.id === stationId) ?? demoStations[0];
        return {
          ...base,
          id: rr.station_id ?? stationId,
          rule_config_json: rr.rules ?? config,
          rule_config_version: Number(rr.version ?? base.rule_config_version + 1),
        };
      },
      () => {
        demoStations = demoStations.map((s) =>
          s.id === stationId
            ? { ...s, rule_config_json: config, rule_config_version: s.rule_config_version + 1 }
            : s,
        );
        return demoStations.find((s) => s.id === stationId)!;
      },
    );
  },

  async getPins(stationId: number): Promise<ContinuityPin[]> {
    return withFallback(
      () => rawRequest<ContinuityPin[]>(`/stations/${stationId}/pins`),
      () => demoPins.filter((p) => p.station_id === stationId),
    );
  },

  async updatePins(stationId: number, pins: ContinuityPin[]): Promise<ContinuityPin[]> {
    return withFallback(
      async () => {
        await rawRequest(`/stations/${stationId}/pins`, {
          method: 'PUT',
          body: JSON.stringify({
            pins: pins.map((p) => ({
              post_code: p.post_code,
              personnel_id: p.personnel_id,
              role: p.role,
              ord: p.ord,
            })),
          }),
        });
        return pins;
      },
      () => {
        demoPins = pins;
        return demoPins;
      },
    );
  },

  // Personnel
  async getPersonnel(stationId?: number): Promise<Personnel[]> {
    const q = stationId ? `?station_id=${stationId}` : '';
    return withFallback(
      () => rawRequest<Personnel[]>(`/personnel${q}`),
      () => (stationId ? demoPersonnel.filter((p) => p.station_id === stationId || stationId === 1) : demoPersonnel),
    );
  },

  async createPersonnel(payload: Partial<Personnel>): Promise<Personnel> {
    return withFallback(
      () =>
        rawRequest<Personnel>('/personnel', {
          method: 'POST',
          body: JSON.stringify(payload),
        }),
      () => {
        const created: Personnel = {
          id: `p-${Date.now()}`,
          station_id: payload.station_id ?? 1,
          belt_no: payload.belt_no ?? '999',
          official_id: payload.official_id ?? `KSP-SMG-${Date.now().toString().slice(-4)}`,
          name_en: payload.name_en ?? 'New Officer',
          name_kn: payload.name_kn,
          rank: payload.rank ?? 'PC',
          gender: payload.gender ?? 'M',
          cadre: payload.cadre ?? 'CIVIL',
          label: `${payload.rank ?? 'PC'}-${payload.belt_no ?? '999'}`,
          is_auxiliary: payload.rank === 'HG',
          doj: payload.doj ?? '2026-01-10',
          skills: payload.skills ?? [],
          active: true,
          current_status: 'AVAILABLE',
          su_28d: 0,
          nights_28d: 0,
        };
        demoPersonnel = [created, ...demoPersonnel];
        return created;
      },
    );
  },

  async importPersonnelCsv(csvText: string, stationId: number): Promise<{ imported: number }> {
    return withFallback(
      () =>
        rawRequest<{ imported: number }>('/personnel/import', {
          method: 'POST',
          body: JSON.stringify({ csv: csvText, station_id: stationId }),
        }),
      () => {
        const lines = csvText.trim().split(/\r?\n/).filter(Boolean);
        return { imported: Math.max(0, lines.length - 1) };
      },
    );
  },

  async getPersonnelLedger(personnelId: string): Promise<PersonnelLedger> {
    return withFallback(
      async (): Promise<PersonnelLedger> => {
        const raw = await rawRequest<Record<string, unknown>>(`/personnel/${personnelId}/ledger`);
        const rawCredits = Array.isArray(raw.coff_credits)
          ? (raw.coff_credits as Record<string, unknown>[])
          : [];
        const rawSeries = Array.isArray(raw.history)
          ? (raw.history as Record<string, unknown>[])
          : Array.isArray(raw.strain_series)
            ? (raw.strain_series as Record<string, unknown>[])
            : [];
        const upcoming = Array.isArray(raw.upcoming_duties)
          ? (raw.upcoming_duties as Record<string, unknown>[])
          : [];
        const history = rawSeries.map((h) => {
          const isNight = Boolean(h.is_night ?? Number(h.nights ?? 0) > 0);
          return {
            date: String(h.date ?? ''),
            duty: String(
              h.duty ??
                (isNight ? 'Night Shift Duty' : 'Day Shift Duty'),
            ),
            su: Number(h.su ?? 0),
            is_night: isNight,
          };
        });
        // Compute trailing consecutive nights from series if backend didn't send consec_nights
        let consec = Number(raw.consec_nights ?? 0);
        if (!raw.consec_nights && rawSeries.length > 0) {
          let streak = 0;
          for (let i = rawSeries.length - 1; i >= 0; i--) {
            if (Number(rawSeries[i]?.nights ?? 0) > 0) streak += 1;
            else break;
          }
          consec = streak;
        }
        return {
          personnel_id: String(raw.personnel_id ?? personnelId),
          su_28d: Number(raw.su_28d ?? 0),
          nights_28d: Number(raw.nights_28d ?? 0),
          consec_nights: consec,
          station_median_su: Number(raw.station_median_su ?? 0),
          coff_credits: rawCredits.map((c, idx) => ({
            id: Number(c.id ?? idx + 1),
            personnel_id: String(c.personnel_id ?? raw.personnel_id ?? personnelId),
            earned_on: String(c.earned_on ?? ''),
            expires_on: String(c.expires_on ?? ''),
            state: (String(c.state ?? 'ESCROW') as 'ESCROW' | 'REDEEMED' | 'EXPIRED'),
            source_note: String(c.source_note ?? 'Compensatory off credit'),
          })),
          history:
            history.length > 0
              ? history
              : upcoming.map((u) => ({
                  date: String(u.start ?? '').slice(0, 10),
                  duty: String(u.tpl_name_en ?? u.tpl_code ?? 'Assigned Duty'),
                  su: 1.0,
                  is_night: String(u.tpl_code ?? '').includes('_N') || String(u.tpl_code ?? '').startsWith('NB'),
                })),
        };
      },
      () => ({ ...DEMO_LEDGER, personnel_id: personnelId }),
    );
  },

  // Status & Roll-call
  async recordStatus(payload: {
    personnel_id: string;
    status: DutyStatus;
    from: string;
    to: string;
    location?: string;
    out_station?: boolean;
    cancel_woff_for_duty?: boolean;
    cancel_status_id?: number;
    reason?: string;
  }): Promise<{ ok: boolean; coff_minted?: boolean }> {
    return withFallback(
      async () => {
        // When cancelling a W/OFF for duty, invoke DELETE /status/{id}?reason=CANCELLED_FOR_DUTY
        // so the backend mint_coff trigger atomically mints a priority C-OFF escrow credit.
        if (payload.cancel_woff_for_duty && payload.cancel_status_id !== undefined) {
          return rawRequest<{ ok: boolean; coff_minted?: boolean }>(
            `/status/${payload.cancel_status_id}?reason=CANCELLED_FOR_DUTY`,
            { method: 'DELETE' },
          );
        }
        const toIso = (v: string) => (v.endsWith('Z') || v.includes('+') ? v : `${v}:00Z`);
        const res = await rawRequest<{ id: number; personnel_id: string; status: string }>(
          '/status',
          {
            method: 'POST',
            body: JSON.stringify({
              personnel_id: payload.personnel_id,
              status: payload.status,
              during_start: toIso(payload.from),
              during_end: toIso(payload.to),
              location: payload.location || undefined,
              out_station: Boolean(payload.out_station),
              source: payload.cancel_woff_for_duty ? 'WOFF_CANCELLED_FOR_DUTY' : 'MANUAL',
              reason: payload.reason || undefined,
            }),
          },
        );
        if (payload.cancel_woff_for_duty && payload.status === 'W_OFF') {
          return rawRequest<{ ok: boolean; coff_minted?: boolean }>(
            `/status/${res.id}?reason=CANCELLED_FOR_DUTY`,
            { method: 'DELETE' },
          );
        }
        return { ok: true, coff_minted: false };
      },
      () => {
        demoPersonnel = demoPersonnel.map((p) =>
          p.id === payload.personnel_id ? { ...p, current_status: payload.status } : p,
        );
        return { ok: true, coff_minted: Boolean(payload.cancel_woff_for_duty) };
      },
    );
  },

  async cancelStatus(
    statusId: number,
    reason = 'CANCELLED_FOR_DUTY',
  ): Promise<{ ok: boolean; coff_minted?: boolean }> {
    return withFallback(
      () =>
        rawRequest<{ ok: boolean; coff_minted?: boolean }>(
          `/status/${statusId}?reason=${encodeURIComponent(reason)}`,
          { method: 'DELETE' },
        ),
      () => ({ ok: true, coff_minted: true }),
    );
  },

  async submitRollCall(
    stationId: number,
    date: string,
    records: { personnel_id: string; present: boolean; reported_from?: DutyStatus }[],
  ): Promise<{ ok: boolean; domino_triggered: boolean }> {
    return withFallback(
      async () => {
        const res = await rawRequest<{
          ok: boolean;
          recorded: number;
          domino_alerts?: unknown[];
        }>(`/rollcall/${stationId}/${date}`, {
          method: 'POST',
          body: JSON.stringify({
            entries: records,
            trigger_domino_on_critical_absent: true,
          }),
        });
        return { ok: res.ok, domino_triggered: Boolean(res.domino_alerts?.length) };
      },
      () => {
        const criticalAbsent = records.some((r) => !r.present && r.personnel_id === 'p-pc-1133');
        records.forEach((r) => {
          if (r.reported_from === 'DUE_FROM_LEAVE') {
            demoBoard.drifts = demoBoard.drifts.filter((d) => d.code !== 'D3');
          }
        });
        return { ok: true, domino_triggered: criticalAbsent };
      },
    );
  },

  // Drift
  async getDrifts(stationId: number): Promise<DriftFlag[]> {
    return withFallback(
      async (): Promise<DriftFlag[]> => {
        const raw = await rawRequest<{ drifts?: Record<string, unknown>[] }>(
          `/boards/${stationId}/drift`,
        );
        const list = Array.isArray(raw) ? raw : raw.drifts ?? [];
        return list.map((d, idx) => ({
          id: Number(d.id ?? idx + 1),
          code: String(d.code ?? `D${idx + 1}`),
          station_id: stationId,
          block_start: new Date().toISOString(),
          kind: (d.kind as DriftFlag['kind']) ?? 'MISSING',
          personnel_id: typeof d.personnel_id === 'string' ? d.personnel_id : null,
          officer_label: String(d.label ?? d.personnel_id ?? d.code ?? ''),
          rule_hit: String(d.kind ?? ''),
          detail_en: typeof d.detail === 'string' ? d.detail : JSON.stringify(d.detail ?? ''),
          detail_kn: typeof d.detail === 'string' ? d.detail : JSON.stringify(d.detail ?? ''),
          suggested_action: 'Resolve via Station Drift Resolver.',
        }));
      },
      () => (stationId === 1 ? demoBoard.drifts : []),
    );
  },

  async resolveDrift(driftId: number, note: string): Promise<StationBoard> {
    return withFallback(
      async () => {
        await rawRequest(`/drift/${driftId}/resolve`, {
          method: 'POST',
          body: JSON.stringify({
            resolution_note: note.length >= 3 ? note : 'Resolved via UI',
            action: 'ACKNOWLEDGE',
          }),
        });
        // Refresh full board snapshot after resolving drift
        return api.getStationBoard(1, demoBoard.date);
      },
      () => {
        demoBoard = {
          ...demoBoard,
          drifts: demoBoard.drifts.filter((d) => d.id !== driftId),
        };
        if (demoBoard.drifts.length === 0) {
          demoBoard.conservation = {
            delta: 0,
            actual_total: 47,
            bucketed_total: 47,
            missing: [],
            double: [],
            publishable: true,
          };
          demoRoster = { ...demoRoster, conservation_delta: 0, open_drifts: 0 };
        } else {
          demoRoster = { ...demoRoster, open_drifts: demoBoard.drifts.length };
        }
        return demoBoard;
      },
    );
  },

  // Templates
  async getTemplates(stationId?: number): Promise<DutyTemplate[]> {
    const q = stationId ? `?station_id=${stationId}` : '';
    return withFallback(
      () => rawRequest<DutyTemplate[]>(`/templates${q}`),
      () => DEMO_TEMPLATES,
    );
  },

  // Rosters
  async generateRoster(stationId: number, startDate: string): Promise<Roster> {
    return withFallback(
      () =>
        rawRequest<Roster>('/rosters/generate', {
          method: 'POST',
          body: JSON.stringify({ station_id: stationId, period: 'WEEKLY', start_date: startDate }),
        }),
      () => {
        demoRoster = {
          ...demoRoster,
          station_id: stationId,
          start_date: startDate,
          version: demoRoster.version + 1,
          state: 'PROPOSED',
          conservation_delta: stationId === 1 ? demoBoard.conservation.delta : 0,
          open_drifts: stationId === 1 ? demoBoard.drifts.length : 0,
          history: [
            {
              version: demoRoster.version + 1,
              at: new Date().toISOString(),
              actor: 'Engine v0.3.0',
              action: 'GENERATE',
              summary: 'Generated deterministic weekly roster proposal.',
            },
            ...demoRoster.history,
          ],
        };
        return demoRoster;
      },
    );
  },

  async getLatestRoster(stationId: number): Promise<Roster | null> {
    return withFallback(
      async () => {
        const list = await rawRequest<Array<{ id: number }>>(`/rosters?station_id=${stationId}`);
        if (!Array.isArray(list) || list.length === 0) return null;
        const latestId = list[0]?.id;
        if (latestId == null) return null;
        return api.getRoster(String(latestId));
      },
      () => demoRoster,
    );
  },

  async getRoster(rosterId: string): Promise<Roster> {
    return withFallback(
      async () => {
        const raw = await rawRequest<Record<string, unknown>>(`/rosters/${rosterId}`);
        const metricsRaw = (raw.metrics ?? {}) as Record<string, unknown>;
        const consRaw = (raw.conservation ?? {}) as Record<string, unknown>;
        return {
          id: String(raw.id ?? rosterId),
          station_id: Number(raw.station_id ?? 1),
          period: (String(raw.period ?? 'WEEKLY') as Roster['period']),
          start_date: String(raw.start_date ?? ''),
          end_date: String(raw.end_date ?? ''),
          state: (String(raw.state ?? 'DRAFT') as Roster['state']),
          version: Number(raw.version ?? 1),
          engine_version: String(raw.engine_version ?? '0.3.0'),
          rule_config_version: Number(raw.rule_config_version ?? 1),
          proposal_hash: String(raw.proposal_hash ?? ''),
          snapshot_hash: String(raw.snapshot_hash ?? ''),
          metrics: {
            gini: Number(metricsRaw.gini ?? 0),
            max_consec_nights: Number(metricsRaw.max_consec_nights ?? 0),
            filled_count: Number(metricsRaw.filled_count ?? (Array.isArray(raw.assignments) ? raw.assignments.length : 0)),
            unfilled_count: Number(metricsRaw.unfilled_count ?? (Array.isArray(raw.unfilled) ? raw.unfilled.length : 0)),
            generation_ms: Number(metricsRaw.generation_ms ?? 0),
          },
          conservation_delta: Number(consRaw.delta ?? raw.conservation_delta ?? 0),
          open_drifts: Number(raw.open_drifts ?? 0),
          assignments: Array.isArray(raw.assignments) ? (raw.assignments as Roster['assignments']) : [],
          unfilled: Array.isArray(raw.unfilled) ? (raw.unfilled as Roster['unfilled']) : [],
          history: Array.isArray(raw.history) ? (raw.history as Roster['history']) : [],
        };
      },
      () => demoRoster,
    );
  },

  async getSlotCandidates(slotId: string): Promise<CandidateOption[]> {
    return withFallback(
      () => rawRequest<CandidateOption[]>(`/slots/${slotId}/candidates`),
      () => DEMO_CANDIDATES,
    );
  },

  async overrideAssignment(
    rosterId: string,
    version: number,
    payload: {
      slot_id: string;
      action: OverrideAction;
      added_personnel: string;
      removed_personnel?: string;
      reason_code: string;
      reason_text: string;
      force_soft?: boolean;
    },
  ): Promise<Roster> {
    return withFallback(
      () =>
        rawRequest<Roster>(`/rosters/${rosterId}/assignments`, {
          method: 'PATCH',
          headers: { 'If-Match': String(version) },
          body: JSON.stringify(payload),
        }),
      () => {
        const cand = DEMO_CANDIDATES.find((c) => c.personnel_id === payload.added_personnel);
        if (cand?.hard_gate_failed) {
          throw new ApiError(422, cand.hard_gate_failed, { gate_id: cand.hard_gate_failed.split(':')[0], soft_rule: false });
        }
        if (cand?.soft_rule_warning && !payload.force_soft) {
          throw new ApiError(409, cand.soft_rule_warning, { soft_rule: true });
        }
        if (payload.reason_text.trim().length < 10) {
          throw new ApiError(422, 'Reason text must be at least 10 characters.');
        }
        demoRoster = {
          ...demoRoster,
          version: demoRoster.version + 1,
          assignments: demoRoster.assignments.map((a) =>
            a.slot_id === payload.slot_id && cand
              ? {
                  ...a,
                  personnel_id: cand.personnel_id,
                  officer_label: cand.label,
                  officer_name: cand.name,
                  rank: cand.rank,
                  source: 'OVERRIDE',
                }
              : a,
          ),
          history: [
            {
              version: demoRoster.version + 1,
              at: new Date().toISOString(),
              actor: 'SHO (Override)',
              action: payload.force_soft ? 'FORCE_SOFT' : payload.action,
              reason_code: payload.reason_code,
              reason_text: payload.reason_text,
              summary: `Replaced slot ${payload.slot_id} with ${cand?.label ?? payload.added_personnel}`,
              burden_delta: 1.5,
            },
            ...demoRoster.history,
          ],
        };
        return demoRoster;
      },
    );
  },

  async transitionRoster(rosterId: string, action: 'submit' | 'approve' | 'publish'): Promise<Roster> {
    return withFallback(
      () => rawRequest<Roster>(`/rosters/${rosterId}/${action}`, { method: 'POST' }),
      () => {
        if (action === 'publish' && (demoRoster.conservation_delta !== 0 || demoRoster.open_drifts > 0)) {
          throw new ApiError(409, 'Publish blocked: conservation Δ ≠ 0 or open drift flags exist.');
        }
        const stateMap = { submit: 'PROPOSED', approve: 'APPROVED', publish: 'PUBLISHED' } as const;
        demoRoster = {
          ...demoRoster,
          state: stateMap[action],
          version: demoRoster.version + 1,
          history: [
            {
              version: demoRoster.version + 1,
              at: new Date().toISOString(),
              actor: 'SHO',
              action: action.toUpperCase(),
              summary: `Roster transitioned to ${stateMap[action]}.`,
            },
            ...demoRoster.history,
          ],
        };
        return demoRoster;
      },
    );
  },

  // Leaves
  async getLeaves(state?: string): Promise<LeaveRequest[]> {
    const q = state ? `?state=${encodeURIComponent(state)}` : '';
    return withFallback(
      async (): Promise<LeaveRequest[]> => {
        const raw = await rawRequest<unknown>(`/leave${q}`);
        const list = Array.isArray(raw) ? raw : [];
        return list.map((it): LeaveRequest => {
          const lv = (it ?? {}) as Record<string, unknown>;
          const fromDate = String(lv.from_date ?? lv.start_date ?? '');
          const toDate = String(lv.to_date ?? lv.end_date ?? fromDate);
          let days = Number(lv.days ?? 0);
          if (!days && fromDate && toDate) {
            const diff = Math.round(
              (new Date(toDate).getTime() - new Date(fromDate).getTime()) / 86400000,
            );
            days = Number.isFinite(diff) && diff >= 0 ? diff + 1 : 1;
          }
          return {
            id: String(lv.id ?? ''),
            personnel_id: String(lv.personnel_id ?? ''),
            officer_label: String(lv.officer_label ?? lv.label ?? lv.personnel_id ?? ''),
            officer_name: String(lv.officer_name ?? lv.name_en ?? ''),
            station_id: Number(lv.station_id ?? 1),
            kind: (String(lv.kind ?? 'CL') as LeaveRequest['kind']),
            from_date: fromDate,
            to_date: toDate,
            days: days || 1,
            state: (String(lv.state ?? 'PENDING') as LeaveRequest['state']),
            reason: typeof lv.reason === 'string' ? lv.reason : '',
            preflight: (lv.preflight as ShockwaveReport | null | undefined) ?? null,
          };
        });
      },
      () => (state ? demoLeaves.filter((l) => l.state === state) : demoLeaves),
    );
  },

  async getLeaveBalances(personnelId: string): Promise<LeaveBalance[]> {
    return withFallback(
      async (): Promise<LeaveBalance[]> => {
        const raw = await rawRequest<unknown>(`/leave/balance/${personnelId}`);
        const list = Array.isArray(raw)
          ? raw
          : raw && typeof raw === 'object' && Array.isArray((raw as Record<string, unknown>).balances)
            ? ((raw as Record<string, unknown>).balances as Record<string, unknown>[])
            : [];
        return list.map((b): LeaveBalance => {
          const item = (b ?? {}) as Record<string, unknown>;
          const credit = Number(item.credit ?? 0);
          const used = Number(item.used ?? 0);
          const remaining =
            item.remaining !== undefined ? Number(item.remaining) : Math.max(0, credit - used);
          return {
            kind: (String(item.kind ?? 'CL') as LeaveBalance['kind']),
            credit: Number.isFinite(credit) ? credit : 0,
            used: Number.isFinite(used) ? used : 0,
            remaining: Number.isFinite(remaining) ? remaining : 0,
          };
        });
      },
      () => DEMO_LEAVE_BALANCES,
    );
  },

  async applyLeave(payload: {
    personnel_id: string;
    kind: LeaveRequest['kind'];
    from_date: string;
    to_date: string;
    reason: string;
  }): Promise<LeaveRequest> {
    return withFallback(
      async (): Promise<LeaveRequest> => {
        const res = await rawRequest<{ id: number; state: string; personnel_id: string }>('/leave', {
          method: 'POST',
          body: JSON.stringify({
            personnel_id: payload.personnel_id,
            kind: payload.kind,
            start_date: payload.from_date,
            end_date: payload.to_date,
            reason: payload.reason,
          }),
        });
        const diff = Math.round(
          (new Date(payload.to_date).getTime() - new Date(payload.from_date).getTime()) / 86400000,
        );
        return {
          id: String(res.id),
          personnel_id: res.personnel_id,
          officer_label: payload.personnel_id,
          officer_name: '',
          station_id: 1,
          kind: payload.kind,
          from_date: payload.from_date,
          to_date: payload.to_date,
          days: Number.isFinite(diff) && diff >= 0 ? diff + 1 : 1,
          state: res.state as LeaveRequest['state'],
          reason: payload.reason,
        };
      },
      () => {
        const created: LeaveRequest = {
          id: `lv-${Date.now()}`,
          personnel_id: payload.personnel_id,
          officer_label: 'PC-1074',
          officer_name: 'Personnel',
          station_id: 1,
          kind: payload.kind,
          from_date: payload.from_date,
          to_date: payload.to_date,
          days: 1,
          state: 'PENDING',
          reason: payload.reason,
        };
        demoLeaves = [created, ...demoLeaves];
        return created;
      },
    );
  },

  async preflightLeave(leaveId: string): Promise<ShockwaveReport> {
    return withFallback(
      () => rawRequest<ShockwaveReport>(`/leave/${leaveId}/preflight`, { method: 'POST' }),
      () => demoLeaves.find((l) => l.id === leaveId)?.preflight ?? {
        ok: true,
        latency_ms: 4.2,
        horizon_h: 72,
        cliffs: [],
        suggestions: ['No critical shortages detected in 72h window.'],
      },
    );
  },

  async decideLeave(leaveId: string, action: 'approve' | 'reject'): Promise<{ ok: boolean; id: string; state: LeaveRequest['state'] }> {
    return withFallback(
      async () => {
        const raw = await rawRequest<Record<string, unknown>>(`/leave/${leaveId}/${action}`, {
          method: 'POST',
        });
        return {
          ok: Boolean(raw.ok ?? true),
          id: String(raw.id ?? leaveId),
          state: (String(raw.state ?? (action === 'approve' ? 'APPROVED' : 'REJECTED')) as LeaveRequest['state']),
        };
      },
      () => {
        const nextState = action === 'approve' ? 'APPROVED' : 'REJECTED';
        demoLeaves = demoLeaves.map((l) => (l.id === leaveId ? { ...l, state: nextState } : l));
        return { ok: true, id: leaveId, state: nextState };
      },
    );
  },

  // Domino
  async planDomino(rosterId: string, absentOfficer: string): Promise<DominoPlan> {
    return withFallback(
      () =>
        rawRequest<DominoPlan>('/domino/plan', {
          method: 'POST',
          body: JSON.stringify({ roster_id: rosterId, absent_officer: absentOfficer }),
        }),
      () => ({ ...DEMO_DOMINO_PLAN, roster_id: rosterId }),
    );
  },

  async commitDomino(planId: string): Promise<DominoPlan> {
    return withFallback(
      () => rawRequest<DominoPlan>(`/domino/${planId}/commit`, { method: 'POST' }),
      () => ({ ...DEMO_DOMINO_PLAN, id: planId, state: 'COMMITTED' }),
    );
  },

  // District & Harvest
  async getDistrictDashboard(): Promise<DistrictStationSummary[]> {
    return withFallback(
      async () => {
        const raw = await rawRequest<unknown>('/dashboard/district');
        const list = Array.isArray(raw)
          ? raw
          : raw && typeof raw === 'object' && Array.isArray((raw as Record<string, unknown>).stations)
            ? ((raw as Record<string, unknown>).stations as Record<string, unknown>[])
            : [];
        return list.map((s) => {
          const item = s as Record<string, unknown>;
          const byRankRaw = (item.by_rank ?? {}) as Record<string, Record<string, number>>;
          const by_rank = REGULAR_RANKS.map((rank) => {
            const br = byRankRaw[rank] ?? {};
            const sanctioned = Number(br.sanctioned ?? 0);
            const actual = Number(br.actual ?? 0);
            const vacant = Number(br.vacant ?? sanctioned - actual);
            return {
              rank,
              sanctioned,
              actual,
              ood: Number(br.ood ?? 0),
              vacant,
              present: Number(br.present ?? actual),
              available: Number(br.available ?? actual),
              deployed: Number(br.deployed ?? 0),
            };
          });
          const sanctioned = Number(item.sanctioned ?? item.sanctioned_total ?? 0);
          const actual = Number(item.actual ?? item.actual_total ?? 0);
          const vacant = Number(item.vacant ?? item.vacant_total ?? sanctioned - actual);
          const available = Number(item.available ?? item.available_total ?? actual);
          return {
            latitude: typeof item.latitude === 'number' ? item.latitude : null,
            longitude: typeof item.longitude === 'number' ? item.longitude : null,
            location_source: typeof item.location_source === 'string' ? item.location_source : null,
            open_incident_count: typeof item.open_incident_count === 'number' ? item.open_incident_count : undefined,
            station_id: Number(item.station_id ?? item.id ?? 0),
            code: String(item.code ?? ''),
            name_en: String(item.name_en ?? ''),
            name_kn: String(item.name_kn ?? item.name_en ?? ''),
            subdivision_id: Number(item.subdivision_id ?? 0),
            subdivision_name: String(
              item.subdivision_name ??
                (Number(item.subdivision_id) === 1 ? 'Shivamogga Urban' : 'Sub-Division'),
            ),
            sanctioned,
            actual,
            vacant,
            available,
            deployed: item.deployed == null && item.deployed_total == null ? null : Number(item.deployed ?? item.deployed_total),
            gini: Number(item.gini ?? 0),
            deficit: Number(item.deficit ?? item.unfilled_slots ?? vacant),
            open_drifts: Number(item.open_drifts ?? 0),
            by_rank,
          };
        });
      },
      () => DEMO_DISTRICT_SUMMARY,
    );
  },

  async getShortages(): Promise<ShortageRow[]> {
    return withFallback(
      async () => {
        const raw = await rawRequest<unknown>('/shortages');
        const list = Array.isArray(raw) ? raw : [];
        return list.map((row) => {
          const r = (row ?? {}) as Record<string, unknown>;
          const rc =
            r.root_cause && typeof r.root_cause === 'object'
              ? (r.root_cause as Record<string, unknown>)
              : {};
          return {
            station_id: Number(r.station_id ?? 0),
            station_name: String(r.station_name ?? ''),
            rank: (String(r.rank ?? rc.rank ?? 'PC') as Rank),
            block: String(r.block ?? r.slot_key ?? r.tpl_code ?? ''),
            required: Number(r.required ?? 1),
            eligible: Number(r.eligible ?? 0),
            deficit: Number(r.deficit ?? 1),
            dominant_cause: String(
              r.dominant_cause ?? rc.dominant ?? rc.reason ?? r.tpl_code ?? 'Unfilled slot',
            ),
          };
        });
      },
      () => DEMO_SHORTAGES,
    );
  },

  async simulateHarvest(payload: {
    event_name: string;
    window: string;
    transit_h: number;
    quota: Record<string, number>;
  }): Promise<HarvestPlan> {
    return withFallback(
      () => rawRequest<HarvestPlan>('/simulate/harvest', { method: 'POST', body: JSON.stringify(payload) }),
      () => ({
        ...DEMO_HARVEST_PLAN,
        event_name: payload.event_name || DEMO_HARVEST_PLAN.event_name,
        window: payload.window || DEMO_HARVEST_PLAN.window,
        transit_h: payload.transit_h,
        quota: payload.quota,
      }),
    );
  },

  // Forensics
  async getForensicsBurden(): Promise<ForensicBurdenPoint[]> {
    return withFallback(
      async () => {
        const raw = await rawRequest<unknown>('/forensics/burden');
        const list = Array.isArray(raw)
          ? raw
          : raw && typeof raw === 'object' && Array.isArray((raw as Record<string, unknown>).officers)
            ? ((raw as Record<string, unknown>).officers as Record<string, unknown>[])
            : [];
        return list.map((p): ForensicBurdenPoint => {
          const item = (p ?? {}) as Record<string, unknown>;
          return {
            personnel_id: String(item.personnel_id ?? ''),
            label: String(item.label ?? item.belt_no ?? item.personnel_id ?? ''),
            station_name: String(item.station_name ?? ''),
            rank: (String(item.rank ?? 'PC') as Rank),
            su_added: Number(item.su_added ?? 0),
            su_removed: Number(item.su_removed ?? 0),
            net_burden: Number(item.net_burden ?? item.net_burden_su ?? 0),
            z_score: Number(item.z_score ?? 0),
            override_count: Number(
              item.override_count ?? Number(item.additions ?? 0) + Number(item.removals ?? 0),
            ),
            flagged: Boolean(item.flagged ?? item.flag),
          };
        });
      },
      () => DEMO_FORENSICS_BURDEN,
    );
  },

  async getForensicsClusters(): Promise<ReasonCluster[]> {
    return withFallback(
      async () => {
        const raw = await rawRequest<unknown>('/forensics/reason-clusters');
        const list = Array.isArray(raw)
          ? raw
          : raw && typeof raw === 'object' && Array.isArray((raw as Record<string, unknown>).clusters)
            ? ((raw as Record<string, unknown>).clusters as Record<string, unknown>[])
            : [];
        const total = list.reduce((sum, c) => sum + Number((c as Record<string, unknown>).count ?? 0), 0) || 1;
        return list.map((c, idx): ReasonCluster => {
          const item = (c ?? {}) as Record<string, unknown>;
          const count = Number(item.count ?? 0);
          const rawLabel = String(item.label ?? 'OPERATIONAL').toUpperCase();
          const label: ReasonCluster['label'] =
            rawLabel === 'VAGUE' || rawLabel === 'MEDICAL' || rawLabel === 'ADMINISTRATIVE'
              ? rawLabel
              : rawLabel.includes('VAGUE')
                ? 'VAGUE'
                : rawLabel.includes('MED')
                  ? 'MEDICAL'
                  : rawLabel.includes('ADMIN')
                    ? 'ADMINISTRATIVE'
                    : 'OPERATIONAL';
          const examples = Array.isArray(item.examples)
            ? (item.examples as string[])
            : Array.isArray(item.sample_texts)
              ? (item.sample_texts as string[])
              : Array.isArray(item.top_terms)
                ? (item.top_terms as string[])
                : [];
          return {
            cluster_id: Number(item.cluster_id ?? idx + 1),
            label,
            count,
            share_pct: Number(item.share_pct ?? Math.round((count / total) * 100)),
            examples,
            vague_score: Number(item.vague_score ?? item.vague_share ?? 0),
          };
        });
      },
      () => DEMO_REASON_CLUSTERS,
    );
  },

  async getForensicsFlags(): Promise<ForensicFlag[]> {
    return withFallback(
      async () => {
        const raw = await rawRequest<unknown>('/forensics/flags');
        const list = Array.isArray(raw)
          ? raw
          : raw && typeof raw === 'object' && Array.isArray((raw as Record<string, unknown>).flags)
            ? ((raw as Record<string, unknown>).flags as Record<string, unknown>[])
            : [];
        return list.map((f, idx): ForensicFlag => {
          const item = (f ?? {}) as Record<string, unknown>;
          const rawKind = String(item.kind ?? 'BURDEN_OUTLIER').toUpperCase();
          const kind: ForensicFlag['kind'] =
            rawKind === 'BURDEN_OUTLIER' ||
            rawKind === 'CONCENTRATION' ||
            rawKind === 'VAGUE_REASONS' ||
            rawKind === 'GINI_ALERT'
              ? rawKind
              : rawKind.includes('VAGUE')
                ? 'VAGUE_REASONS'
                : rawKind.includes('CONC')
                  ? 'CONCENTRATION'
                  : rawKind.includes('GINI')
                    ? 'GINI_ALERT'
                    : 'BURDEN_OUTLIER';
          return {
            id: String(item.id ?? `flag-${idx + 1}`),
            station_name: String(item.station_name ?? 'District'),
            kind,
            severity: (item.severity === 'HIGH' || item.severity === 'MEDIUM' || item.severity === 'LOW'
              ? item.severity
              : 'MEDIUM') as ForensicFlag['severity'],
            summary: String(item.summary ?? rawKind.replace(/_/g, ' ')),
            detail: String(item.detail ?? ''),
            advisory: true,
          };
        });
      },
      () => DEMO_FORENSIC_FLAGS,
    );
  },

  // Reports
  async exportReport(
    code: ReportJob['code'],
    fmt: 'pdf' | 'csv',
    params: Record<string, string>,
  ): Promise<ReportJob> {
    return withFallback(
      async () => {
        const raw = await rawRequest<Record<string, unknown>>(`/reports/${code}?fmt=${fmt}`, {
          method: 'POST',
          body: JSON.stringify(params),
        });
        return {
          id: String(raw.id ?? raw.job_id ?? `rpt-${code}-${Date.now()}`),
          code: (String(raw.code ?? code) as ReportJob['code']),
          title_en: String(raw.title_en ?? `Report ${code}`),
          title_kn: String(raw.title_kn ?? `ವರದಿ ${code}`),
          fmt: (String(raw.fmt ?? fmt) as 'pdf' | 'csv'),
          sha256: String(raw.sha256 ?? ''),
          generated_at: String(raw.generated_at ?? raw.at ?? new Date().toISOString()),
          generated_by: String(raw.generated_by ?? raw.by_user ?? 'DCRB Oversight'),
        };
      },
      () => ({
        id: `rpt-${code}-${Date.now()}`,
        code,
        title_en: `Report ${code}`,
        title_kn: `ವರದಿ ${code}`,
        fmt,
        sha256: `${code.toLowerCase()}a981fe33bc10248d99a742f12e01d8c370ab92e`,
        generated_at: new Date().toISOString(),
        generated_by: 'DCRB Oversight',
      }),
    );
  },

  // Audit
  async getAudit(): Promise<AuditEntry[]> {
    return withFallback(
      async () => {
        const raw = await rawRequest<unknown>('/audit');
        const list = Array.isArray(raw) ? raw : [];
        return list.map((a, idx): AuditEntry => {
          const item = (a ?? {}) as Record<string, unknown>;
          return {
            id: Number(item.id ?? idx + 1),
            at: String(item.at ?? ''),
            actor: String(item.actor ?? 'system'),
            actor_role: (String(item.actor_role ?? 'SYSADMIN') as AuditEntry['actor_role']),
            acting_for: typeof item.acting_for === 'string' ? item.acting_for : null,
            station_id: typeof item.station_id === 'number' ? item.station_id : null,
            action: String(item.action ?? ''),
            entity: String(item.entity ?? ''),
            entity_id: String(item.entity_id ?? ''),
            reason: typeof item.reason === 'string' ? item.reason : null,
            prev_hash: String(item.prev_hash ?? ''),
            row_hash: String(item.row_hash ?? ''),
          };
        });
      },
      () => demoAudit,
    );
  },

  async verifyAuditChain(): Promise<AuditVerifyResult> {
    return withFallback(
      async () => {
        const raw = await rawRequest<Record<string, unknown>>('/audit/verify');
        return {
          ok: Boolean(raw.ok),
          checked_rows: Number(raw.checked_rows ?? raw.checked ?? 0),
          broken_row_id:
            typeof raw.broken_row_id === 'number'
              ? raw.broken_row_id
              : typeof raw.broken_id === 'number'
                ? raw.broken_id
                : null,
          verified_at: String(raw.verified_at ?? new Date().toISOString()),
          last_hash: String(raw.last_hash ?? ''),
        };
      },
      () => DEMO_AUDIT_VERIFY,
    );
  },

  // Notifications & Broadcasts
  async getNotifications(): Promise<NotificationItem[]> {
    return withFallback(
      async () => {
        const raw = await rawRequest<unknown>('/notifications');
        const list = Array.isArray(raw) ? raw : [];
        return list.map((n, idx): NotificationItem => {
          const item = (n ?? {}) as Record<string, unknown>;
          const payload =
            item.payload && typeof item.payload === 'object'
              ? (item.payload as Record<string, unknown>)
              : {};
          const rawKind = String(item.kind ?? 'ROSTER_PUBLISHED').toUpperCase();
          const kind: NotificationItem['kind'] =
            rawKind === 'ROSTER_PUBLISHED' ||
            rawKind === 'DUTY_CHANGED' ||
            rawKind === 'DOMINO_ALERT' ||
            rawKind === 'SHORTAGE' ||
            rawKind === 'APPROVAL' ||
            rawKind === 'REMINDER' || rawKind.startsWith('INCIDENT_')
              ? rawKind as NotificationItem['kind']
              : 'ROSTER_PUBLISHED';
          return {
            id: String(item.id ?? `n-${idx}`),
            kind,
            title: String(item.title ?? payload.title ?? rawKind.replace(/_/g, ' ')),
            body: String(item.body ?? payload.message ?? payload.body ?? (payload.incident_id ? 'Incident ' + String(payload.incident_id).slice(0, 8) : '')),
            created_at: String(item.created_at ?? '').slice(0, 16).replace('T', ' '),
            read: Boolean(item.read ?? item.read_at),
          };
        });
      },
      () => demoNotifications,
    );
  },

  async markNotificationRead(id: string): Promise<void> {
    return withFallback(
      () => rawRequest(`/notifications/${id}/read`, { method: 'POST' }),
      () => {
        demoNotifications = demoNotifications.map((n) => (n.id === id ? { ...n, read: true } : n));
      },
    );
  },

  async getBroadcasts(stationId?: number): Promise<BroadcastItem[]> {
    const q = stationId ? `?station_id=${stationId}` : '';
    return withFallback(
      () => rawRequest<BroadcastItem[]>(`/broadcasts${q}`),
      () => demoBroadcasts,
    );
  },

  async postBroadcast(payload: {
    station_id: number;
    body_en: string;
    body_kn: string;
    author: string;
  }): Promise<BroadcastItem> {
    return withFallback(
      () => rawRequest<BroadcastItem>('/broadcasts', { method: 'POST', body: JSON.stringify(payload) }),
      () => {
        const created: BroadcastItem = {
          id: `bc-${Date.now()}`,
          station_id: payload.station_id,
          author: payload.author,
          body_en: payload.body_en,
          body_kn: payload.body_kn,
          at: new Date().toISOString().slice(0, 16).replace('T', ' '),
        };
        demoBroadcasts = [created, ...demoBroadcasts];
        return created;
      },
    );
  },

  // My Duty
  async getMyDuties(): Promise<MyDutyItem[]> {
    return withFallback(
      async () => {
        const raw = await rawRequest<unknown>('/me/duties');
        return normalizeMyDuties(raw);
      },
      () => DEMO_MY_DUTIES,
    );
  },
};
