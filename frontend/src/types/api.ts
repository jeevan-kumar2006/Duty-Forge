export type Rank = 'PI' | 'PSI' | 'ASI' | 'HC' | 'PC' | 'HG';
export type Gender = 'M' | 'F';
export type Cadre = 'CIVIL' | 'ARMED' | 'AUX';
export type Role =
  | 'SP'
  | 'DYSP'
  | 'DCRB'
  | 'SHO'
  | 'ACTING_PSI'
  | 'SW'
  | 'ASW'
  | 'PERSONNEL'
  | 'SYSADMIN';

export type DutyStatus =
  | 'AVAILABLE'
  | 'ACTIVE_DUTY'
  | 'POST_NIGHT_REST'
  | 'W_OFF'
  | 'CL'
  | 'EL'
  | 'C_OFF'
  | 'COM_LEAVE'
  | 'DUE_FROM_LEAVE'
  | 'ABSENT'
  | 'TRAINING'
  | 'OOD'
  | 'SPL_DUTY';

export type Bucket = 'ACTIVE' | 'REST' | 'LEAVE_WOFF' | 'ABSENT' | 'AWAY' | 'RESERVE';
export type Criticality = 'CRITICAL_HANDOVER' | 'STATUTORY' | 'PAIRED' | 'PINNED' | 'GENERAL';
export type Category =
  | 'STATION'
  | 'BEAT_PATROL'
  | 'COURT'
  | 'TRAFFIC'
  | 'INVESTIGATION'
  | 'TRAINING'
  | 'SPL_EMERGENCY';

export type RosterState = 'DRAFT' | 'PROPOSED' | 'APPROVED' | 'PUBLISHED' | 'SUPERSEDED';
export type OverrideAction = 'ADD' | 'REMOVE' | 'SWAP' | 'REPLACE' | 'FORCE_SOFT';
export type LeaveState = 'PENDING' | 'APPROVED' | 'REJECTED' | 'CANCELLED';

export interface AuthUser {
  id: string;
  username: string;
  role: Role;
  name_en: string;
  name_kn?: string;
  station_id?: number | null;
  station_ids?: number[];
  subdivision_id?: number | null;
  subdivision_ids?: number[];
  district_id?: number | null;
  district_ids?: number[];
  personnel_id?: string | null;
  acting_for?: string | null;
  acting_for_name?: string | null;
  acting_station_ids?: number[];
  acting_until?: string | null;
  home_workspace?: string;
  capabilities?: string[];
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  user: AuthUser;
}

export interface Station {
  id: number;
  subdivision_id: number;
  subdivision_name?: string;
  code: string;
  name_en: string;
  name_kn: string;
  rule_config_json: RuleConfig;
  rule_config_version: number;
}

export interface StationOverview {
  station_id: number;
  name_en: string;
  name_kn: string;
  actual_regular: number;
  auxiliary_hg: number;
  open_drifts: number;
  gini: number;
  latest_roster: {
    id: string;
    state: RosterState;
    version: number;
    metrics?: Record<string, unknown>;
  } | null;
}

export interface StationStrengthDetail {
  station_id: number;
  station_code: string;
  name_en: string;
  name_kn: string;
  rows: Pick<RankStrength, 'rank' | 'sanctioned' | 'actual' | 'vacant'>[];
  sanctioned_total: number;
  actual_total: number;
  vacant_total: number;
  auxiliary_hg_count: number;
}

export interface RankStrength {
  rank: Exclude<Rank, 'HG'>;
  sanctioned: number;
  actual: number;
  ood: number;
  vacant: number;
  present: number;
  available: number;
  deployed: number;
}

export interface Personnel {
  id: string;
  station_id: number;
  belt_no: string;
  official_id: string;
  name_en: string;
  name_kn?: string;
  rank: Rank;
  gender: Gender;
  cadre: Cadre;
  label?: string;
  is_auxiliary: boolean;
  doj: string;
  phone_masked?: string;
  skills: string[];
  active: boolean;
  current_status?: DutyStatus;
  pinned_post?: string | null;
  su_28d?: number;
  nights_28d?: number;
}

