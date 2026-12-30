import { parseSmsMode, type SmsMode } from './smsMode';
import type {
  TokenResponse,
  Station,
  StationBoard,
  StationOverview,
  StationStrengthDetail,
  Personnel,
  PersonnelLedger,
  ServiceEvent,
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
  SpecialDeploymentEvent,
  ForensicBurdenPoint,
  ReasonCluster,
  ForensicFlag,
  ReportJob,
  AuditEntry,
  AuditVerifyResult,
  NotificationItem,
  BroadcastItem,
  MyDutyItem,
  GenerationOptionsPayload,
  GenerationOptionsResponse,
  RosterPreviewResult,
  SlotExplanationsResponse,
  OfficerExplanationResponse,
  RosterOfficerSummaryItem,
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
  const actingStationIds = Array.isArray(raw.acting_station_ids) ? (raw.acting_station_ids as number[]) : [];
  const capabilities = Array.isArray(raw.capabilities) ? (raw.capabilities as string[]) : [];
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
    station_ids: stationIds,
    subdivision_id:
      typeof raw.subdivision_id === 'number' ? raw.subdivision_id : subdivisionIds[0] ?? null,
    subdivision_ids: subdivisionIds,
    district_id: typeof raw.district_id === 'number' ? raw.district_id : districtIds[0] ?? null,
    district_ids: districtIds,
    personnel_id: typeof raw.personnel_id === 'string' ? raw.personnel_id : null,
    acting_for: typeof raw.acting_for === 'string' ? raw.acting_for : null,
    acting_for_name: typeof raw.acting_for_name === 'string' ? raw.acting_for_name : null,
    acting_station_ids: actingStationIds,
    acting_until: typeof raw.acting_until === 'string' ? raw.acting_until : null,
    home_workspace: typeof raw.home_workspace === 'string' ? raw.home_workspace : undefined,
    capabilities,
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
    if (stCode === 'OUT_OF_DISTRICT') {
      return { key: 'st-OUT_OF_DISTRICT', label_en: 'Out-of-District Duty', label_kn: 'ಜಿಲ್ಲಾ ಹೊರಗಿನ ಕರ್ತವ್ಯ' };
    }
    return { key: `st-${stCode}`, label_en: stCode.replace(/_/g, ' '), label_kn: stCode.replace(/_/g, ' ') };
  });
  if (!awayGroups.some((g) => g.label_en === 'Out-of-District Duty')) {
    awayGroups.push({ label_en: 'Out-of-District Duty', label_kn: 'ಜಿಲ್ಲಾ ಹೊರಗಿನ ಕರ್ತವ್ಯ', chips: [] });
  }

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
      acknowledged_at: typeof o.acknowledged_at === 'string' ? o.acknowledged_at : null,
      strain_su: Number(o.strain_su ?? (isNight ? 2.5 : 1.0)),
    };
  });
}

function normalizeExplain(raw: unknown, slotKey: string): Roster['assignments'][number]['explain'] {
  const e = raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : {};
  const termsRaw = (e.terms && typeof e.terms === 'object' ? e.terms : {}) as Record<string, unknown>;
  const featRaw = (e.features && typeof e.features === 'object' ? e.features : {}) as Record<string, unknown>;
  const gatesRaw = (e.gates && typeof e.gates === 'object' ? e.gates : {}) as Record<string, unknown>;
  const gates: Record<string, string> = {};
  for (const [k, v] of Object.entries(gatesRaw)) {
    gates[k] = typeof v === 'string' ? v : JSON.stringify(v);
  }
  const runnerUpsRaw = Array.isArray(e.runner_ups) ? (e.runner_ups as Record<string, unknown>[]) : [];
  return {
    v: Number(e.v ?? 1),
    pass: Number(e.pass ?? 0),
    slot: String(e.slot ?? slotKey),
    gates,
    score: Number(e.score ?? 0),
    terms: {
      L: Number(termsRaw.L ?? 0),
      N: Number(termsRaw.N ?? 0),
      R: Number(termsRaw.R ?? 0),
      C: Number(termsRaw.C ?? 0),
      K: Number(termsRaw.K ?? 0),
      E: Number(termsRaw.E ?? 0),
    },
    features: {
      su_28d: Number(featRaw.su_28d ?? 0),
      nights_28d: Number(featRaw.nights_28d ?? 0),
      repeats_14d: Number(featRaw.repeats_14d ?? 0),
    },
    runner_ups: runnerUpsRaw.map((r) => ({
      id: String(r.id ?? r.officer_id ?? ''),
      label: typeof r.label === 'string' ? r.label : undefined,
      score: Number(r.score ?? 0),
      delta: (r.delta && typeof r.delta === 'object' ? r.delta : {}) as Record<string, number>,
      why_lost: String(r.why_lost ?? r.reason ?? ''),
    })),
    rule_config_version: Number(e.rule_config_version ?? 1),
    engine_version: String(e.engine_version ?? '0.3.0'),
    snapshot_hash: String(e.snapshot_hash ?? ''),
  };
}

