# Implementation Plan — PS 1 HRMS & Smart Duty Roster

Refs: [PRD.md](file:///C:/Users/Jeevan%20kumar/.gemini/antigravity/brain/012fc6f8-6df4-4548-a4fc-897924b1f177/PRD.md) · Phases: **P0** Foundation · **P1** Roster vertical slice · **P2** Leave/Attendance/Overrides · **P3** Differentiators · **P4** District/Reports/Notify · **P5** Harden + Demo

## 1. Architecture
```
┌──────────── Browser: React+TS+Vite+Tailwind · i18n kn/en · EventSource(SSE) ────────────┐
│ Station WS(SW) │ Command WS(SHO) │ District WS(SP/DySP/DCRB) │ My Duty WS(Personnel) │ ಬಲಾಬಲ │
└───────────────────────────────┬──────────────────────────────────────────────────────────┘
                                │ HTTPS TLS1.3 (nginx, on-prem / NIC DC)
┌───────────────────────────────▼──────────── FastAPI (IMPERATIVE SHELL) ───────────────────┐
│ auth: JWT(15m)+refresh, argon2id, RBAC+scope deps │ routers /api/v1/* │ SSE hub            │
│ services ─► repo (SQLAlchemy 2.0 async) ─► SnapshotBuilder ──┐                             │
│                                                              ▼                             │
│        ┌────────────── engine/ (PURE CORE, no I/O) ───────────────────────────┐            │
│        │ gates · passes 0–4 · fairness · explain · domino · shockwave ·       │            │
│        │ harvest · conservation · strain · pairing   StationSnapshot→Proposal │            │
│        └──────────────────────────────────────────────────────────────────────┘            │
│ Committer: txn + SELECT…FOR UPDATE + roster.version CAS + audit append + NOTIFY            │
│ jobs (APScheduler in-proc): reminders, strain decay, reason embeddings, report render      │
│ reports: WeasyPrint(PDF, Noto Sans Kannada) + CSV │ embedder: local MiniLM‑multilingual CPU │
└───────────────────────────────┬───────────────────────────────────────────────────────────┘
                                ▼
┌──────── PostgreSQL 16 (single ACID perimeter) ─────────────────────────────────────────────┐
│ pgcrypto(PII) · btree_gist(EXCLUDE overlaps) · pgvector(override reasons ONLY)            │
│ triggers: conservation check · C‑OFF mint · audit hash-chain · LISTEN/NOTIFY → SSE        │
└────────────────────────────────────────────────────────────────────────────────────────────┘
```
No Redis/Mongo/external vector SaaS. Fan-out = `pg_notify` → SSE.

## 2. Traceability Allocation (100 %)
### 2.1 §4 Modules
| PS 1 | PRD | DB table/key | Engine / API | UI | Ph |
|---|---|---|---|---|---|
| 4.1 digital profiles | FR‑01 | `personnel` | `/personnel` CRUD | Station › Personnel | P0 |
| 4.1 name/rank/belt/station/DOJ/service | FR‑01 | `personnel.(belt_no,official_id,rank,station_id,doj)` | `/personnel/{id}` | Personnel form | P0 |
| 4.1 rank-wise PI/PSI/ASI/HC/PC | FR‑02 | `station_sanction(station_id,rank)`; `v_strength` | `/stations/{id}/strength` | Board header grid | P0 |
| 4.1 transfers/promotions/deputation/training | FR‑03 | `service_event` | `/personnel/{id}/events` | Personnel › Service tab | P2 |
| 4.1 role-based access | FR‑04, NFR‑01 | `app_user`,`user_scope` | `deps.require(role,scope)` | Login, role router | P0 |
| 4.2 sanctioned/actual/available/deployed | FR‑07 | `v_strength`,`day_status` | `/dashboard/station/{id}` | Command › Overview | P1 |
| 4.2 station-wise & rank-wise | FR‑08 | `v_district_strength` | `/dashboard/district` | District › Grid | P4 |
| 4.2 station/beat/court/traffic/investigation/training/spl | FR‑09 | `duty_template.category` | `/dashboard/deployment` | Overview donut | P1 |
| 4.2 shortages | FR‑10 | `unfilled_slot`, `v_shortage` | `engine.conservation`, `/shortages` | Alerts rail | P1 |
| 4.3 daily/weekly/monthly | FR‑12 | `roster.(period_type)` | `engine.generate`, `POST /rosters/generate` | Command › Roster grid | P1 |
| 4.3 rank/availability/eligibility/experience/ops | FR‑13 | `duty_template.allowed_ranks,skill_req,min_service_yrs` | gates G1–G4 | Template editor | P1 |
| 4.3 leave/W‑OFF/training/history/workload | FR‑14 | `status_period`,`strain_ledger` | Pass 0, fairness | Roster cell tooltip | P1 |
| 4.3 rank-appropriate | FR‑15 | `allowed_ranks`, `composition` | G2, G12 | — | P1 |
| 4.3 avoid repetition/overload | FR‑16 | `strain_ledger`, cfg `repeat_window_days` | fairness R̂, G7 | Imbalance heat strip | P1 |
| 4.3 station-specific requirements/rules | FR‑17 | `duty_requirement`, `station.rule_config_json` | `RuleConfig` | Settings › Rules | P1 |
| 4.4 explain reasons (6 listed) | FR‑18 | `assignment.explain` JSONB | `engine.explain` | "Why?" drawer | P1 |
| 4.4 fair tie between 2 eligible | FR‑19 | `explain.runner_ups` | fairness score Δ | Why? › Runner-ups | P1 |
| 4.4 explain insufficient manpower | FR‑20 | `unfilled_slot.root_cause` | funnel | Unfilled card | P1 |
| 4.5 apply/approve leave | FR‑21 | `leave_request` | `/leave` | My Duty › Leave; Command › Approvals | P2 |
| 4.5 history/balance | FR‑22 | `leave_balance` | `/leave/balance` | Leave tab | P2 |
| 4.5 W‑OFF & C‑OFF | FR‑23, FR‑60 | `status_period(W_OFF)`, `coff_credit` | trg `mint_coff` | Ledger | P2 |
| 4.5 attendance/reporting | FR‑24 | `attendance` | `/rollcall` | Station › Roll-call | P2 |
| 4.5 auto availability | FR‑25 | `status_period` insert on approve | snapshot rebuild | Board live | P2 |
| 4.5 shortage alert on approval | FR‑26, FR‑57 | — | `engine.shockwave`, `/leave/{id}/preflight` | Pre-flight modal | P3 |
| 4.6 modify roster | FR‑27 | `assignment`,`roster.version` | `PATCH /rosters/{id}/assignments` | Drag-drop grid | P2 |
| 4.6 replacement | FR‑28 | — | `engine.replacements`, `/slots/{id}/candidates` | Replace popover | P2 |
| 4.6 reasons | FR‑29 | `override.(reason_code,reason_text)` | validator | Reason modal | P2 |
| 4.6 approval workflow | FR‑30 | `roster.state`,`approval` | `/rosters/{id}/submit|approve|publish` | Approve bar | P2 |
| 4.6 notify affected | FR‑31 | `notification` | Committer → NOTIFY | Bell / SSE | P4 |
| 4.6 history | FR‑32 | `roster_version`,`audit_log` | `/rosters/{id}/history` | Diff timeline | P2 |
| 4.7 district dashboard | FR‑33 | `v_district_strength` | `/dashboard/district` | District home | P4 |
| 4.7 compare stations/ranks | FR‑34 | same | `?group=rank` | Compare table | P4 |
| 4.7 shortage stations | FR‑35 | `v_shortage` | sort by deficit | Heat map | P4 |
| 4.7 allocation patterns/workload | FR‑36, FR‑55 | `strain_ledger` | `/analytics/equity` | Equity panel | P4 |
| 4.7 planning reports | FR‑37 | `report_job` | `/reports` | Reports | P4 |
| 4.8 new/changed duty | FR‑38 | `notification` | SSE `/stream` | Bell | P4 |
| 4.8 reminders | FR‑39 | `notification(kind=REMINDER)` | job T‑2h | Bell | P4 |
| 4.8 unfilled/shortage alerts | FR‑40 | `unfilled_slot` | NOTIFY `shortage` | Alerts rail | P4 |
| 4.8 pending approvals | FR‑41 | `approval` | NOTIFY `approval` | Approvals badge | P4 |
| 4.8 central comms | FR‑42 | `broadcast` | `/broadcasts` | Station feed | P4 |
| 4.9 R1 strength | FR‑43 | `v_strength` | `/reports/R1` | Reports | P4 |
| 4.9 R2 rosters D/W/M | FR‑43 | `roster`,`assignment` | `/reports/R2` | Reports | P4 |
| 4.9 R3 duty history | FR‑43 | `assignment` | `/reports/R3` | Reports | P4 |
| 4.9 R4 leave & attendance | FR‑43 | `leave_request`,`attendance` | `/reports/R4` | Reports | P4 |
| 4.9 R5 workload | FR‑43 | `strain_ledger` | `/reports/R5` | Reports | P4 |
| 4.9 R6 repeated assignments | FR‑43 | `v_repeat` | `/reports/R6` | Reports | P4 |
| 4.9 R7 shortages & unfilled | FR‑43 | `unfilled_slot` | `/reports/R7` | Reports | P4 |
| 4.9 R8 manual changes & reasons | FR‑43 | `override` | `/reports/R8` | Reports | P4 |

### 2.2 §5 Workflows
| WF | PRD | DB | Engine/API | UI | Ph |
|---|---|---|---|---|---|
| 1 Personnel data entry | FR‑01..06 | `personnel`,`personnel_skill`,`continuity_pin` | `/personnel`, CSV import | Station › Personnel | P0 |
| 2 Availability update | FR‑24,25 | `attendance`,`status_period` | `/rollcall`,`/status` | Roll-call, Board | P2 |
| 3 Duty requirement definition | FR‑17 | `duty_template`,`duty_requirement` | `/templates`,`/requirements` | Settings › Duties | P1 |
| 4 Intelligent allocation | FR‑12..20 | `roster`,`assignment` | `engine.generate` | Roster grid | P1 |
| 5 Review & approval | FR‑27..30 | `override`,`approval` | `/rosters/{id}/*` | Approve bar | P2 |
| 6 Duty communication | FR‑31,38 | `notification` | SSE | My Duty, Bell | P4 |
| 7 Monitoring & updates | FR‑50,51,52 | `day_status`,`assignment` | `engine.domino`, `/domino/*` | Board, Domino modal | P3 |
| 8 Reports & analysis | FR‑43 | `report_job` | `/reports/*` | Reports | P4 |

### 2.3 §6 Outcomes
| # | Outcome | PRD | Proof in demo | Ph |
|---|---|---|---|---|
| 1 | Web HRMS multi-station | FR‑01, NFR‑01 | 4 seeded stations, role login | P0 |
| 2 | Centralized dashboard | FR‑07,08,33 | District grid | P4 |
| 3 | Smart roster generator | FR‑12 | Generate week | P1 |
| 4 | Fair allocation engine | FR‑16,19,55 | Gini + runner-ups | P1 |
| 5 | Explainable allocation + unfilled reasons | FR‑18,20 | Why? drawer, Kote funnel | P1 |
| 6 | Leave/availability effect | FR‑25,57 | Approve leave → pre-flight → re-gen | P2/P3 |
| 7 | Modify/approve with reasons | FR‑27..30 | Override modal | P2 |
| 8 | District monitoring | FR‑33..36 | District WS | P4 |
| 9 | Reports & analytics | FR‑43 | R1–R8 export | P4 |
| 10 | End-to-end demo | all | §9 flow | P5 |

### 2.4 §7 Security & Considerations
| §7 item | PRD | Mechanism | Ph |
|---|---|---|---|
| Multi-station central admin | FR‑04,33 | `station.district_id`, scope deps | P0 |
| Rank-appropriate, configurable rules | FR‑15,17 | `allowed_ranks`, `rule_config_json` | P1 |
| Assist, not replace SHO | G3 | PROPOSED state; publish needs SHO approve | P2 |
| Override with recorded reasons | FR‑29 | `override.reason_code NOT NULL`, text ≥ cfg min chars | P2 |
| RBAC, authn, encryption, audit | NFR‑01..04 | JWT+argon2id, TLS1.3, pgcrypto, hash-chain | P0/P5 |
| Scalable / integrable | NFR‑12 | OpenAPI v1, stateless API, CSV | P5 |
| Synthetic data | NFR‑15 | `seed/` generator | P0 |

### 2.5 §8 Demo Scenario Steps
| Step | PRD | UI | Ph |
|---|---|---|---|
| 1 Available by rank | FR‑08 | Board header | P1 |
| 2 Leave/training/W‑OFF/deployed | FR‑14 | Board buckets | P1 |
| 3 Accept requirements | FR‑17 | Duties editor | P1 |
| 4 Generate weekly | FR‑12 | Roster grid | P1 |
| 5 Explain each | FR‑18 | Why? drawer | P1 |
| 6 Imbalance/repeats | FR‑16,55 | Heat strip + R6 | P1 |
| 7 SHO modify & approve | FR‑27,30 | Override + Approve | P2 |
| 8 Final roster + dashboard update | FR‑07 | Publish → SSE refresh | P2 |

### 2.6 Page 6 Volatility Layers
| Layer | Element | PRD | DB | Engine/API | UI | Ph |
|---|---|---|---|---|---|---|
| Static | Station info | FR‑11 | `station(name_kn,name_en,code)` | `/stations` | Board title | P0 |
| Static | Ranks | FR‑02 | `rank_t` | — | Grid cols | P0 |
| Static | ಮಂಜೂರಾದ | FR‑02 | `station_sanction` | — | Row 1 | P0 |
| Static | Case heads FIR/UDR/KP ACT/DP/FA | FR‑11 | `case_head_count(station_id,date,head)` | `/stations/{id}/cases` | Left block | P1 |
| Static | Duty templates | FR‑17 | `duty_template` | — | Settings | P1 |
| Semi | ಹಾಲಿ ಇರುವ | FR‑02 | `v_strength.actual` | — | Row 2 | P0 |
| Semi | PI / Acting PSI‑1 | SHO‑8 | `station_charge(station_id,personnel_id,acting)` | `/stations/{id}/charge` | Charge line | P1 |
| Semi | Gender/cadre WASI/WHC/WPC/CPC/CHC | FR‑01 | `personnel.(gender,cadre)` → `label()` | — | Chips | P0 |
| Semi | Belt nos. | FR‑01 | `personnel.belt_no` | — | Chips | P0 |
| Semi | Skills | FR‑05 | `personnel_skill` | G4 | Profile | P0 |
| Semi | Pinned continuity posts | FR‑53 | `continuity_pin` | Pass 1 | Pin icon | P1 |
| Dynamic | 11 states + C_OFF/EL | FR‑24 | `duty_status_t`, `status_period` | Pass 0 | Buckets | P1 |
| Dynamic | HG/WHG aux pool | FR‑06 | `personnel.is_auxiliary` | G9, G12 | Separate row | P1 |
| Dynamic | Duty categories (all on board) | FR‑09 | `duty_template.code` | passes 1–4 | Duty blocks | P1 |
| Derived | Vacant | FR‑02 | `v_strength.vacant` | — | Row computed | P0 |
| Derived | Roll-call pool | FR‑24 | `v_rollcall_pool` | `engine.rollcall_pool` | ಹಾಜರಾತಿ block | P1 |
| Derived | ಪ್ರಸ್ತುತ / conservation | FR‑52 | `day_status`, trg | `engine.conservation` | Δ badge | P1 |
| Derived | Board drift D1–D4 | FR‑52 | `drift_flag` | `/boards/{id}/drift` | Red banner | P3 |

### 2.7 Differentiators
| Diff | PRD | DB | Engine/API | UI | Ph |
|---|---|---|---|---|---|
| D1 Domino | FR‑50,51 | `duty_template.criticality`, `domino_plan` | `engine.domino`, `/domino/plan`, `/domino/commit` | Domino modal | P3 |
| D2 Twin + Anchor | FR‑52,53 | `day_status`, `continuity_pin` | `engine.conservation`, Pass 1 | ಬಲಾಬಲ | P1/P3 |
| D3 Radar | FR‑54..56 | `override.burden_su`, `override.reason_vec` | `/forensics/*` | District › Radar | P3 |
| D4 Shockwave/Harvest | FR‑57,58 | `bandobast_event`,`harvest_draw` | `engine.shockwave`, `engine.harvest` | Pre-flight modal, Harvest planner | P3 |
| D5 Strain/C‑OFF/Pairing | FR‑59..61 | `strain_ledger`,`coff_credit`, `composition` | `engine.strain`, G10–G13 | Ledger, roster | P1/P2 |

## 3. PostgreSQL 16 Schema
```sql
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS btree_gist;
CREATE EXTENSION IF NOT EXISTS vector;   -- override.reason_vec ONLY; never read by engine

-- ENUMS
CREATE TYPE rank_t        AS ENUM ('PI','PSI','ASI','HC','PC','HG');
CREATE TYPE gender_t      AS ENUM ('M','F');
CREATE TYPE cadre_t       AS ENUM ('CIVIL','ARMED','AUX');          -- label(): W+rank if F; C+rank if CIVIL
CREATE TYPE duty_status_t AS ENUM ('AVAILABLE','ACTIVE_DUTY','POST_NIGHT_REST','W_OFF','CL','EL','C_OFF',
  'COM_LEAVE','DUE_FROM_LEAVE','ABSENT','TRAINING','OOD','SPL_DUTY');
CREATE TYPE bucket_t      AS ENUM ('ACTIVE','REST','LEAVE_WOFF','ABSENT','AWAY','RESERVE');
CREATE TYPE criticality_t AS ENUM ('CRITICAL_HANDOVER','STATUTORY','PAIRED','PINNED','GENERAL');
CREATE TYPE category_t    AS ENUM ('STATION','BEAT_PATROL','COURT','TRAFFIC','INVESTIGATION','TRAINING','SPL_EMERGENCY');
CREATE TYPE roster_state_t AS ENUM ('DRAFT','PROPOSED','APPROVED','PUBLISHED','SUPERSEDED');
CREATE TYPE period_t      AS ENUM ('DAILY','WEEKLY','MONTHLY');
CREATE TYPE assign_src_t  AS ENUM ('ENGINE','OVERRIDE','DOMINO','HARVEST','UNDERSTUDY');
CREATE TYPE override_t    AS ENUM ('ADD','REMOVE','SWAP','REPLACE','FORCE_SOFT');
CREATE TYPE role_t        AS ENUM ('SP','DYSP','DCRB','SHO','ACTING_PSI','SW','ASW','PERSONNEL','SYSADMIN');
CREATE TYPE leave_state_t AS ENUM ('PENDING','APPROVED','REJECTED','CANCELLED');

-- STATIC
CREATE TABLE district (id smallserial PRIMARY KEY, name_en text, name_kn text);
CREATE TABLE subdivision (id smallserial PRIMARY KEY, district_id smallint REFERENCES district, name_en text, name_kn text);
CREATE TABLE station (
  id serial PRIMARY KEY, subdivision_id smallint REFERENCES subdivision NOT NULL,
  code text UNIQUE NOT NULL, name_en text NOT NULL, name_kn text NOT NULL,
  rule_config_json jsonb NOT NULL DEFAULT '{}', rule_config_version int NOT NULL DEFAULT 1);
CREATE TABLE station_sanction (station_id int REFERENCES station, rank rank_t, sanctioned smallint NOT NULL CHECK (sanctioned>=0),
  PRIMARY KEY (station_id, rank), CHECK (rank <> 'HG'));
CREATE TABLE case_head_count (station_id int REFERENCES station, on_date date, head text CHECK (head IN ('FIR','UDR','KP_ACT','DP','FA')),
  n int NOT NULL DEFAULT 0, PRIMARY KEY (station_id,on_date,head));
CREATE TABLE duty_template (
  id serial PRIMARY KEY, station_id int REFERENCES station,            -- NULL = district default
  code text NOT NULL, name_en text, name_kn text, category category_t NOT NULL,
  criticality criticality_t NOT NULL, start_t time NOT NULL, end_t time NOT NULL, is_night bool NOT NULL,
  strain_su numeric(4,2) NOT NULL, allowed_ranks rank_t[] NOT NULL, skill_req text[] DEFAULT '{}',
  gender_req gender_t, min_service_yrs smallint DEFAULT 0,
  composition jsonb,            -- {"members":[{"role":"LEAD","ranks":["PC","HC"]},{"role":"PARTNER","ranks":["HG"],"aux":true}]}
  court_scaling bool DEFAULT false, handover_chain text,               -- e.g. 'SENTRY' groups Day↔Night sentry
  UNIQUE (station_id, code));

-- SEMI-STATIC
CREATE TABLE personnel (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), station_id int REFERENCES station NOT NULL,
  belt_no text NOT NULL, official_id text UNIQUE NOT NULL, name_en text NOT NULL, name_kn text,
  rank rank_t NOT NULL, gender gender_t NOT NULL, cadre cadre_t NOT NULL,
  is_auxiliary bool GENERATED ALWAYS AS (rank = 'HG') STORED,
  doj date NOT NULL, phone_enc bytea, address_enc bytea,                -- pgp_sym_encrypt
  active bool NOT NULL DEFAULT true, UNIQUE (station_id, rank, belt_no));
CREATE TABLE personnel_skill (personnel_id uuid REFERENCES personnel, skill text CHECK (skill IN
  ('CCTNS','DRIVER','CRIME','SW','SB','COMPUTER','LO')), PRIMARY KEY (personnel_id, skill));
CREATE TABLE service_event (id bigserial PRIMARY KEY, personnel_id uuid REFERENCES personnel, kind text CHECK (kind IN
  ('TRANSFER','PROMOTION','DEPUTATION','TRAINING','OOD','REVERSION')), from_station int, to_station int,
  from_rank rank_t, to_rank rank_t, effective daterange NOT NULL, order_ref text, created_by uuid);
CREATE TABLE continuity_pin (station_id int REFERENCES station, post_code text, personnel_id uuid REFERENCES personnel,
  role text CHECK (role IN ('ANCHOR','UNDERSTUDY')), ord smallint DEFAULT 1, PRIMARY KEY (station_id, post_code, personnel_id));
CREATE TABLE station_charge (station_id int REFERENCES station, personnel_id uuid REFERENCES personnel, acting bool,
  during tstzrange, EXCLUDE USING gist (station_id WITH =, during WITH &&));

-- DYNAMIC
CREATE TABLE status_period (                 -- non-assignment states; AVAILABLE = no row; ACTIVE_DUTY = assignment
  id bigserial PRIMARY KEY, personnel_id uuid REFERENCES personnel NOT NULL, status duty_status_t NOT NULL
  CHECK (status NOT IN ('AVAILABLE','ACTIVE_DUTY')), during tstzrange NOT NULL, location text,
  out_station bool DEFAULT false, source text, ref_id bigint, created_by uuid,
  EXCLUDE USING gist (personnel_id WITH =, during WITH &&));
CREATE TABLE attendance (personnel_id uuid REFERENCES personnel, on_date date, rollcall_at timestamptz,
  present bool, reported_from duty_status_t, marked_by uuid, PRIMARY KEY (personnel_id, on_date));
CREATE TABLE leave_balance (personnel_id uuid REFERENCES personnel, year smallint, kind text, credit numeric(5,1), used numeric(5,1),
  PRIMARY KEY (personnel_id, year, kind));
CREATE TABLE leave_request (id bigserial PRIMARY KEY, personnel_id uuid REFERENCES personnel, kind duty_status_t
  CHECK (kind IN ('CL','EL','C_OFF','COM_LEAVE','W_OFF')), dates daterange NOT NULL, state leave_state_t DEFAULT 'PENDING',
  preflight jsonb, decided_by uuid, decided_at timestamptz, reason text);
CREATE TABLE coff_credit (id bigserial PRIMARY KEY, personnel_id uuid REFERENCES personnel, earned_on date, expires_on date,
  source_status_period bigint, state text CHECK (state IN ('ESCROW','REDEEMED','EXPIRED')) DEFAULT 'ESCROW');
CREATE TABLE duty_requirement (id serial PRIMARY KEY, station_id int REFERENCES station, template_id int REFERENCES duty_template,
  dates daterange NOT NULL, dow smallint[], headcount smallint NOT NULL, priority smallint DEFAULT 50);

CREATE TABLE roster (id bigserial PRIMARY KEY, station_id int REFERENCES station, period period_t, dates daterange,
  state roster_state_t DEFAULT 'DRAFT', version int NOT NULL DEFAULT 1, engine_version text, rule_config_version int,
  snapshot_hash bytea, proposal_hash bytea, created_by uuid, published_at timestamptz);
CREATE TABLE roster_slot (id bigserial PRIMARY KEY, roster_id bigint REFERENCES roster ON DELETE CASCADE,
  template_id int REFERENCES duty_template, slot_ix smallint, during tstzrange NOT NULL, required jsonb);
CREATE TABLE assignment (
  id bigserial PRIMARY KEY, slot_id bigint REFERENCES roster_slot, personnel_id uuid REFERENCES personnel,
  member_role text CHECK (member_role IN ('LEAD','PARTNER','SOLO')), during tstzrange NOT NULL,
  dual_charge bool DEFAULT false, dual_charge_reason text, source assign_src_t NOT NULL, voided bool DEFAULT false,
  explain jsonb NOT NULL,       -- §4.8 schema
  CHECK (NOT dual_charge OR dual_charge_reason IS NOT NULL),
  EXCLUDE USING gist (personnel_id WITH =, during WITH &&) WHERE (NOT voided AND NOT dual_charge));
CREATE TABLE unfilled_slot (slot_id bigint PRIMARY KEY REFERENCES roster_slot, root_cause jsonb NOT NULL);
CREATE TABLE approval (id bigserial PRIMARY KEY, roster_id bigint REFERENCES roster, from_state roster_state_t,
  to_state roster_state_t, actor uuid, acting_for uuid, at timestamptz DEFAULT now(), note text);
CREATE TABLE override (
  id bigserial PRIMARY KEY, roster_id bigint REFERENCES roster, roster_version int, action override_t NOT NULL,
  slot_id bigint, removed_personnel uuid, added_personnel uuid, actor uuid NOT NULL,
  reason_code text NOT NULL, reason_text text NOT NULL CHECK (length(reason_text) >= 10),
  burden_su_added numeric(5,2), burden_su_removed numeric(5,2), gates_violated text[],
  reason_vec vector(384), at timestamptz DEFAULT now());
CREATE INDEX ON override USING hnsw (reason_vec vector_cosine_ops);

-- DERIVED / D-features
CREATE TABLE day_status (                    -- conservation twin: exactly one bucket per officer per block
  station_id int, personnel_id uuid REFERENCES personnel, block_start timestamptz, bucket bucket_t NOT NULL,
  status duty_status_t NOT NULL, assignment_id bigint, PRIMARY KEY (personnel_id, block_start));
CREATE TABLE drift_flag (id bigserial PRIMARY KEY, station_id int, block_start timestamptz, kind text CHECK (kind IN
  ('MISSING','DOUBLE','UNRECORDED_TRANSITION','NOT_IN_ROLLCALL')), personnel_id uuid, detail jsonb, resolved_by uuid);
CREATE TABLE strain_ledger (personnel_id uuid REFERENCES personnel, on_date date, su numeric(5,2), nights smallint,
  decayed numeric(6,2), PRIMARY KEY (personnel_id, on_date));
CREATE TABLE domino_plan (id bigserial PRIMARY KEY, roster_id bigint, trigger_assignment bigint, hops smallint,
  chain jsonb, cost numeric, state text CHECK (state IN ('PROPOSED','COMMITTED','REJECTED')), committed_by uuid);
CREATE TABLE bandobast_event (id bigserial PRIMARY KEY, name text, during tstzrange, location text, quota jsonb, created_by uuid);
CREATE TABLE harvest_draw (event_id bigint REFERENCES bandobast_event, station_id int, personnel_id uuid, explain jsonb,
  PRIMARY KEY (event_id, personnel_id));
CREATE TABLE notification (id bigserial PRIMARY KEY, to_personnel uuid, to_role role_t, station_id int, kind text,
  payload jsonb, created_at timestamptz DEFAULT now(), read_at timestamptz);
CREATE TABLE broadcast (id bigserial PRIMARY KEY, station_id int, author uuid, body_en text, body_kn text, at timestamptz DEFAULT now());
CREATE TABLE report_job (id bigserial PRIMARY KEY, code text, params jsonb, fmt text, file_path text, sha256 bytea, by_user uuid, at timestamptz);

-- AUTH
CREATE TABLE app_user (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), username text UNIQUE, pwd_argon2 text,
  personnel_id uuid REFERENCES personnel, role role_t NOT NULL, mfa_secret_enc bytea, disabled bool DEFAULT false);
CREATE TABLE user_scope (user_id uuid REFERENCES app_user, station_id int, subdivision_id smallint, district_id smallint);

-- AUDIT (append-only, hash chain)
CREATE TABLE audit_log (id bigserial PRIMARY KEY, at timestamptz DEFAULT clock_timestamp(), actor uuid, actor_role role_t,
  acting_for uuid, station_id int, action text, entity text, entity_id text, before jsonb, after jsonb, reason text,
  ip inet, prev_hash bytea, row_hash bytea NOT NULL);
REVOKE UPDATE, DELETE, TRUNCATE ON audit_log FROM PUBLIC;
-- trg audit_chain BEFORE INSERT: pg_advisory_xact_lock(7001); prev_hash := last row_hash;
--   row_hash := digest(prev_hash || convert_to(jsonb_build_object(...)::text,'UTF8'),'sha256')
-- trg audit_immutable BEFORE UPDATE OR DELETE: RAISE EXCEPTION

-- VIEWS
-- v_strength(station_id, rank, sanctioned, actual, vacant=sanctioned-actual, available, deployed)  -- HG excluded
-- v_rollcall_pool(station_id, on_date, personnel_id)  = actual − night ACTIVE − REST − LEAVE_WOFF − ABSENT − AWAY
-- v_repeat(personnel_id, template_code, n_in_window)  -- R6
-- v_shortage(station_id, rank, block, required, eligible, deficit)
```
**DB-enforced invariants**
| Invariant | Mechanism |
|---|---|
| No double-booking | `assignment` EXCLUDE gist (except `dual_charge` with reason) |
| No overlapping status | `status_period` EXCLUDE gist |
| One bucket per officer per block | `day_status` PK |
| Zero-drift Σ buckets = Actual | DEFERRABLE INITIALLY DEFERRED constraint trigger on `day_status`: `count(*) WHERE station,block = count(active non-aux personnel)` else RAISE |
| Assignment ⇔ ACTIVE bucket | same trigger joins `assignment` |
| Publish only if Δ=0 and no open `drift_flag` | `roster.state → PUBLISHED` trigger check |
| W/OFF cancel ⇒ C‑OFF | trg `mint_coff` AFTER DELETE/UPDATE on `status_period` WHERE status='W_OFF' AND reason='CANCELLED_FOR_DUTY' |
| HG never counted in strength | `station_sanction CHECK rank<>'HG'`; views filter `is_auxiliary` |

## 4. Pure Roster Engine (`engine/`)
### 4.1 Types (frozen dataclasses, no I/O)
```
Officer(id, rank, gender, cadre, aux, skills:frozenset, service_yrs, pins:{post:role},
        history:HistoryFeatures(su_28d, nights_28d, last_night_end, consec_nights, repeats:{tpl:n},
        override_burden, coff_escrow:int), statuses:[(status, start, end, out_station)])
SlotSpec(id, tpl_code, start, end, is_night, criticality, strain_su, allowed_ranks, skill_req,
         gender_req, composition, handover_chain)
StationSnapshot(station_id, blocks:[Block], officers, slots, cfg:RuleConfig, as_of, hash)
RosterProposal(assignments:[Assign], unfilled:[Unfilled], buckets:{(officer,block):bucket},
               conservation:ConservationReport, metrics(gini, max_consec), hash)
```
### 4.2 Hard-Constraint Gates (all must pass; first failure recorded for funnel)
| Gate | Rule | cfg key |
|---|---|---|
| G1 | No `status_period` overlapping slot (incl. AWAY, LEAVE, ABSENT) | — |
| G2 | `rank ∈ allowed_ranks` | — |
| G3 | `gender_req` satisfied (Akka Pade, women posts) | `women_posts` |
| G4 | `skill_req ⊆ skills` (ERSS lead=DRIVER; Computer=CCTNS) | — |
| G5 | `start − last_shift_end ≥ min_rest_hours` | `min_rest_hours` |
| G6 | After night slot ⇒ POST_NIGHT_REST until `night_end + post_night_rest_hours` | `post_night_rest_hours` |
| G7 | `consec_nights < max_consecutive_nights`; nights/7d ≤ cap | `max_consecutive_nights`, `max_nights_per_week` |
| G8 | No overlap with own other assignment (unless allowed dual-charge pair) | `dual_charge_pairs` |
| G9 | HG/WHG: not SOLO, not SENTRY, not ERSS lead, not SHO | `hg_barred_posts` |
| G10 | Transit buffer after out-station SPL/TRAINING end | `transit_buffer_hours` |
| G11 | Weekly off guaranteed per 7 d; C‑OFF escrow redeemed by expiry | `weekly_off_per_7d`, `coff_expiry_days` |
| G12 | Composition: Night Beat = LEAD∈{PC,HC} + PARTNER∈{HG}; never 2 HG; never solo | `composition` |
| G13 | WPC night norms (allowed posts / end time / must be paired) | `wpc_night` |
| G14 | Pinned anchor not pulled into non-pinned slot unless `anchor_release` | `anchor_release` |

### 4.3 Pass Order (per block, chronological)
```
def generate(snap) -> RosterProposal:
    st = State.from_history(snap)                       # strain, consec nights, rest clocks
    for blk in snap.blocks:
        pool = pass0_hard_block(snap, st, blk)          # remove G1/G5/G6/G10/G11 failures; bucket them
        pass1_anchors(blk, pool, st)                    # pinned post → ANCHOR; else best UNDERSTUDY by skill overlap; else unfilled
        pass2_critical(blk, pool, st)                   # CRITICAL_HANDOVER then STATUTORY (court scaled by dow)
        pass3_paired(blk, pool, st)                     # pick LEAD by score, then PARTNER (HG) by score; atomic pair
        pass4_general(blk, pool, st)                    # remaining slots
        remaining → RESERVE bucket; st.advance(blk)     # post-night rest, strain, consec counters
    return finalize(conservation_check(...), explain(...), hash(...))
# Within a pass: slots ordered by (eligible_count ASC, priority DESC, slot_id)  -- MRV, deterministic
# Candidate pick: argmax score; tie → (last_assigned_same_tpl ASC, su_28d ASC, belt_no ASC)
```
### 4.4 Fairness Score (eligible candidates only)
$$
S(o,s)=w_L(1-\hat L_o)+w_N(1-\hat N_o)\,[s.\text{night}]+w_R(1-\hat R_{o,s})+w_C(1-\hat C_o)+w_K\,K_{o,s}+w_E\,E_{o,s}
$$
| Term | Raw | Note |
|---|---|---|
| L | decayed SU, λ=`strain_decay` per day over `fairness_window_days` | workload |
| N | nights in window | night only |
| R | count same template in `repeat_window_days` | anti-repeat |
| C | C‑OFF escrow count + rest debt (higher ⇒ less likely to be rostered) | escrow |
| K | Jaccard(skills, preferred_skills) | skill fit |
| E | `min(service_yrs/exp_cap,1)` if template wants experience | experience |

Normalization: $\hat x=\frac{x-\min_{\text{elig}}x}{\max_{\text{elig}}x-\min_{\text{elig}}x+\varepsilon}$. Weights in `cfg.weights` (Σ=1). Override burden is **never** a score input (radar only).

### 4.5 Strain Units
`SU(slot) = tpl.strain_su × (1.25 if night) × (1.15 if Sunday/holiday)`; defaults: Night Beat 3.0 · ERSS 2.5 · Night Sentry 2.5 · Night SHO 2.0 · Day Sentry 1.5 · Day Sector/Akka Pade 1.2 · Court/Process/Petition 1.0 · Desk (Computer/SW/SB/LO/WIC) 0.8. `decayed_t = decayed_{t−1}·λ + SU_t`.

### 4.6 Conservation Check
```
bucket(status): ACTIVE_DUTY→ACTIVE; POST_NIGHT_REST→REST; W_OFF|CL|EL|C_OFF|COM_LEAVE→LEAVE_WOFF;
                ABSENT→ABSENT; TRAINING|OOD|SPL_DUTY→AWAY; AVAILABLE|DUE_FROM_LEAVE→RESERVE
for blk: for rank: assert actual[rank] == Σ_b count(bucket=b, rank)
         missing = actual_ids − bucketed_ids ; double = ids in >1 bucket ∧ ¬dual_charge
         → ConservationReport(delta, missing, double)        # Δ≠0 ⇒ proposal.publishable=False
```
### 4.7 Unfilled Root-Cause Funnel
```
funnel = [("station_actual",n0),("G1 status",n1),("G2 rank",n2),...,("G14",nk),("taken_earlier_pass",nk+1)]
dominant = argmax drop; suggestions: [understudy?, harvest_candidates(nearby surplus stations), soft-rule relax key]
```
### 4.8 Explain JSON (`assignment.explain`)
```json
{"v":1,"pass":3,"slot":"NB1","gates":{"G1":"ok","G5":"rest 26h>=12h","G12":"LEAD PC + PARTNER HG-196"},
 "score":0.812,"terms":{"L":0.31,"N":0.20,"R":0.15,"C":0.06,"K":0.08,"E":0.012},
 "features":{"su_28d":21.5,"nights_28d":4,"repeats_14d":1},
 "runner_ups":[{"id":"PC-1154","score":0.701,"delta":{"N":-0.09,"L":-0.02},"why_lost":"2 more nights in 28d"},
               {"id":"PC-1185","score":0.655,"delta":{"R":-0.12},"why_lost":"NB1 repeated 3x in 14d"}],
 "rule_config_version":4,"engine_version":"0.3.0","snapshot_hash":"…"}
```
### 4.9 2-Hop Domino Solver (CRITICAL_HANDOVER)
```
def domino(snap, proposal, broken_slot s, absent a, max_hops=2) -> DominoPlan|None:
    R = reserves eligible for s (gates G1–G14 at s.window)
    if R: return Plan([(pick(R) → s)], cost=0)
    # Build relief graph: node = assigned officer b in slot t (t.criticality < s.criticality, overlapping window)
    best=None
    for b,t in donors(s):                                  # hop 1: b leaves t, covers s
        if not eligible(b,s): continue
        c = pick(reserves eligible for t)
        if c: best=min(best, Plan([(b→s),(c→t)], cost=disrupt(b,t,s)+disrupt(c,t)))
        else:                                              # hop 2: d leaves u, covers t; reserve e covers u
            for d,u in donors(t):
                if d==b or not eligible(d,t): continue
                e = pick(reserves eligible for u) or (u.criticality==GENERAL and DROP_ALLOWED)
                if e: best=min(best, Plan([(b→s),(d→t),(e→u|DROP u)], cost=Σ disrupt + drop_penalty))
    return best   # None ⇒ unfilled critical → SHO alert + harvest suggestion
disrupt(o,from,to) = α·ΔSU(o) + β·[criticality loss of from] + γ·handover_gap_minutes
# Deterministic: iterate donors sorted by (criticality ASC, score ASC, id).
# Commit (shell): BEGIN; SELECT … FOR UPDATE on affected assignments; check roster.version;
#   void old, insert new (source=DOMINO); day_status upsert; audit; COMMIT; NOTIFY.
```
### 4.10 72-h Shockwave Dry-Run (Leave Pre-Flight)
```
def shockwave(snap, hypothetical: [StatusDelta], horizon=72h) -> ShockReport:   # <20ms
    snap' = snap.apply(hypothetical)                     # immutable copy-on-write of officer statuses
    for blk in blocks(as_of, as_of+horizon):             # 3-h or shift blocks
        base = slack(snap, blk); new = slack(snap', blk) # slack = eligible_free − required (per critical tpl)
        propagate post-night rest & due-from-night: officer on night at D → unavailable D+1 day
    cliffs = [(blk,tpl,new_slack) for … if new_slack<0]
    return ShockReport(ok=not cliffs, cliffs, first_cliff, suggestions=domino_preview(cliffs))
# Perf: eligibility precomputed as int bitsets per (tpl, block); slack = popcount(elig & free) − req.
```
### 4.11 District Safe-Harvest
```
def harvest(district_snaps, event(quota{rank/skill:n}, window, transit_h)) -> HarvestPlan:  # <20ms
    W = window ± transit_h
    for st: skeleton[st] = Σ_blk∈W required(SHO+SENTRY+ERSS) ∪ pinned anchors (cfg.harvest_protect_pins)
            free[st]     = officers available ∀blk∈W ∧ not anchor ∧ gates(G1,G5,G6,G10)
            surplus[st]  = |free[st]| − max_blk(skeleton_need[st,blk] − already_covered) − cfg.min_general_floor
    for (rank,n) in quota (scarce rank first):
        while n>0:
            st* = argmax_st surplus_ratio(st)=surplus[st]/actual[st]  (tie: station_id)
            if surplus[st*]≤0: unmet[rank]+=n; break
            o = argmin_{o∈free[st*],rank} su_28d       # least strained first
            draw(o); surplus[st*]-=1; n-=1
    assert ∀st,blk: survival_skeleton_filled(st,blk)   # hard lock; proof included in plan
    return HarvestPlan(draws, unmet_with_reason, per_station_post_harvest_slack)
```
### 4.12 Continuity Anchor Shield
`pinned post P`: anchors A_P (ord). If any A_P available → assign (source=ENGINE, pass 1). Else understudy U = argmax(|skills ∩ P.skill_req|, then ord, then score) from `continuity_pin(role=UNDERSTUDY)` then station pool with skill; source=UNDERSTUDY; explain cites anchor's status. Anchors are excluded from passes 2–4 (G14) unless `anchor_release`.

### 4.13 Court Scaling
`required(COURT, d) = headcount × cfg.court_scaling[dow_tag(d)]` where tags `SUN`, `SAT2`, `SAT4`, `HOLIDAY` (default factor 0).

### 4.14 Override Forensics (shell-side analytics, not engine)
| Signal | Formula | Flag |
|---|---|---|
| Directional burden | `B_o = Σ su_added(o) − Σ su_removed(o)` over 30 d | z(B_o) ≤ −2 (repeatedly relieved) or ≥ +2 (dumped on) |
| Overrider concentration | share of overrider's REMOVE actions benefiting same officer | > `radar.concentration` |
| Station Gini | Gini(su_28d over non-aux officers) | > `radar.gini_alert` |
| Vague reason | cosine(reason_vec, vague-centroid) > τ or len < 20 or duplicate-text ratio | cluster label `VAGUE` |
Embeddings: local `paraphrase-multilingual-MiniLM-L12-v2` (384‑d, kn+en). Clustering: k-means (k by silhouette) in job; results advisory, visible to SP/DySP only.

## 5. Monorepo Layout
```
duty-forge/
├─ engine/                     # PURE: stdlib + dataclasses only
│  ├─ types.py gates.py passes.py fairness.py explain.py conservation.py
│  ├─ domino.py shockwave.py harvest.py strain.py pairing.py rules.py bitsets.py
│  └─ tests/ (pytest, hypothesis property tests, pytest-benchmark <20ms)
├─ backend/
│  ├─ app/main.py  core/(config, security, rbac, db, audit, sse)
│  ├─ app/models/ (SQLAlchemy 2.0)  app/schemas/ (pydantic v2)
│  ├─ app/repo/  app/services/(snapshot_builder, committer, leave, roster, forensics, reports, notify)
│  ├─ app/api/v1/(auth, personnel, stations, status, rollcall, leave, templates, rosters, domino,
│  │              simulate, district, forensics, reports, notifications, stream)
│  ├─ app/jobs/  app/reports/templates/ (Jinja2 → WeasyPrint)
│  ├─ alembic/  tests/
├─ frontend/
│  ├─ src/workspaces/{station,command,district,me}/  src/board/ (ಬಲಾಬಲ)
│  ├─ src/components/ src/api/ (openapi-typescript client) src/i18n/{kn,en}.json src/hooks/useSSE.ts
├─ seed/ (generator.py, vinobanagar_p6.yaml, stations.yaml)
├─ infra/ (docker-compose.yml: postgres16+pgvector, api, web, nginx; nginx.conf TLS)
├─ .importlinter  Makefile  README.md
```

## 6. REST & SSE Endpoints (`/api/v1`)
| Domain | Method & Path | Role | Notes |
|---|---|---|---|
| Auth | POST `/auth/login` · `/auth/refresh` · `/auth/logout` | all | JWT 15 m + refresh |
| Personnel | GET/POST `/personnel` · GET/PATCH `/personnel/{id}` · POST `/personnel/import` (CSV) | SW, SHO | PII masked unless scope |
| Personnel | GET/POST `/personnel/{id}/events` · `/personnel/{id}/skills` · `/personnel/{id}/ledger` | SW, SHO; self | strain + C‑OFF |
| Stations | GET `/stations` · `/stations/{id}/strength` · `/stations/{id}/cases` · PUT `/stations/{id}/rules` · PUT `/stations/{id}/charge` · PUT `/stations/{id}/pins` | SHO (rules), SW | rules bump version |
| Status | POST `/status` · DELETE `/status/{id}` (reason) · GET `/stations/{id}/board?date=` | SW, SHO | board = twin |
| Roll-call | POST `/rollcall/{station}/{date}` · GET `/rollcall/{station}/{date}/pool` | SW | updates day_status |
| Drift | GET `/boards/{station}/drift` · POST `/drift/{id}/resolve` | SW, SHO | D1–D4 |
| Leave | POST `/leave` · GET `/leave?state=` · POST `/leave/{id}/preflight` · `/leave/{id}/approve` · `/reject` · GET `/leave/balance/{pid}` | self, SHO | preflight=shockwave |
| Templates | CRUD `/templates` · CRUD `/requirements` | SHO | |
| Rosters | POST `/rosters/generate` · GET `/rosters/{id}` · PATCH `/rosters/{id}/assignments` (override) · GET `/slots/{id}/candidates` · POST `/rosters/{id}/submit` · `/approve` · `/publish` · GET `/rosters/{id}/history` · `/rosters/{id}/explain/{assignment}` | SHO, ACTING_PSI | If-Match: version |
| Domino | POST `/domino/plan` · POST `/domino/{plan}/commit` | SHO | atomic |
| Simulate | POST `/simulate/shockwave` · POST `/simulate/harvest` | SHO; SP/DySP | pure, no writes |
| Bandobast | CRUD `/bandobast` · POST `/bandobast/{id}/commit-harvest` | SP, DySP | |
| District | GET `/dashboard/district` · `/dashboard/station/{id}` · `/shortages` · `/analytics/equity` | SP, DySP, DCRB | scope filtered |
| Forensics | GET `/forensics/burden` · `/forensics/gini` · `/forensics/reason-clusters` · `/forensics/flags` | SP, DySP, DCRB | advisory |
| Reports | POST `/reports/{R1..R8}?fmt=pdf|csv` · GET `/reports/jobs/{id}` | SHO, SP, DySP, DCRB | sha256 footer |
| Notify | GET `/notifications` · POST `/notifications/{id}/read` · CRUD `/broadcasts` | all | |
| Audit | GET `/audit?entity=` · GET `/audit/verify` | DCRB, SP, SYSADMIN | chain check |
| **SSE** | GET `/stream?topics=` | all | events: `roster.published`, `assignment.changed`, `domino.alert`, `shortage`, `approval.pending`, `board.delta`, `reminder`, `drift` |

## 7. UI Screen Map
| Workspace | Screens | Key components |
|---|---|---|
| **Station (SW/ASW)** | Personnel list/form · Roll-call · Status entry · ಬಲಾಬಲ Board · Drift resolver · Broadcast | CSV import, belt chips, bucket drag |
| **Command (PI/SHO, Acting PSI‑1)** | Overview · Roster grid (week × duty) · Why? drawer · Unfilled cards · Override modal · Approvals · Leave queue + Pre-flight modal · Domino modal · Rules editor · Duty templates/requirements · Pins | heat strip (SU), runner-up Δ bars, Gini badge, version diff |
| **District (SP/DySP/DCRB)** | Station×rank grid · Shortage heat map · Equity panel · Harvest planner · Forensic Radar · Reports · Audit verify | skeleton-lock indicators, burden scatter, reason clusters |
| **My Duty (ASI/HC/PC/WPC)** | 7-day duties · Leave apply/balance · My Load ledger · Notifications | partner display, C‑OFF credits |
| **ಬಲಾಬಲ Board** (shared) | Header: ಠಾಣೆ, ದಿನಾಂಕ · strength grid (ಮಂಜೂರಾದ/ಹಾಲಿ/ಓಓಡಿ/ಹಾಲಿ ಇಲ್ಲದ/ಪ್ರಸ್ತುತ × PI..PC) · ದಾಖಲಾದ ಪ್ರಕರಣ (FIR/UDR/KP ACT/DP/FA) · ಠಾಣಾ ಮೇಲ್ವಿಚಾರಣೆ · ಹಾಜರಾತಿಗೆ ಹಾಜರಾಗಬೇಕಾದವರು · ರಜೆಯ ಮೇಲಿರುವವರು (W/OFF, CL, ABSENT, COM/Leave) · ಕರ್ತವ್ಯದ ಮೇಲಿರುವವರು · ಕರ್ತವ್ಯಕ್ಕೆ ನೇಮಿಸಿದ ವಿವರ · HG row · Δ badge | kn/en toggle, print A4, live via `board.delta` |

## 8. Seed Spec (4 stations, synthetic)
| Station | Sanctioned PI/PSI/ASI/HC/PC | Actual | HG | Scenario |
|---|---|---|---|---|
| Vinobanagar (ವಿನೋಬನಗರ) | 1/4/6/13/25 | 1/3/6/13/24 | HG‑196, 62, 177, 220, WHG‑109 | Exact p.6 belt nos., statuses, pins; seeds drifts D1–D4; 28‑d history |
| Doddapete (ದೊಡ್ಡಪೇಟೆ) | 1/3/5/12/22 | 1/3/5/12/22 | 6 | Low demand, 0 leave → harvest donor surplus |
| Kote (ಕೋಟೆ) | 1/4/6/14/28 | 1/2/4/9/15 | 2 | 2 CL + 1 TRAINING → unfilled NB4 + Day Sector; funnel dominant `G2 rank`/`G1 status` |
| Tunga Nagar (ತುಂಗಾನಗರ) | 1/3/6/12/24 | 1/3/6/12/23 | 4 | 60‑d override history: SHO removed PC‑2207 from nights 11×, reasons "as per order"/"admin" → radar flags; PC‑2231 absorbs (+burden) |
Generator: deterministic `random.Random(2026)`; names from synthetic kn/en lists; 28–60 d assignment history; leave balances; one admin per role; password `Demo@2026` (seed only).

## 9. 5-Minute Demo Flow
| t | Persona | Action | Shows |
|---|---|---|---|
| 0:00 | SW | Open Vinobanagar ಬಲಾಬಲ (kn) | p.6 mirror; Δ badge red: D1–D4 flagged |
| 0:35 | SW | Resolve: mark HC‑120 `dual_charge`, record CPC‑1556 report-back | Δ → 0 green |
| 0:55 | SHO | Generate week | <2 s; pinned SW/SB/Computer unchanged; Night Beats PC+HG |
| 1:30 | SHO | Why? on NB1 | gates + score + 2 runner-ups Δ |
| 1:50 | SHO | Kote: Unfilled card | funnel; harvest suggestion from Doddapete |
| 2:15 | SHO | Approve CL for PC‑1133 → Pre-flight | cliff at D+2 Night Sentry (post-night chain); reject/adjust |
| 2:45 | SW | Roll-call: Night Sentry reliever ABSENT | domino alert → 2-hop plan → commit; SSE refresh |
| 3:20 | SHO | Cancel HC‑190 W/OFF for duty; override with reason | C‑OFF minted; version++; publish |
| 3:50 | SP | Bandobast 10 PC + 2 HC, 6 h | Safe-Harvest <20 ms; skeleton locks green; unmet explained |
| 4:25 | DySP | Forensic Radar | Tunga Nagar PC‑2207/2231 burden, VAGUE cluster |
| 4:45 | DCRB | Export R8 PDF + audit verify | hash footer; chain OK |

## 10. `station.rule_config_json` Policy Matrix
| Key | Type | Default | Used by |
|---|---|---|---|
| `shift_blocks` | [{code,start,end}] | `[{"DAY","08:00","20:00"},{"NIGHT","20:00","08:00"}]` | blocks |
| `rollcall_time` | time | `"08:00"` | roll-call pool |
| `min_rest_hours` | int | 12 | G5 |
| `post_night_rest_hours` | int | 12 | G6 |
| `max_consecutive_nights` | int | 3 | G7 |
| `max_nights_per_week` | int | 3 | G7 |
| `night_cadence` | enum `ROTATE`/`BLOCK` + `block_len` | `ROTATE`, 3 | pass 3 |
| `weekly_off_per_7d` | int | 1 | G11 |
| `coff_expiry_days` | int | 30 | G11, C‑OFF |
| `cl_approval` | {auto_if_slack_ge:int, sho_required_if_days_gt:int, dysp_required_if_days_gt:int} | {1,1,3} | leave flow |
| `leave_preflight_horizon_h` | int | 72 | shockwave |
| `wpc_night` | {allowed_posts:[], latest_end:time, require_pair:bool} | {["ERSS","STATION"],"22:00",true} | G13 |
| `women_posts` | [tpl_code] | `["AKKA_PADE","WIC"]` | G3 |
| `hg_barred_posts` | [tpl_code] | `["SENTRY_D","SENTRY_N","ERSS_LEAD","SHO_D","SHO_N"]` | G9 |
| `hg_solo_allowed` | bool | false | G9/G12 |
| `composition` | {tpl: members[]} | NB1–4: LEAD{PC,HC}+PARTNER{HG}; ERSS: DRIVER PC + HC/PC | G12 |
| `dual_charge_pairs` | [[tpl,tpl]] | `[["GM_BEAT","LO_ASST"]]` | G8 |
| `pinned_posts` | [tpl_code] | `["SW_ASW","SB","COMPUTER","CRIME_SQUAD","LO_ASST"]` | pass 1 |
| `anchor_release` | bool | false | G14 |
| `court_scaling` | {SUN,SAT2,SAT4,HOLIDAY: factor} | {0,0,1,0} | §4.13 |
| `transit_buffer_hours` | {default:int, by_location:{}} | {12, {"Kundapura":16}} | G10 |
| `strain_su` | {tpl: num} + `night_mult`,`holiday_mult` | §4.5 | strain |
| `strain_decay` | float | 0.9 | L term |
| `fairness_window_days` / `repeat_window_days` | int | 28 / 14 | fairness |
| `weights` | {L,N,R,C,K,E} | {.30,.25,.20,.10,.10,.05} | §4.4 |
| `survival_skeleton` | [tpl_code] | `["SHO_D","SHO_N","SENTRY_D","SENTRY_N","ERSS"]` | harvest |
| `harvest_protect_pins` / `min_general_floor` | bool / int | true / 2 | harvest |
| `domino` | {max_hops, alpha, beta, gamma, drop_allowed_criticality} | {2,1.0,2.0,0.05,"GENERAL"} | §4.9 |
| `override_reason_min_chars` / `reason_codes` | int / [code] | 10 / [OPERATIONAL, MEDICAL, COURT_SUMMONS, TRAINING, PERSONAL_EMERGENCY, ADMIN_ORDER, SKILL_NEED] | FR‑29 |
| `radar` | {z_flag, concentration, gini_alert, vague_tau} | {2.0,0.6,0.15,0.8} | forensics (district-level override allowed) |

Validation: pydantic `RuleConfig` model (shared JSON Schema served at `/stations/{id}/rules/schema`); every save = new `rule_config_version`, audited; engine records version in each explain JSON.