export interface ServiceEvent {
  id: number;
  personnel_id: string;
  kind: 'TRANSFER' | 'PROMOTION' | 'DEPUTATION' | 'TRAINING' | 'OOD' | 'REVERSION';
  from_station?: number;
  to_station?: number;
  from_rank?: Rank;
  to_rank?: Rank;
  effective_from: string;
  effective_to?: string;
  order_ref?: string;
}

export interface CoffCredit {
  id: number;
  personnel_id: string;
  earned_on: string;
  expires_on: string;
  state: 'ESCROW' | 'REDEEMED' | 'EXPIRED';
  source_note?: string;
}

export interface PersonnelLedger {
  personnel_id: string;
  su_28d: number;
  hours_28d?: number;
  station_median_su: number;
  nights_28d: number;
  consec_nights: number;
  coff_credits: CoffCredit[];
  history: { nights?: number; date: string; duty: string; su: number; is_night: boolean }[];
}

export interface CaseHeadCount {
  head: 'FIR' | 'UDR' | 'KP_ACT' | 'DP' | 'FA';
  n: number;
}

export interface DriftFlag {
  id: number;
  code: 'D1' | 'D2' | 'D3' | 'D4' | string;
  station_id: number;
  block_start: string;
  kind: 'MISSING' | 'DOUBLE' | 'UNRECORDED_TRANSITION' | 'NOT_IN_ROLLCALL';
  personnel_id?: string | null;
  officer_label?: string;
  rule_hit: string;
  detail_en: string;
  detail_kn: string;
  suggested_action: string;
  resolved_by?: string | null;
}

export interface BoardBucketGroup {
  label_en: string;
  label_kn: string;
  chips: {
    id: string;
    label: string;
    detail?: string;
    pinned?: boolean;
    dual_charge?: boolean;
    partner?: string;
    status?: DutyStatus;
    drift?: string;
  }[];
}

export interface StationBoard {
  station_id: number;
  station_code: string;
  station_name_en: string;
  station_name_kn: string;
  date: string;
  strength: RankStrength[];
  cases: CaseHeadCount[];
  supervision: {
    pi: string;
    station_charge: string;
    acting: boolean;
  };
  rollcall_pool: BoardBucketGroup[];
  on_leave: BoardBucketGroup[];
  on_duty_night: BoardBucketGroup[];
  day_duty: BoardBucketGroup[];
  aux_hg: {
    label: string;
    assignment: string;
    paired_with?: string;
    status: string;
  }[];
  conservation: {
    delta: number;
    actual_total: number;
    bucketed_total: number;
    missing: string[];
    double: string[];
    publishable: boolean;
  };
  drifts: DriftFlag[];
}

export interface RuleConfig {
  shift_blocks: { code: string; start: string; end: string }[];
  rollcall_time: string;
  min_rest_hours: number;
  post_night_rest_hours: number;
  max_consecutive_nights: number;
  max_nights_per_week: number;
  night_cadence: { mode: 'ROTATE' | 'BLOCK'; block_len: number };
  weekly_off_per_7d: number;
  coff_expiry_days: number;
  cl_approval: {
    auto_if_slack_ge: number;
    sho_required_if_days_gt: number;
    dysp_required_if_days_gt: number;
  };
  leave_preflight_horizon_h: number;
  wpc_night: { allowed_posts: string[]; latest_end: string; require_pair: boolean };
  women_posts: string[];
  hg_barred_posts: string[];
  hg_solo_allowed: boolean;
  dual_charge_pairs: [string, string][];
  pinned_posts: string[];
  anchor_release: boolean;
  court_scaling: { SUN: number; SAT2: number; SAT4: number; HOLIDAY: number };
  transit_buffer_hours: { default: number; by_location: Record<string, number> };
  strain_decay: number;
  fairness_window_days: number;
  repeat_window_days: number;
  weights: { L: number; N: number; R: number; C: number; K: number; E: number };
  survival_skeleton: string[];
  harvest_protect_pins: boolean;
  min_general_floor: number;
  domino: {
    max_hops: number;
    alpha: number;
    beta: number;
    gamma: number;
    drop_allowed_criticality: string;
  };
  override_reason_min_chars: number;
  reason_codes: string[];
  radar: { z_flag: number; concentration: number; gini_alert: number; vague_tau: number };
}