function normalizeRoster(raw: Record<string, unknown>, fallbackId = ''): Roster {
  const metricsRaw = (raw.metrics ?? {}) as Record<string, unknown>;
  const consRaw = (raw.conservation ?? {}) as Record<string, unknown>;
  const stationId = Number(raw.station_id ?? 1);
  const stationName = typeof raw.station_name === 'string' ? raw.station_name : undefined;

  let assignments: Roster['assignments'] = [];
  let unfilled: Roster['unfilled'] = [];

  if (Array.isArray(raw.slots)) {
    for (const sRaw of raw.slots as Record<string, unknown>[]) {
      const slotId = String(sRaw.id ?? '');
      const slotKey = String(sRaw.slot_key ?? slotId);
      const slotIx = Number(sRaw.slot_ix ?? 0);
      const tplCode = String(sRaw.tpl_code ?? '');
      const tplName = String(sRaw.tpl_name_en ?? tplCode);
      const category = (String(sRaw.category ?? 'STATION') as Roster['assignments'][number]['category']);
      const criticality = (String(sRaw.criticality ?? 'GENERAL') as Roster['assignments'][number]['criticality']);
      const isNight = Boolean(sRaw.is_night);
      const shift: 'DAY' | 'NIGHT' = isNight ? 'NIGHT' : 'DAY';
      const strainSu = Number(sRaw.strain_su ?? 1.0);
      const duringStart = String(sRaw.during_start ?? '');
      const duringEnd = String(sRaw.during_end ?? '');
      const dateStr = duringStart ? duringStart.slice(0, 10) : String(raw.start_date ?? '');
      const startT = duringStart.length >= 16 ? duringStart.slice(11, 16) : isNight ? '20:00' : '08:00';
      const endT = duringEnd.length >= 16 ? duringEnd.slice(11, 16) : isNight ? '08:00' : '20:00';

      const slotAssigns = Array.isArray(sRaw.assignments)
        ? (sRaw.assignments as Record<string, unknown>[])
        : [];
      for (const a of slotAssigns) {
        const memberRole = String(a.member_role ?? 'SOLO');
        const label = String(a.label ?? a.belt_no ?? a.personnel_id ?? '');
        const partner = slotAssigns.find(
          (other) => other.id !== a.id && other.personnel_id !== a.personnel_id,
        );
        assignments.push({
          id: String(a.id ?? `${slotId}-${a.personnel_id ?? ''}`),
          slot_id: slotId,
          slot_key: slotKey,
          slot_ix: slotIx,
          member_role: memberRole,
          tpl_code: tplCode,
          tpl_name: tplName,
          category,
          criticality,
          date: dateStr,
          shift,
          start_t: startT,
          end_t: endT,
          strain_su: strainSu,
          personnel_id: String(a.personnel_id ?? ''),
          officer_label: label,
          officer_name: String(a.name_en ?? label),
          rank: (String(a.rank ?? 'PC') as Rank),
          partner_label:
            memberRole === 'LEAD' && partner
              ? String(partner.label ?? partner.personnel_id ?? '')
              : null,
          dual_charge: Boolean(a.dual_charge),
          pinned: criticality === 'PINNED',
          source: (String(a.source ?? 'ENGINE') as Roster['assignments'][number]['source']),
          explain: normalizeExplain(a.explain, slotKey),
        });
      }

      if (sRaw.unfilled && typeof sRaw.unfilled === 'object') {
        const uf = sRaw.unfilled as Record<string, unknown>;
        const funnelRaw = Array.isArray(uf.funnel)
          ? (uf.funnel as Record<string, unknown>[])
          : Object.entries(uf)
              .filter(([k, v]) => typeof v === 'number' && !['required', 'deficit'].includes(k))
              .map(([stage, count]) => ({ stage, count: Number(count), drop: 0 }));
        const suggestions = Array.isArray(uf.suggestions)
          ? (uf.suggestions as unknown[]).map((s) => String(s))
          : [];
        unfilled.push({
          slot_id: slotId,
          station_id: stationId,
          station_name: stationName,
          tpl_code: String(uf.tpl_code ?? tplCode),
          tpl_name: tplName,
          date: dateStr,
          shift,
          criticality,
          dominant_gate: String(uf.dominant_gate ?? uf.dominant ?? 'UNFILLED'),
          funnel: funnelRaw.map((f) => ({
            stage: String(f.stage ?? ''),
            count: Number(f.count ?? 0),
            drop: Number(f.drop ?? 0),
          })),
          suggestions,
        });
      }
    }
  } else {
    assignments = Array.isArray(raw.assignments) ? (raw.assignments as Roster['assignments']) : [];
    unfilled = Array.isArray(raw.unfilled) ? (raw.unfilled as Roster['unfilled']) : [];
  }

  const filledCount = Number(
    metricsRaw.filled_count ?? metricsRaw.filled_slots ?? assignments.length,
  );
  const unfilledCount = Number(
    metricsRaw.unfilled_count ?? metricsRaw.unfilled_slots ?? unfilled.length,
  );

  const historyRaw = Array.isArray(raw.history) ? (raw.history as Record<string, unknown>[]) : [];
  const history = historyRaw.map((h, idx) => ({
    version: Number(h.version ?? raw.version ?? idx + 1),
    at: String(h.at ?? ''),
    actor: String(h.actor ?? 'system'),
    action: String(h.action ?? 'UPDATE'),
    reason_code: typeof h.reason_code === 'string' ? h.reason_code : undefined,
    reason_text: typeof h.reason_text === 'string' ? h.reason_text : undefined,
    summary: String(h.summary ?? h.note ?? h.action ?? ''),
    burden_delta: typeof h.burden_delta === 'number' ? h.burden_delta : undefined,
  }));

  return {
    id: String(raw.id ?? fallbackId),
    station_id: stationId,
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
      filled_count: filledCount,
      unfilled_count: unfilledCount,
      generation_ms: Number(metricsRaw.generation_ms ?? 0),
    },
    conservation_delta: Number(consRaw.delta ?? raw.conservation_delta ?? 0),
    open_drifts: Number(raw.open_drifts ?? 0),
    assignments,
    unfilled,
    history,
  };
}

