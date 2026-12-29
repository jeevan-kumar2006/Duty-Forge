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

async function rawRequest<T>(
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
    try {
      const refRes = await fetch(`${BASE}/auth/refresh`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: getRefreshToken() }),
      });
      if (refRes.ok) {
        const data = (await refRes.json()) as TokenResponse;
        saveTokens(data.access_token, data.refresh_token);
        return rawRequest<T>(path, options, false);
      }
    } catch {
      // fall through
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
      () => rawRequest<PersonnelLedger>(`/personnel/${personnelId}/ledger`),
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

  async getRoster(rosterId: string): Promise<Roster> {
    return withFallback(
      () => rawRequest<Roster>(`/rosters/${rosterId}`),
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

  // Leaves & Shockwave
  async getLeaves(state?: string): Promise<LeaveRequest[]> {
    const q = state ? `?state=${encodeURIComponent(state)}` : '';
    return withFallback(
      () => rawRequest<LeaveRequest[]>(`/leave${q}`),
      () => (state ? demoLeaves.filter((l) => l.state === state) : demoLeaves),
    );
  },

  async getLeaveBalances(personnelId: string): Promise<LeaveBalance[]> {
    return withFallback(
      () => rawRequest<LeaveBalance[]>(`/leave/balance/${personnelId}`),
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
        return {
          id: String(res.id),
          personnel_id: res.personnel_id,
          officer_label: payload.personnel_id,
          officer_name: payload.personnel_id,
          station_id: 1,
          kind: payload.kind,
          from_date: payload.from_date,
          to_date: payload.to_date,
          days: 1,
          state: res.state as LeaveRequest['state'],
          reason: payload.reason,
        };
      },
      () => {
        const created: LeaveRequest = {
          id: `lv-${Date.now()}`,
          personnel_id: payload.personnel_id,
          officer_label: 'PC-1823',
          officer_name: 'Naveen Poojary',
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
        suggestions: ['No critical cliffs detected in 72h horizon.'],
      },
    );
  },

  async decideLeave(leaveId: string, action: 'approve' | 'reject'): Promise<LeaveRequest> {
    return withFallback(
      () => rawRequest<LeaveRequest>(`/leave/${leaveId}/${action}`, { method: 'POST' }),
      () => {
        demoLeaves = demoLeaves.map((l) =>
          l.id === leaveId ? { ...l, state: action === 'approve' ? 'APPROVED' : 'REJECTED' } : l,
        );
        return demoLeaves.find((l) => l.id === leaveId)!;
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
      () => rawRequest<DistrictStationSummary[]>('/dashboard/district'),
      () => DEMO_DISTRICT_SUMMARY,
    );
  },

  async getShortages(): Promise<ShortageRow[]> {
    return withFallback(
      () => rawRequest<ShortageRow[]>('/shortages'),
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
      () => rawRequest<ForensicBurdenPoint[]>('/forensics/burden'),
      () => DEMO_FORENSICS_BURDEN,
    );
  },

  async getForensicsClusters(): Promise<ReasonCluster[]> {
    return withFallback(
      () => rawRequest<ReasonCluster[]>('/forensics/reason-clusters'),
      () => DEMO_REASON_CLUSTERS,
    );
  },

  async getForensicsFlags(): Promise<ForensicFlag[]> {
    return withFallback(
      () => rawRequest<ForensicFlag[]>('/forensics/flags'),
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
      () =>
        rawRequest<ReportJob>(`/reports/${code}?fmt=${fmt}`, {
          method: 'POST',
          body: JSON.stringify(params),
        }),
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
      () => rawRequest<AuditEntry[]>('/audit'),
      () => demoAudit,
    );
  },

  async verifyAuditChain(): Promise<AuditVerifyResult> {
    return withFallback(
      () => rawRequest<AuditVerifyResult>('/audit/verify'),
      () => DEMO_AUDIT_VERIFY,
    );
  },

  // Notifications & Broadcasts
  async getNotifications(): Promise<NotificationItem[]> {
    return withFallback(
      () => rawRequest<NotificationItem[]>('/notifications'),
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