export interface DutyTemplate {
  id: number;
  station_id?: number | null;
  code: string;
  name_en: string;
  name_kn: string;
  category: Category;
  criticality: Criticality;
  start_t: string;
  end_t: string;
  is_night: boolean;
  strain_su: number;
  allowed_ranks: Rank[];
  skill_req: string[];
  gender_req?: Gender | null;
  court_scaling?: boolean;
  handover_chain?: string | null;
}

export interface DutyRequirement {
  id: number;
  station_id: number;
  template_id: number;
  template_code?: string | null;
  template_name_en?: string | null;
  template_name_kn?: string | null;
  is_night?: boolean;
  start_date: string;
  end_date: string;
  dow: number[];
  headcount: number;
  priority: number;
  location?: string | null;
  rank_mix?: Rank[] | null;
  skill_overrides?: string[] | null;
  holidays?: string[];
  cancelled?: boolean;
}

export interface ContinuityPin {
  station_id: number;
  post_code: string;
  post_label: string;
  personnel_id: string;
  officer_label: string;
  role: 'ANCHOR' | 'UNDERSTUDY';
  ord: number;
}

export interface ExplainJson {
  v: number;
  pass: number;
  slot: string;
  gates: Record<string, string>;
  score: number;
  terms: { L: number; N: number; R: number; C: number; K: number; E: number };
  features: { su_28d: number; nights_28d: number; repeats_14d: number };
  runner_ups: {
    id: string;
    label?: string;
    score: number;
    delta: Record<string, number>;
    why_lost: string;
  }[];
  rule_config_version: number;
  engine_version: string;
  snapshot_hash: string;
}

export interface RosterAssignment {
  id: string;
  slot_id: string;
  slot_key?: string;
  slot_ix?: number;
  member_role?: 'LEAD' | 'PARTNER' | 'SOLO' | string;
  tpl_code: string;
  tpl_name: string;
  category: Category;
  criticality: Criticality;
  date: string;
  shift: 'DAY' | 'NIGHT';
  start_t: string;
  end_t: string;
  strain_su: number;
  personnel_id: string;
  officer_label: string;
  officer_name: string;
  rank: Rank;
  partner_label?: string | null;
  dual_charge?: boolean;
  pinned?: boolean;
  source: 'ENGINE' | 'OVERRIDE' | 'DOMINO' | 'HARVEST' | 'UNDERSTUDY';
  explain: ExplainJson;
}

export interface UnfilledFunnelStep {
  stage: string;
  count: number;
  drop: number;
}

export interface UnfilledSlot {
  slot_id: string;
  station_id: number;
  station_name?: string;
  tpl_code: string;
  tpl_name: string;
  date: string;
  shift: 'DAY' | 'NIGHT';
  criticality: Criticality;
  dominant_gate: string;
  funnel: UnfilledFunnelStep[];
  suggestions: string[];
}

export interface RosterVersionDiff {
  version: number;
  at: string;
  actor: string;
  action: string;
  reason_code?: string;
  reason_text?: string;
  summary: string;
  burden_delta?: number;
}