function normalizeCandidates(raw: unknown): CandidateOption[] {
  const list = Array.isArray(raw)
    ? raw
    : raw && typeof raw === 'object' && Array.isArray((raw as Record<string, unknown>).candidates)
      ? ((raw as Record<string, unknown>).candidates as unknown[])
      : [];
  return list.map((it): CandidateOption => {
    const c = (it ?? {}) as Record<string, unknown>;
    const pid = String(c.personnel_id ?? c.officer_id ?? c.id ?? '');
    const label = String(c.label ?? pid);
    const hardFailed =
      typeof c.hard_gate_failed === 'string' && c.hard_gate_failed
        ? c.hard_gate_failed
        : Array.isArray(c.hard_violations) && c.hard_violations.length > 0
          ? String(c.hard_violations[0])
          : null;
    const softWarn =
      typeof c.soft_rule_warning === 'string' && c.soft_rule_warning
        ? c.soft_rule_warning
        : Array.isArray(c.soft_violations) && c.soft_violations.length > 0
          ? String(c.soft_violations[0])
          : null;
    return {
      personnel_id: pid,
      label,
      name: String(c.name ?? c.name_en ?? label),
      rank: (String(c.rank ?? 'PC') as Rank),
      score: Number(c.score ?? 0),
      su_28d: Number(c.su_28d ?? 0),
      nights_28d: Number(c.nights_28d ?? 0),
      eligible: c.eligible !== undefined ? Boolean(c.eligible) : !hardFailed,
      hard_gate_failed: hardFailed,
      soft_rule_warning: softWarn,
    };
  });
}

function normalizeHarvestResponse(
  raw: Record<string, unknown>,
  meta: {
    name: string;
    during_start: string;
    during_end: string;
    transit_hours: number;
    quota: Record<string, number>;
  },
): HarvestPlan {
  const draws = Array.isArray(raw.draws) ? (raw.draws as Record<string, unknown>[]) : [];
  const slack = Array.isArray(raw.station_slack)
    ? (raw.station_slack as Record<string, unknown>[])
    : [];
  const unmetMap = (raw.unmet && typeof raw.unmet === 'object' ? raw.unmet : {}) as Record<string, number>;
  const unmetReasons = (
    raw.unmet_reasons && typeof raw.unmet_reasons === 'object' ? raw.unmet_reasons : {}
  ) as Record<string, string>;

  const drawnTotal: Record<string, number> = {};
  const drawsByStation = new Map<number, HarvestPlan['stations'][number]['drawn']>();
  for (const d of draws) {
    const rank = (String(d.rank ?? 'PC') as Rank);
    const sid = Number(d.station_id ?? 0);
    drawnTotal[rank] = (drawnTotal[rank] ?? 0) + 1;
    const pid = String(d.officer_id ?? d.personnel_id ?? '');
    const list = drawsByStation.get(sid) ?? [];
    list.push({
      personnel_id: pid,
      label: String(d.label ?? pid),
      name_en: typeof d.name_en === 'string' ? d.name_en : undefined,
      rank,
      su_28d: Number(d.su_28d ?? 0),
      reason: typeof d.reason === 'string' ? d.reason : undefined,
    });
    drawsByStation.set(sid, list);
  }

  const stations: HarvestPlan['stations'] = slack.map((ss) => {
    const sid = Number(ss.station_id ?? 0);
    return {
      station_id: sid,
      station_name: String(ss.station_name ?? `Station #${sid}`),
      actual: Number(ss.actual ?? 0),
      free_before: Number(ss.free_before ?? 0),
      skeleton_required: Number(ss.skeleton_required ?? 0),
      floor_reserved: Number(ss.floor_reserved ?? 0),
      skeleton_locked: Boolean(ss.skeleton_ok ?? true),
      surplus_before: Number(ss.surplus_before ?? 0),
      drawn: drawsByStation.get(sid) ?? [],
      post_harvest_slack: Number(ss.surplus_after ?? 0),
    };
  });

  const unmet = Object.entries(unmetMap)
    .filter(([, count]) => Number(count) > 0)
    .map(([rank, count]) => ({
      rank,
      count: Number(count),
      reason: unmetReasons[rank] ?? 'Insufficient surplus above Survival Skeleton',
    }));

  return {
    event_name: meta.name,
    window: `${meta.during_start.slice(0, 16).replace('T', ' ')} → ${meta.during_end.slice(0, 16).replace('T', ' ')}`,
    transit_h: meta.transit_hours,
    latency_ms: Number(raw.elapsed_ms ?? raw.latency_ms ?? 0),
    quota: meta.quota,
    drawn_total: drawnTotal,
    unmet,
    stations,
    all_skeletons_locked: stations.every((s) => s.skeleton_locked),
  };
}

const BASE = '/api/v1';

export class ApiError extends Error {
  status: number;
  detail: unknown;
  gateId?: string;
  isSoftRule?: boolean;
  isNetworkError?: boolean;
  constructor(status: number, message: string, detail?: unknown, isNetworkError = false) {
    super(message);
    this.status = status;
    this.detail = detail;
    this.isNetworkError = isNetworkError;
    if (detail && typeof detail === 'object') {
      const d = detail as Record<string, unknown>;
      const nested = (d.detail && typeof d.detail === 'object' ? d.detail : d) as Record<string, unknown>;
      if (typeof nested.gate_id === 'string') this.gateId = nested.gate_id;
      if (typeof nested.soft_rule === 'boolean') this.isSoftRule = nested.soft_rule;
      if (nested.error === 'HARD_GATE_BLOCKED') this.isSoftRule = false;
      if (nested.error === 'SOFT_GATE_CONFIRM_REQUIRED') this.isSoftRule = true;
    }
  }
}