export interface Roster {
  id: string;
  station_id: number;
  period: 'DAILY' | 'WEEKLY' | 'MONTHLY';
  start_date: string;
  end_date: string;
  state: RosterState;
  version: number;
  engine_version: string;
  rule_config_version: number;
  proposal_hash: string;
  snapshot_hash: string;
  metrics: {
    gini: number;
    max_consec_nights: number;
    filled_count: number;
    unfilled_count: number;
    generation_ms: number;
  };
  conservation_delta: number;
  open_drifts: number;
  assignments: RosterAssignment[];
  unfilled: UnfilledSlot[];
  history: RosterVersionDiff[];
}

export interface CandidateOption {
  personnel_id: string;
  label: string;
  name: string;
  rank: Rank;
  score: number;
  su_28d: number;
  nights_28d: number;
  eligible: boolean;
  hard_gate_failed?: string | null;
  soft_rule_warning?: string | null;
}

export interface LeaveBalance {
  kind: 'CL' | 'EL' | 'C_OFF' | 'COM_LEAVE';
  credit: number;
  used: number;
  remaining: number;
}

export interface ShockwaveCliff {
  block_start: string;
  tpl_code: string;
  tpl_name: string;
  base_slack: number;
  new_slack: number;
  cause: string;
}

export interface ShockwaveReport {
  ok: boolean;
  latency_ms: number;
  horizon_h: number;
  cliffs: ShockwaveCliff[];
  first_cliff?: ShockwaveCliff | null;
  suggestions: string[];
}

export interface LeaveRequest {
  id: string;
  personnel_id: string;
  officer_label: string;
  officer_name: string;
  station_id: number;
  kind: 'CL' | 'EL' | 'C_OFF' | 'COM_LEAVE' | 'W_OFF';
  from_date: string;
  to_date: string;
  days: number;
  state: LeaveState;
  reason?: string;
  preflight?: ShockwaveReport | null;
}

export interface DominoStep {
  hop: number;
  officer_label: string;
  officer_name: string;
  from_slot: string;
  to_slot: string;
  delta_su: number;
  note: string;
}

export interface DominoPlan {
  id: string;
  roster_id: string;
  trigger_slot: string;
  absent_officer: string;
  hops: number;
  cost: number;
  steps: DominoStep[];
  state: 'PROPOSED' | 'COMMITTED' | 'REJECTED';
  resulting_delta: number;
}

export interface DistrictStationSummary {
  latitude?: number | null;
  longitude?: number | null;
  location_source?: string | null;
  open_incident_count?: number;
  station_id: number;
  code: string;
  name_en: string;
  name_kn: string;
  subdivision_id: number;
  subdivision_name: string;
  sanctioned: number;
  actual: number;
  vacant: number;
  available: number;
  deployed: number | null;
  deficit: number;
  gini: number;
  open_drifts: number;
  by_rank: Pick<RankStrength, 'rank' | 'sanctioned' | 'actual' | 'vacant'>[];
}

export interface ShortageRow {
  station_id: number;
  station_name: string;
  rank: string;
  block: string;
  required: number;
  eligible: number | null;
  deficit: number;
  dominant_cause: string;
}

export interface HarvestDrawnOfficer {
  personnel_id: string;
  label: string;
  name_en?: string;
  rank: Rank;
  su_28d: number;
  reason?: string;
}

export interface HarvestStationResult {
  station_id: number;
  station_name: string;
  actual: number;
  free_before?: number;
  skeleton_required: number;
  floor_reserved?: number;
  skeleton_locked: boolean;
  surplus_before: number;
  drawn: HarvestDrawnOfficer[];
  post_harvest_slack: number;
}

export interface HarvestPlan {
  event_name: string;
  window: string;
  transit_h: number;
  latency_ms: number;
  quota: Record<string, number>;
  drawn_total: Record<string, number>;
  unmet: { rank: string; count: number; reason: string }[];
  stations: HarvestStationResult[];
  all_skeletons_locked: boolean;
}

export interface SpecialDeploymentEvent {
  id: number;
  name: string;
  during_start: string;
  during_end: string;
  location: string;
  transit_hours: number;
  quota: Record<string, number>;
  created_by?: string | null;
  created_at?: string | null;
  committed: boolean;
  draws_count: number;
  drawn_officers: {
    personnel_id: string;
    station_id: number;
    label: string;
    name_en?: string;
    rank: Rank;
    su_28d: number;
  }[];
}

export interface ForensicBurdenPoint {
  personnel_id: string;
  label: string;
  station_name: string;
  rank: Rank;
  su_added: number;
  su_removed: number;
  net_burden: number;
  z_score: number;
  override_count: number;
  flagged: boolean;
}

export interface ReasonCluster {
  cluster_id: number;
  label: 'VAGUE' | 'SPECIFIC' | 'OPERATIONAL' | 'MEDICAL' | 'ADMINISTRATIVE';
  count: number;
  share_pct: number;
  vague_score: number;
  examples: string[];
}

export interface ForensicFlag {
  id: string;
  severity?: 'HIGH' | 'MEDIUM' | 'LOW';
  kind: string;
  station_name: string;
  summary: string;
  detail: string;
  advisory: true;
}

export interface ReportJob {
  id: string;
  code: 'R1' | 'R2' | 'R3' | 'R4' | 'R5' | 'R6' | 'R7' | 'R8' | 'R9';
  title_en: string;
  title_kn: string;
  fmt: 'pdf' | 'csv' | 'html';
  requested_fmt?: 'pdf' | 'csv' | 'html';
  fallback_notice?: string | null;
  sha256: string;
  generated_at: string;
  generated_by: string;
  download_url?: string;
}

export interface AuditEntry {
  id: number;
  at: string;
  actor: string;
  actor_role: Role;
  acting_for?: string | null;
  station_id?: number | null;
  action: string;
  entity: string;
  entity_id: string;
  reason?: string | null;
  prev_hash: string;
  row_hash: string;
}

export interface AuditVerifyResult {
  ok: boolean;
  checked_rows: number;
  broken_row_id?: number | null;
  last_hash: string;
  verified_at: string;
}

export interface NotificationItem {
  important?: boolean;
  id: string;
  kind: 'NOTICE' | 'ROSTER_PUBLISHED' | 'DUTY_CHANGED' | 'DOMINO_ALERT' | 'SHORTAGE' | 'APPROVAL' | 'REMINDER' | `INCIDENT_${string}`;
  title: string;
  body: string;
  created_at: string;
  read: boolean;
}

export interface BroadcastItem {
  id: string;
  station_id: number;
  author: string;
  body_en: string;
  body_kn: string;
  at: string;
}

export interface MyDutyItem {
  id: string;
  date: string;
  shift: 'DAY' | 'NIGHT';
  start_t: string;
  end_t: string;
  tpl_name: string;
  category: Category;
  location: string;
  partner_label?: string | null;
  reminder_active?: boolean;
  changed?: boolean;
  acknowledged_at?: string | null;
  strain_su: number;
}

export type FairnessPresetCode = 'BALANCED' | 'MINIMIZE_NIGHTS' | 'STRICT_ROTATION' | 'EXPERIENCE_FIRST';

export interface GenerationOptionsPayload {
  fairness_preset: FairnessPresetCode;
  include_templates?: string[];
  template_headcount_overrides?: Record<string, number>;
  rule_overrides?: Record<string, unknown>;
  excluded_officer_ids?: string[];
  save_rules_as_default?: boolean;
}

export interface GenerationDutyOption {
  template_id: number;
  code: string;
  name_en: string;
  name_kn: string;
  category: Category;
  criticality: Criticality;
  is_night: boolean;
  start_t: string;
  end_t: string;
  headcount: number;
  allowed_ranks: string[];
  location: string;
  enabled: boolean;
}

export interface GenerationOfficerReadiness {
  personnel_id: string;
  label: string;
  name_en: string;
  name_kn?: string | null;
  rank: Rank;
  is_auxiliary: boolean;
  pinned_post?: string | null;
  readiness: 'READY' | 'ON_LEAVE' | 'TRAINING_AWAY' | 'ABSENT' | 'HOME_GUARD';
  note: string;
}