type OfflineListener = (offline: boolean) => void;
const offlineListeners = new Set<OfflineListener>();
let offlineMode = localStorage.getItem('df_demo_mode') === 'true';

export function isOfflineDemo(): boolean {
  return offlineMode;
}

export function onOfflineChange(fn: OfflineListener): () => void {
  offlineListeners.add(fn);
  fn(offlineMode);
  return () => offlineListeners.delete(fn);
}

export function setDemoMode(val: boolean) {
  if (val) {
    localStorage.setItem('df_demo_mode', 'true');
  } else {
    localStorage.removeItem('df_demo_mode');
  }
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
  resetDemoState();
}

let refreshInFlight: Promise<string | null> | null = null;

export async function refreshAccessToken(): Promise<string | null> {
  if (refreshInFlight) return refreshInFlight;
  const rt = getRefreshToken();
  if (!rt || rt.startsWith('demo-jwt-') || rt.startsWith('demo-ref-')) return null;

  refreshInFlight = (async () => {
    try {
      const refRes = await fetch(`${BASE}/auth/refresh`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: rt }),
      });
      if (!refRes.ok) return null;
      const data = normalizeTokenResponse((await refRes.json()) as Record<string, unknown>);
      if (!data.access_token) return null;
      saveTokens(data.access_token, data.refresh_token);
      localStorage.setItem('df_user', JSON.stringify(data.user));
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
  const tokenAtRequestStart = getToken();
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((options.headers as Record<string, string>) || {}),
  };
  if (tokenAtRequestStart) headers['Authorization'] = `Bearer ${tokenAtRequestStart}`;

  const timeoutMs = path.startsWith('/auth/login')
    ? 10000
    : path.startsWith('/rosters/generate') || path.startsWith('/rosters/preview')
      ? 45000
      : 25000;
  const controller = new AbortController();
  const timeoutId = window.setTimeout(() => controller.abort(), timeoutMs);

  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, {
      ...options,
      headers,
      signal: options.signal ?? controller.signal,
    });
  } catch {
    throw new ApiError(
      0,
      'Cannot reach the DutyForge backend server (timed out or offline). Your input has been preserved—check the backend and retry.',
      null,
      true,
    );
  } finally {
    window.clearTimeout(timeoutId);
  }

  if (res.status === 401 && retry && getRefreshToken()) {
    const newAccess = await refreshAccessToken();
    if (newAccess) {
      return rawRequest<T>(path, options, false);
    }
  }
  // Only expire the active session if the 401 belongs to the CURRENT token (never kick out a newly logged-in user)
  if (
    res.status === 401 &&
    !path.startsWith('/auth/login') &&
    tokenAtRequestStart &&
    getToken() === tokenAtRequestStart
  ) {
    clearTokens();
    window.dispatchEvent(new Event('df:auth-expired'));
  }

  if (!res.ok) {
    let body: unknown = null;
    let msg = `HTTP ${res.status}`;
    try {
      body = await res.json();
      if (body && typeof body === 'object' && 'detail' in body) {
        const d = (body as Record<string, unknown>).detail;
        if (typeof d === 'string') {
          msg = d;
        } else if (d && typeof d === 'object' && typeof (d as Record<string, unknown>).message === 'string') {
          msg = String((d as Record<string, unknown>).message);
        } else {
          msg = JSON.stringify(d);
        }
      }
    } catch {
      msg = res.statusText || msg;
    }
    const isProxyConnRefused = res.status === 500 && body === null;
    const isGatewayDown =
      res.status === 502 || res.status === 503 || res.status === 504 || isProxyConnRefused;
    if (isGatewayDown) {
      msg = 'Backend service unavailable. Your input has been preserved—start the backend or retry.';
    }
    throw new ApiError(res.status, msg, body, isGatewayDown);
  }

  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

async function withFallback<T>(fn: () => Promise<T>, fallback: () => T): Promise<T> {
  // Strictly separate live mode from labelled offline demo mode.
  // Never substitute demo credentials, records, or fake writes when live backend fails.
  if (offlineMode) {
    return fallback();
  }
  return fn();
}

// Local mutable state for explicitly selected offline demo mode
let demoBoard: StationBoard = structuredClone(DEMO_VINOBANAGAR_BOARD);
let demoPersonnel: Personnel[] = structuredClone(DEMO_PERSONNEL);
let demoRoster: Roster = structuredClone(DEMO_ROSTER);
let demoLeaves: LeaveRequest[] = structuredClone(DEMO_LEAVES);
let demoBroadcasts: BroadcastItem[] = structuredClone(DEMO_BROADCASTS);
let demoNotifications: NotificationItem[] = structuredClone(DEMO_NOTIFICATIONS);
let demoStations: Station[] = structuredClone(DEMO_STATIONS);
let demoPins: ContinuityPin[] = structuredClone(DEMO_PINS);
let demoAudit: AuditEntry[] = structuredClone(DEMO_AUDIT);