export interface GenerationOptionsResponse {
  station_id: number;
  station_name_en: string;
  station_name_kn: string;
  period: Roster['period'];
  start_date: string;
  end_date: string;
  duties: GenerationDutyOption[];
  presets: {
    code: FairnessPresetCode;
    label_en: string;
    label_kn: string;
    description_en: string;
    weights: Record<string, number>;
  }[];
  current_rules: {
    min_rest_hours: number;
    post_night_rest_hours: number;
    max_consecutive_nights: number;
    max_nights_per_week: number;
    anchor_release: boolean;
    court_scaling: Record<string, number>;
    weights: Record<string, number>;
  };
  readiness_counts: {
    ready: number;
    on_leave: number;
    training_away: number;
    absent: number;
    home_guard: number;
  };
  officers: GenerationOfficerReadiness[];
}

export interface RosterPreviewResult {
  ok: boolean;
  start_date: string;
  end_date: string;
  elapsed_ms: number;
  total_slots: number;
  filled_slots: number;
  unfilled_slots: number;
  gini: number;
  max_consec_nights: number;
  officers_assigned: number;
  total_officers: number;
  unfilled_warnings: {
    slot_key: string;
    tpl_code: string;
    dominant_gate: string;
    suggestions: string[];
  }[];
}

export interface SlotOfficerEvaluationItem {
  id: number;
  slot_id: number;
  slot_key: string;
  tpl_code: string;
  tpl_name_en: string;
  tpl_name_kn: string;
  date: string;
  is_night: boolean;
  personnel_id: string;
  officer_label: string;
  officer_name_en: string;
  officer_name_kn?: string | null;
  rank: Rank;
  member_role: string;
  verdict: 'SELECTED' | 'RECOMMENDED' | 'NOT_RECOMMENDED' | 'EXCLUDED';
  rank_position?: number | null;
  total_score?: number | null;
  primary_reason_en: string;
  primary_reason_kn: string;
  failed_hard_gates: { gate: string; label: string; label_kn?: string; detail: string; severity: string }[];
  soft_warnings: { gate: string; label: string; label_kn?: string; detail: string; severity: string }[];
  score_factors: {
    su_28d?: number;
    station_avg_su?: number;
    nights_28d?: number;
    terms?: Record<string, number>;
  };
}

export interface SlotExplanationsResponse {
  roster_id: number;
  slot_id: number;
  selected: SlotOfficerEvaluationItem[];
  recommended: SlotOfficerEvaluationItem[];
  not_recommended: SlotOfficerEvaluationItem[];
  excluded: SlotOfficerEvaluationItem[];
  total_evaluated: number;
}

export interface RosterOfficerSummaryItem {
  personnel_id: string;
  officer_label: string;
  officer_name_en: string;
  officer_name_kn?: string | null;
  rank: Rank;
  is_auxiliary: boolean;
  availability_status: string;
  assigned_count: number;
  recommended_count: number;
  excluded_count: number;
  scheduled_su: number;
  scheduled_nights: number;
  summary_en: string;
  summary_kn: string;
}

export interface OfficerExplanationResponse {
  roster_id: number;
  personnel_id: string;
  officer_label: string;
  officer_name_en: string;
  officer_name_kn?: string | null;
  rank: Rank;
  summary: {
    availability_status: string;
    assigned_count: number;
    recommended_count: number;
    excluded_count: number;
    scheduled_su: number;
    scheduled_nights: number;
    summary_en: string;
    summary_kn: string;
  };
  assigned: SlotOfficerEvaluationItem[];
  recommended: SlotOfficerEvaluationItem[];
  not_recommended: SlotOfficerEvaluationItem[];
  excluded: SlotOfficerEvaluationItem[];
}