export function resetDemoState() {
  demoBoard = structuredClone(DEMO_VINOBANAGAR_BOARD);
  demoPersonnel = structuredClone(DEMO_PERSONNEL);
  demoRoster = structuredClone(DEMO_ROSTER);
  demoLeaves = structuredClone(DEMO_LEAVES);
  demoBroadcasts = structuredClone(DEMO_BROADCASTS);
  demoNotifications = structuredClone(DEMO_NOTIFICATIONS);
  demoStations = structuredClone(DEMO_STATIONS);
  demoPins = structuredClone(DEMO_PINS);
  demoAudit = structuredClone(DEMO_AUDIT);
}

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

  async logout(tokenOverride?: string | null): Promise<void> {
    const token = tokenOverride ?? getToken();
    if (!token || offlineMode || token.startsWith('demo-jwt-')) {
      clearTokens();
      return;
    }
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), 3000);
    try {
      await fetch(`${BASE}/auth/logout`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        signal: controller.signal,
      });
    } catch {
      // Best-effort server audit logout; local session is already cleared
    } finally {
      window.clearTimeout(timer);
    }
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
      async () => {
        const raw = await rawRequest<Record<string, unknown>[]>(`/stations/${stationId}/pins`);
        return (Array.isArray(raw) ? raw : []).map((item) => {
          const postCode = String(item.post_code ?? '');
          const pid = String(item.personnel_id ?? '');
          return {
            station_id: Number(item.station_id ?? stationId),
            post_code: postCode,
            post_label: String(item.post_label ?? postCode.replace(/_/g, ' ')),
            personnel_id: pid,
            officer_label: String(item.officer_label ?? item.label ?? pid),
            role: (item.role === 'ROTATING' ? 'ROTATING' : 'ANCHOR') as ContinuityPin['role'],
            ord: Number(item.ord ?? 1),
          };
        });
      },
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

  async getStationOverview(stationId: number): Promise<StationOverview> {
    return withFallback(
      async () => {
        const raw = await rawRequest<StationOverview>(`/dashboard/station/${stationId}`);
        return {
          ...raw,
          latest_roster: raw.latest_roster
            ? { ...raw.latest_roster, id: String(raw.latest_roster.id) }
            : null,
        };
      },
      () => {
        const st = demoStations.find((s) => s.id === stationId) || demoStations[0];
        const summary = DEMO_DISTRICT_SUMMARY.find((d) => d.station_id === stationId);
        return {
          station_id: st.id,
          name_en: st.name_en,
          name_kn: st.name_kn,
          actual_regular: summary?.actual ?? 47,
          auxiliary_hg: 5,
          open_drifts: summary?.open_drifts ?? 0,
          gini: summary?.gini ?? 0.11,
          latest_roster: {
            id: DEMO_ROSTER.id,
            state: DEMO_ROSTER.state,
            version: DEMO_ROSTER.version,
            metrics: DEMO_ROSTER.metrics as unknown as Record<string, unknown>,
          },
        };
      },
    );
  },

  async getStationStrength(stationId: number): Promise<StationStrengthDetail> {
    return withFallback(
      () => rawRequest<StationStrengthDetail>(`/stations/${stationId}/strength`),
      () => {
        const st = demoStations.find((s) => s.id === stationId) || demoStations[0];
        const summary = DEMO_DISTRICT_SUMMARY.find((d) => d.station_id === stationId);
        const rows = (summary?.by_rank ?? demoBoard.strength).map((r) => ({
          rank: r.rank,
          sanctioned: r.sanctioned,
          actual: r.actual,
          vacant: r.vacant,
        }));
        return {
          station_id: st.id,
          station_code: st.code,
          name_en: st.name_en,
          name_kn: st.name_kn,
          rows,
          sanctioned_total: rows.reduce((s, r) => s + r.sanctioned, 0),
          actual_total: rows.reduce((s, r) => s + r.actual, 0),
          vacant_total: rows.reduce((s, r) => s + r.vacant, 0),
          auxiliary_hg_count: 5,
        };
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

  async getPersonnelById(personnelId: string): Promise<Personnel> {
    return withFallback(
      () => rawRequest<Personnel>(`/personnel/${encodeURIComponent(personnelId)}`),
      () => {
        const found = demoPersonnel.find((p) => p.id === personnelId);
        if (found) return found;
        return {
          ...demoPersonnel[0],
          id: personnelId,
        };
      },
    );
  },

  async getPersonnelEvents(personnelId: string): Promise<ServiceEvent[]> {
    return withFallback(
      () => rawRequest<ServiceEvent[]>(`/personnel/${encodeURIComponent(personnelId)}/events`),
      () => [],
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
          hours_28d: typeof raw.hours_28d === 'number' ? raw.hours_28d : undefined,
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

  // Templates & Requirements
  async getTemplates(stationId?: number): Promise<DutyTemplate[]> {
    const q = stationId ? `?station_id=${stationId}` : '';
    return withFallback(
      () => rawRequest<DutyTemplate[]>(`/templates${q}`),
      () => DEMO_TEMPLATES,
    );
  },

  async getRequirements(stationId?: number): Promise<import('../types/api').DutyRequirement[]> {
    const q = stationId ? `?station_id=${stationId}` : '';
    return withFallback(
      () => rawRequest<import('../types/api').DutyRequirement[]>(`/requirements${q}`),
      () => [],
    );
  },

  async createRequirement(payload: {
    station_id: number;
    template_id: number;
    start_date: string;
    end_date: string;
    dow?: number[];
    headcount: number;
    priority?: number;
    location?: string;
    rank_mix?: string[];
    skill_overrides?: string[];
    holidays?: string[];
  }): Promise<import('../types/api').DutyRequirement> {
    return rawRequest<import('../types/api').DutyRequirement>('/requirements', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async updateRequirement(
    reqId: number,
    payload: Partial<{
      start_date: string;
      end_date: string;
      dow: number[];
      headcount: number;
      priority: number;
      location: string;
      cancelled: boolean;
    }>,
  ): Promise<import('../types/api').DutyRequirement> {
    return rawRequest<import('../types/api').DutyRequirement>(`/requirements/${reqId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  },

  async duplicateRequirement(
    reqId: number,
    start_date: string,
    end_date: string,
  ): Promise<import('../types/api').DutyRequirement> {
    return rawRequest<import('../types/api').DutyRequirement>(`/requirements/${reqId}/duplicate`, {
      method: 'POST',
      body: JSON.stringify({ start_date, end_date }),
    });
  },

  async cancelRequirement(reqId: number): Promise<{ ok: boolean }> {
    return rawRequest<{ ok: boolean }>(`/requirements/${reqId}/cancel`, { method: 'POST' });
  },

  async reviseRoster(rosterId: string, note?: string): Promise<Roster> {
    const raw = await rawRequest<Record<string, unknown>>(`/rosters/${rosterId}/revise`, {
      method: 'POST',
      body: JSON.stringify({ note }),
    });
    return normalizeRoster(raw);
  },

  async cancelLeave(leaveId: string, note?: string): Promise<{ ok: boolean; id: string; state: LeaveRequest['state'] }> {
    const raw = await rawRequest<Record<string, unknown>>(`/leave/${leaveId}/cancel`, {
      method: 'POST',
      body: JSON.stringify({ note }),
    });
    return {
      ok: Boolean(raw.ok ?? true),
      id: String(raw.id ?? leaveId),
      state: 'CANCELLED',
    };
  },

  // Rosters & Generation Studio
  async getGenerationOptions(
    stationId: number,
    startDate: string,
    period: Roster['period'] = 'WEEKLY',
  ): Promise<GenerationOptionsResponse> {
    return rawRequest<GenerationOptionsResponse>(
      `/rosters/generation-options?station_id=${stationId}&start_date=${encodeURIComponent(startDate)}&period=${encodeURIComponent(period)}`,
    );
  },

  async previewRoster(payload: {
    station_id: number;
    start_date: string;
    end_date?: string;
    period: Roster['period'];
    holidays?: string[];
    options?: GenerationOptionsPayload;
  }): Promise<RosterPreviewResult> {
    return rawRequest<RosterPreviewResult>('/rosters/preview', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async generateRoster(
    stationId: number,
    startDate: string,
    period: Roster['period'] = 'WEEKLY',
    extra?: { end_date?: string; holidays?: string[]; options?: GenerationOptionsPayload },
  ): Promise<Roster> {
    return withFallback(
      async () => {
        const raw = await rawRequest<Record<string, unknown>>('/rosters/generate', {
          method: 'POST',
          body: JSON.stringify({
            station_id: stationId,
            period,
            start_date: startDate,
            ...(extra?.end_date ? { end_date: extra.end_date } : {}),
            ...(extra?.holidays ? { holidays: extra.holidays } : {}),
            ...(extra?.options ? { options: extra.options } : {}),
          }),
        });
        return normalizeRoster(raw);
      },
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
        return normalizeRoster(raw, rosterId);
      },
      () => demoRoster,
    );
  },

  async getSlotExplanations(rosterId: string, slotId: string): Promise<SlotExplanationsResponse> {
    return rawRequest<SlotExplanationsResponse>(
      `/rosters/${encodeURIComponent(rosterId)}/explanations?slot_id=${encodeURIComponent(slotId)}`,
    );
  },

  async getOfficerExplanations(rosterId: string, personnelId: string): Promise<OfficerExplanationResponse> {
    return rawRequest<OfficerExplanationResponse>(
      `/rosters/${encodeURIComponent(rosterId)}/explanations?personnel_id=${encodeURIComponent(personnelId)}`,
    );
  },

  async getRosterOfficerSummaries(
    rosterId: string,
  ): Promise<{ roster_id: number; fairness_preset: string; officers: RosterOfficerSummaryItem[] }> {
    return rawRequest<{ roster_id: number; fairness_preset: string; officers: RosterOfficerSummaryItem[] }>(
      `/rosters/${encodeURIComponent(rosterId)}/explanations`,
    );
  },

  async getSlotCandidates(
    slotId: string,
    opts?: { excludePersonnelId?: string; memberRole?: string },
  ): Promise<CandidateOption[]> {
    return withFallback(
      async () => {
        const qs = new URLSearchParams();
        if (opts?.excludePersonnelId) qs.set('exclude_personnel_id', opts.excludePersonnelId);
        if (opts?.memberRole) qs.set('member_role', opts.memberRole);
        const suffix = qs.toString() ? `?${qs.toString()}` : '';
        const raw = await rawRequest<unknown>(`/slots/${slotId}/candidates${suffix}`);
        return normalizeCandidates(raw);
      },
      () =>
        opts?.excludePersonnelId
          ? DEMO_CANDIDATES.filter((c) => c.personnel_id !== opts.excludePersonnelId)
          : DEMO_CANDIDATES,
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
      async () => {
        await rawRequest<Record<string, unknown>>(`/rosters/${rosterId}/assignments`, {
          method: 'PATCH',
          headers: { 'If-Match': String(version) },
          body: JSON.stringify({
            ...payload,
            version,
            slot_id: Number(payload.slot_id),
          }),
        });
        // Always reload authoritative roster state from backend after override
        return api.getRoster(rosterId);
      },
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
            a.slot_id === payload.slot_id &&
            (!payload.removed_personnel || a.personnel_id === payload.removed_personnel) &&
            cand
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
      async () => {
        await rawRequest<Record<string, unknown>>(`/rosters/${rosterId}/${action}`, { method: 'POST' });
        // Reload authoritative roster state after workflow transition
        return api.getRoster(rosterId);
      },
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
    name: string;
    during_start: string;
    during_end: string;
    transit_hours: number;
    quota: Record<string, number>;
    station_ids?: number[];
  }): Promise<HarvestPlan> {
    return withFallback(
      async () => {
        const raw = await rawRequest<Record<string, unknown>>('/simulate/harvest', {
          method: 'POST',
          body: JSON.stringify(payload),
        });
        return normalizeHarvestResponse(raw, payload);
      },
      () => ({
        ...DEMO_HARVEST_PLAN,
        event_name: payload.name || DEMO_HARVEST_PLAN.event_name,
        window: `${payload.during_start.slice(0, 16).replace('T', ' ')} → ${payload.during_end.slice(0, 16).replace('T', ' ')}`,
        transit_h: payload.transit_hours,
        quota: payload.quota,
      }),
    );
  },

  async listSpecialDeployments(): Promise<SpecialDeploymentEvent[]> {
    return withFallback(
      async () => {
        const raw = await rawRequest<Record<string, unknown>[]>('/bandobast');
        if (!Array.isArray(raw)) return [];
        return raw.map((e) => {
          const drawn = Array.isArray(e.drawn_officers)
            ? (e.drawn_officers as SpecialDeploymentEvent['drawn_officers'])
            : [];
          return {
            id: Number(e.id ?? 0),
            name: String(e.name ?? 'Special Deployment'),
            during_start: String(e.during_start ?? ''),
            during_end: String(e.during_end ?? ''),
            location: String(e.location ?? ''),
            transit_hours: Number(e.transit_hours ?? 2),
            quota: (e.quota && typeof e.quota === 'object' ? e.quota : {}) as Record<string, number>,
            created_by: typeof e.created_by === 'string' ? e.created_by : null,
            created_at: typeof e.created_at === 'string' ? e.created_at : null,
            committed: Boolean(e.committed ?? drawn.length > 0),
            draws_count: Number(e.draws_count ?? drawn.length),
            drawn_officers: drawn,
          };
        });
      },
      () => [],
    );
  },

  async createSpecialDeployment(payload: {
    name: string;
    location: string;
    during_start: string;
    during_end: string;
    transit_hours: number;
    quota: Record<string, number>;
  }): Promise<{ id: number; name: string }> {
    return withFallback(
      () =>
        rawRequest<{ id: number; name: string }>('/bandobast', {
          method: 'POST',
          body: JSON.stringify(payload),
        }),
      () => ({ id: Date.now(), name: payload.name }),
    );
  },

  async commitSpecialDeployment(
    eventId: number,
    fallbackMeta?: { name: string; during_start: string; during_end: string; transit_hours: number; quota: Record<string, number> },
  ): Promise<HarvestPlan & { event_id: number }> {
    return withFallback(
      async () => {
        const raw = await rawRequest<Record<string, unknown>>(
          `/bandobast/${eventId}/commit-harvest`,
          { method: 'POST' },
        );
        const norm = normalizeHarvestResponse(raw, {
          name: fallbackMeta?.name ?? `Deployment #${eventId}`,
          during_start: fallbackMeta?.during_start ?? new Date().toISOString(),
          during_end: fallbackMeta?.during_end ?? new Date().toISOString(),
          transit_hours: fallbackMeta?.transit_hours ?? 2,
          quota: fallbackMeta?.quota ?? {},
        });
        return { ...norm, event_id: Number(raw.event_id ?? eventId) };
      },
      () => ({
        ...DEMO_HARVEST_PLAN,
        event_id: eventId,
        event_name: fallbackMeta?.name ?? DEMO_HARVEST_PLAN.event_name,
      }),
    );
  },

  async deleteSpecialDeployment(eventId: number): Promise<{ ok: boolean; id: number }> {
    return withFallback(
      () =>
        rawRequest<{ ok: boolean; id: number }>(`/bandobast/${eventId}`, {
          method: 'DELETE',
        }),
      () => ({ ok: true, id: eventId }),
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
        const qs = new URLSearchParams({ fmt });
        const rawStation = params.station_id ?? params.station;
        if (rawStation && rawStation !== 'ALL' && /^\d+$/.test(rawStation)) {
          qs.set('station_id', rawStation);
        }
        if (params.from_date) qs.set('from_date', params.from_date);
        if (params.to_date) qs.set('to_date', params.to_date);
        const raw = await rawRequest<Record<string, unknown>>(`/reports/${code}?${qs.toString()}`, {
          method: 'POST',
        });
        const actualFmt = (String(raw.fmt ?? fmt) as ReportJob['fmt']);
        return {
          id: String(raw.id ?? raw.job_id ?? `rpt-${code}-${Date.now()}`),
          code: (String(raw.code ?? code) as ReportJob['code']),
          title_en: String(raw.title_en ?? `Report ${code}`),
          title_kn: String(raw.title_kn ?? `ವರದಿ ${code}`),
          fmt: actualFmt,
          requested_fmt: (String(raw.requested_fmt ?? fmt) as ReportJob['fmt']),
          fallback_notice: typeof raw.fallback_notice === 'string' ? raw.fallback_notice : null,
          sha256: String(raw.sha256 ?? ''),
          generated_at: String(raw.generated_at ?? raw.at ?? new Date().toISOString()),
          generated_by: String(raw.generated_by ?? raw.by_user ?? 'DCRB Oversight'),
          download_url: typeof raw.download_url === 'string' ? raw.download_url : undefined,
        };
      },
      () => ({
        id: `rpt-${code}-${Date.now()}`,
        code,
        title_en: `Report ${code}`,
        title_kn: `ವರದಿ ${code}`,
        fmt,
        requested_fmt: fmt,
        fallback_notice: null,
        sha256: `${code.toLowerCase()}a981fe33bc10248d99a742f12e01d8c370ab92e`,
        generated_at: new Date().toISOString(),
        generated_by: 'DCRB Oversight',
        download_url: undefined,
      }),
    );
  },

  async downloadReportFile(downloadUrl: string, filename: string): Promise<void> {
    const token = getToken();
    const res = await fetch(downloadUrl, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) {
      throw new ApiError(res.status, `Download failed (HTTP ${res.status})`);
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  },

  async updateStationCases(
    stationId: number,
    onDate: string,
    counts: Record<string, number>,
  ): Promise<{ ok: boolean }> {
    return withFallback(
      () =>
        rawRequest<{ ok: boolean }>(`/stations/${stationId}/cases`, {
          method: 'PUT',
          body: JSON.stringify({ on_date: onDate, counts }),
        }),
      () => {
        demoBoard = {
          ...demoBoard,
          cases: demoBoard.cases.map((c) => ({
            ...c,
            n: counts[c.head] ?? c.n,
          })),
        };
        return { ok: true };
      },
    );
  },

  // Live Rotation Simulator, Capacity Weekly Offs, & Out-of-District Deployments
  async planWeeklyOffs(payload: {
    station_id: number;
    start_date: string;
    days?: number;
    officer_ids?: string[];
    target_rank?: string;
    min_reserve_floor?: number;
  }) {
    return rawRequest<any>('/rotation/weekly-off/plan', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async runLiveSimulator(payload: {
    station_id: number;
    start_date: string;
    days?: number;
    scenario_label?: string;
    disruptions: {
      kind: 'LEAVE' | 'ABSENCE' | 'WEEKLY_OFF' | 'EMERGENCY' | 'OUT_OF_DISTRICT';
      officer_id: string;
      start_date: string;
      end_date?: string;
      destination?: string;
      reason?: string;
      travel_hours?: number;
      recovery_hours?: number;
    }[];
    weekly_off_officer_ids?: string[];
  }) {
    return rawRequest<any>('/rotation/simulate', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async applySimulatedRecovery(payload: {
    station_id: number;
    roster_id?: number;
    moves: {
      slot_key: string;
      removed_officer_id: string;
      replacement_officer_id: string;
      reason: string;
    }[];
    note?: string;
  }) {
    return rawRequest<{ ok: boolean; roster_id: number; version: number; applied_moves: number }>(
      '/rotation/simulate/apply',
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    );
  },

  async runJudgesDemoScenario() {
    return rawRequest<any>('/rotation/demo-scenario', { method: 'POST' });
  },

  async getOutOfDistrictDeployments(stationId?: number) {
    const qs = stationId ? `?station_id=${stationId}` : '';
    return rawRequest<any[]>(`/deployments/out-of-district${qs}`);
  },

  async createOutOfDistrictDeployment(payload: {
    station_id: number;
    personnel_id: string;
    kind: 'SCHEDULED' | 'EMERGENCY';
    destination: string;
    authority: string;
    purpose?: string;
    depart_at: string;
    return_at: string;
    travel_hours: number;
    recovery_hours: number;
  }) {
    return rawRequest<any>('/deployments/out-of-district', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async markOutOfDistrictReturned(depId: number) {
    return rawRequest<{ ok: boolean; id: number; status: string }>(
      `/deployments/out-of-district/${depId}/return`,
      { method: 'POST' },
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
          const kind = (rawKind || 'ROSTER_PUBLISHED') as NotificationItem['kind'];
          const prettyKind = rawKind
            .toLowerCase()
            .split('_')
            .map((w) => (w ? w[0].toUpperCase() + w.slice(1) : ''))
            .join(' ');
          const rawBody =
            item.body ??
            payload.message ??
            payload.body ??
            (payload.incident_id
              ? `Assigned to incident #${String(payload.incident_id).slice(0, 8)}`
              : rawKind === 'LEAVE_APPROVED'
                ? 'Your leave request has been approved by command.'
                : rawKind === 'LEAVE_REJECTED'
                  ? 'Your leave request was not approved.'
                  : '');
          return {
            id: String(item.id ?? `n-${idx}`),
            kind,
            title: String(item.title ?? payload.title ?? prettyKind),
            body: String(rawBody),
            created_at: String(item.created_at ?? '').slice(0, 16).replace('T', ' '),
            read: Boolean(item.read ?? item.read_at),
          };
        });
      },
      () => demoNotifications,
    );
  },

  async getSmsMode(): Promise<SmsMode> {
    if (isOfflineDemo()) throw new Error('SMS requires an online session.');
    return parseSmsMode(await rawRequest<unknown>('/notifications/sms/mode'));
  },

  async setSmsMode(enabled: boolean): Promise<{ enabled: boolean }> {
    if (isOfflineDemo()) throw new Error('SMS requires an online session.');
    // The keyboard shortcut can bypass the panel. Check compatibility before arming.
    if (enabled) {
      const status = await api.getSmsMode();
      if (status.problems.length) throw new Error(status.problems.join('. '));
    }
    const result = await rawRequest<unknown>('/notifications/sms/mode', {
      method: 'POST', body: JSON.stringify({ enabled }),
    });
    if (!enabled && (result as {enabled?: boolean} | null)?.enabled === false) return {enabled: false};
    return parseSmsMode(result);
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
    sms?: boolean;
    station_id: number;
    body_en: string;
    body_kn: string;
    author: string;
  }): Promise<BroadcastItem & {sms_queued?: number}> {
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

  async acknowledgeDuty(assignmentId: string): Promise<{ ok: boolean; acknowledged_at: string }> {
    return withFallback(
      () =>
        rawRequest<{ ok: boolean; acknowledged_at: string }>(`/me/duties/${assignmentId}/acknowledge`, {
          method: 'POST',
        }),
      () => ({ ok: true, acknowledged_at: new Date().toISOString() }),
    );
  },
};
