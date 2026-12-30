# DutyForge — Scientific, Zero-Excuse Codebase Audit (PS-1)

**Audit Date:** 2026-12-30 | **Mode:** READ-ONLY | **Source of Truth:** `PESITM-ps1.pdf` (Pages 1–6)
**Status Legend:** `VERIFIED` | `IMPLEMENTED_UNTESTED` | `PARTIAL` | `MOCKED_OR_STUBBED` | `BROKEN` | `MISSING`

---

## SECTION 1 — Exhaustive PS-1 Compliance Matrix

### 1.1 Key Modules & Features (Sections 4.1–4.9)

| Req | Requirement (PS-1) | Status | Exact Evidence (`file:line`) | Concrete Gap |
|---|---|---|---|---|
| **4.1a** | Digital profiles across stations (name, rank, belt/ID, station, DOJ, service) | `VERIFIED` | `backend/app/models/static.py:130-165`, `backend/app/api/v1/personnel.py:155-350`, `frontend/src/workspaces/station/StationWorkspace.tsx` | None |
| **4.1b** | Rank-wise manpower (PI, PSI, ASI, HC, PC + HG aux) | `VERIFIED` | `engine/types.py:25-27`, `backend/app/services/board_service.py:55-70` | None |
| **4.1c** | Transfers, promotions, deputations, training, OOD, service updates | `VERIFIED` | `backend/app/api/v1/personnel.py:385-465`, `backend/app/services/availability.py`, `backend/app/api/v1/status_rollcall.py` | None |
| **4.1d** | Role-based access control (RBAC) + delegation expiry | `VERIFIED` | `backend/app/core/rbac.py`, `backend/tests/test_rbac_and_audit.py` (7/7 passed) | None |
| **4.2a** | Sanctioned, actual, available, deployed manpower (station & rank-wise) | `VERIFIED` | `backend/app/api/v1/district_forensics.py`, `backend/app/services/board_service.py:41-160`, `frontend/src/workspaces/district/DistrictWorkspace.tsx` | None |
| **4.2b** | Track all 7 duty categories (Station, Beat/Patrol, Court, Traffic, Investigation, Training, Special/Emergency) | `PARTIAL` | `seed/generator.py:85-160` (`STATION`, `BEAT_PATROL`, `COURT`, `INVESTIGATION`, `SPL_EMERGENCY`), `frontend/src/workspaces/command/CommandWorkspace.tsx:385-395` | `TRAFFIC` & `TRAINING` templates are not seeded in Vinobanagar requirements; category breakdown is only on Command Overview donut, not District Dashboard. |
| **4.2c** | Identify manpower shortages & availability | `PARTIAL` | `backend/app/api/v1/district_forensics.py`, `backend/app/services/committer.py:336-380`, `frontend/src/workspaces/command/CommandWorkspace.tsx:41` | `Shortage Map` tab removed from `DistrictWorkspace.tsx:14` and `Unfilled Slots` tab removed from `CommandWorkspace.tsx:41`; only numeric tile & Studio preview remain in UI. |
| **4.3a** | Daily, weekly, monthly roster generation | `VERIFIED` | `backend/app/api/v1/rosters.py:130-141`, `backend/app/api/v1/rosters.py:395-455`, `frontend/src/workspaces/command/RosterGeneratorModal.tsx` | None |
| **4.3b** | Allocate by rank, availability, eligibility, experience, leave, W/OFF, training, history, workload | `VERIFIED` | `engine/gates.py:29-33`, `engine/fairness.py:1-80`, `engine/passes.py:1-120` | None |
| **4.3c** | Avoid unnecessary repeats & excessive workload; station-specific requirements & rules | `VERIFIED` | `backend/app/api/v1/templates.py`, `backend/app/api/v1/stations.py`, `frontend/src/workspaces/command/CommandWorkspace.tsx:1100-1200` | None |
| **4.4a** | Explain why each officer was assigned (availability, rank, history, workload, leave, training, priorities) | `VERIFIED` | `engine/explain.py`, `engine/narrator.py`, `backend/app/api/v1/rosters.py:458-590`, `frontend/src/workspaces/command/WhyExplainDrawer.tsx` | `OfficerDecisionsTab` was removed from `CommandWorkspace.tsx:41` (slot-level `Why?` drawer still exposes all officers per slot). |
| **4.4b** | Fair tie-break & unfilled slot explanation | `VERIFIED` | `engine/fairness.py:32`, `engine/explain.py`, `backend/tests/test_roster_generation_studio.py` | Unfilled funnel UI tab removed from `CommandWorkspace.tsx:41`; warnings only shown in Studio Preview. |
| **4.5a** | Digital leave apply/approve, history, leave balance | `VERIFIED` | `backend/app/api/v1/leave.py`, `frontend/src/workspaces/me/MyDutyWorkspace.tsx:360-480` | None |
| **4.5b** | Weekly offs, C-OFFs, attendance/roll-call, auto availability update | `VERIFIED` | `backend/app/api/v1/leave.py:380-405`, `backend/app/api/v1/status_rollcall.py` | On SQLite, `trg_mint_coff` trigger (`002_dynamic_roster_triggers_views.py:385`) does not exist; C-OFF minting relies on app code only. |
| **4.5c** | Alert officers when leave approvals create shortages | `VERIFIED` | `backend/app/api/v1/leave.py:414-435`, `backend/app/api/v1/domino_simulate.py` | None |
| **4.6** | Modify rosters, replacements, mandatory reasons, approval workflow, notifications, history | `VERIFIED` | `backend/app/api/v1/rosters.py:900-1075`, `backend/app/api/v1/rosters.py:1500-1955`, `frontend/src/workspaces/command/OverrideModal.tsx` | None |
| **4.7a** | District dashboard, cross-station comparison, shortages | `VERIFIED` | `backend/app/api/v1/district_forensics.py`, `frontend/src/workspaces/district/DistrictWorkspace.tsx:14-196` | None |
| **4.7b** | Monitor duty allocation patterns, workload distribution & district reports in UI | `PARTIAL` | `backend/app/api/v1/district_forensics.py`, `backend/app/api/v1/reports_notify_audit.py:42-177` | Backend endpoints exist & pass tests, but `Workload Balance`, `Override Review`, and `R1–R9 Reports` tabs were removed from `DistrictWorkspace.tsx:14` (no UI surface for SP/DCRB to generate R1–R9 reports or inspect forensics). |
| **4.8a** | Notify new duties & roster changes | `VERIFIED` | `backend/app/api/v1/rosters.py:1014-1030`, `1581-1665` | None |
| **4.8b** | Send reminders for upcoming duties | `MISSING` | `backend/app/services/sms_service.py:66-69` (`DUTY_REMINDER` template defined) | Zero scheduler, cron job, or endpoint ever enqueues `DUTY_REMINDER` or creates `REMINDER` notifications. |
| **4.8c** | Alert officers about unfilled duties & manpower shortages | `VERIFIED` | `backend/app/services/committer.py:336-375`, `backend/app/api/v1/leave.py:414-420` | None |
| **4.8d** | Notify authorized officers about pending roster approvals | `PARTIAL` | `backend/app/api/v1/rosters.py:1058-1064`, `1748-1752` (`emit_event("approval.pending")`) | Emits SSE event only; does NOT persist a `Notification` row in DB for SHO/SP when a roster is submitted or approval is invalidated. |
| **4.8e** | Centralized communication mechanism | `VERIFIED` | `backend/app/api/v1/reports_notify_audit.py:384-425` (`/broadcasts`), `/notifications` | None |
| **4.9** | All 8 reports (R1–R8 + R9) + PDF/CSV export | `BROKEN` (PDF) / `PARTIAL` (UI) | `backend/app/services/reports.py:32-42`, `389-406`, `backend/app/api/v1/reports_notify_audit.py:65-177` | 1) **PDF generation fails on this machine** (`WeasyPrint` raises `OSError: cannot load library 'libgobject-2.0-0'`); silently falls back to `.html` (`reports.py:394-405`). 2) **No UI tab** exists in `DistrictWorkspace.tsx` or `CommandWorkspace.tsx` to invoke R1–R9 reports. |

### 1.2 Workflows (Section 5), Outcomes (Section 6), Security (Section 7), Demo (Section 8) & Page 6 Board

| Area | Status | Exact Evidence (`file:line`) | Concrete Gap |
|---|---|---|---|
| **Workflows 1–7** (Data entry → Availability → Req → Generate → Review → Communicate → Monitor) | `VERIFIED` | `backend/tests/test_phase5_e2e_rehearsal.py`, `backend/tests/test_roster_audit_and_textbee.py` | None |
| **Workflow 8 / Outcome 9** (Reports & Analytics in UI) | `PARTIAL` | `backend/app/services/reports.py:32-42`, `frontend/src/workspaces/district/DistrictWorkspace.tsx:14` | API works for CSV/HTML; PDF is `BROKEN` locally; UI report panel removed from `DistrictWorkspace.tsx`. |
| **Outcomes 1–8, 10** | `VERIFIED` | `engine/tests/`, `backend/tests/` (79 passed) | `test_dispatch_drill` currently fails (`backend/tests/test_incidents.py:55`). |
| **Sec 7 — Multi-station, Rules, Human-in-Loop, Overrides, RBAC, Auth, Encryption, Audit** | `PARTIAL` | `backend/app/core/security.py:35-190`, `backend/app/core/audit.py`, `backend/alembic/versions/001_static_semistatic_audit.py:234-275` | Default dev `JWT_SECRET` and `PII_ENC_KEY` hardcoded in `config.py:34-49`; audit immutability trigger (`trg_audit_immutable`) skipped on SQLite. |
| **Sec 8 — Demo Steps 1–8** | `PARTIAL` | `frontend/src/workspaces/command/CommandWorkspace.tsx`, `RosterGeneratorModal.tsx`, `WhyExplainDrawer.tsx` | Step 6 ("Highlight workload imbalance or repeated assignments") has Gini on Command Overview, but District Workload Balance / Repeat report UI was removed. |
| **Page 6 Vinobanagar Board (`ಬಲಾಬಲ`)** | `PARTIAL` | `backend/app/services/board_service.py:41-312`, `frontend/src/board/BalabalaBoard.tsx:1-426` | Strength matrix, roll-call, leave, night/day duties, HG/WHG are live; `FIR/UDR/KP_ACT/DP/FA` (`CaseHeadCount`) have no UI editor on the board (all render `0` for `2026-12-30`). |

---

## SECTION 2 — Brutally Honest Hardcoding & Mock-Fallback Expose

| Severity | File:Line | What Is Hardcoded | Why It Should NOT Be Hardcoded | Impact During Live Demo / Production |
|---|---|---|---|---|
| **HIGH** | `backend/app/core/config.py:34-49` | Default `JWT_SECRET` (`"duty-forge-dev-jwt-secret-..."`), `PII_ENC_KEY` (`"duty-forge-dev-pii-key-..."`), `SEED_DEFAULT_PASSWORD` (`"Demo@2026"`). | Secrets must fail-closed if unset in non-dev environments. | Anyone reading repo can forge JWTs or decrypt `phone_enc`/`address_enc` if env vars are omitted. |
| **HIGH** | `frontend/src/pages/LoginPage.tsx:197` | Hardcoded password `'Demo@2026'` and 12 static demo role entries (`DEMO_GROUPS`, lines 28–164). | Credentials should not live in frontend bundle; demo role list drifts if DB users change. | Breaks if seed password changes; exposes demo password in client JS bundle. |
| **HIGH** | `backend/app/api/v1/stations.py:307` | `target = on_date or date(2026, 7, 28)` fallback date for `/stations/{id}/board`. | Should default to `datetime.now(IST).date()`, not a fixed July 2026 date. | API calls omitting `?date=` return stale July 2026 board data. |
| **MED** | `frontend/src/api/client.ts:804-829` | 55 `withFallback(...)` wrappers + mutable in-memory `demoData.ts` (`1,326` lines of static Vinobanagar data). | Large parallel fake data layer increases drift risk vs live schema. | Currently gated strictly behind `if (offlineMode)` (`client.ts:807`), so live mode does NOT silently mask errors, but offline demo shows frozen July 2026 data. |
| **MED** | `frontend/src/workspaces/me/MyDutyWorkspace.tsx:197` | `const estHours28d = totalShifts28d * 10;` | Actual shift durations vary (`8h`, `12h`, `14h` per template + `actual_hours` in DB). | Displays fabricated hour totals instead of summing real `Assignment.actual_hours` / scheduled hours. |
| **MED** | `backend/app/api/v1/rosters.py:143-170` | `FAIRNESS_PRESETS` (`BALANCED`, `MINIMIZE_NIGHTS`, `STRICT_ROTATION`, `EXPERIENCE_FIRST`) weights hardcoded in Python dict. | Presets should be station/district configurable in DB rather than code-bound. | Changing preset weights requires code deploy. |
| **MED** | `backend/app/services/forensics.py:24-39, 136-138, 179, 232` | `VAGUE_PHRASES` list, `z <= -1.5`, `removals_count >= 8`, `tot >= 5 and cnt/tot > 0.6`, `gini > 0.15` hardcoded in Python instead of reading `station.rule_config_json["radar"]`. | `RuleConfig` already defines `radar` thresholds (`z_flag`, `concentration`, `gini_alert`, `vague_tau`) in `demoData.ts:73`, yet `forensics.py` ignores them. | Admin rule edits to radar thresholds have zero effect on anomaly flags. |
| **MED** | `backend/app/services/sms_service.py:42-77` | `TEXTBEE_ENDPOINT` and `SMS_TEMPLATES` (`en`/`kn` transliterated ASCII) hardcoded in Python dict; `"kn"` templates are Romanized English-Kannada, not configurable. | Templates should be admin-editable/configurable per deployment. | Cannot customize SMS wording without editing source code. |
| **LOW** | `engine/rules.py` / `engine/pairing.py:39-57` | Default `RuleConfig` values (12h rest, 24h post-night, `NB1`/`NB3`/`ERSS` compositions, `AKKA_PADE` women post). | Overridable via `station.rule_config_json`, but defaults assume Shivamogga template codes (`NB1`, `NB3`, `ERSS`, `AKKA_PADE`). | Stations using custom template codes must manually mirror them into `rule_config_json`. |
| **LOW** | `frontend/src/features/incidents/ResponseDesk.tsx:266` | Hardcoded incident categories `['Traffic','Medical','Fire','Public order','Other']` and skill filter `['DRIVER','CRIME','CCTNS','SB','SW','COMPUTER','LO']`. | Skills exist in DB (`PersonnelSkill`), not fetched dynamically. | New DB skills will not appear in the incident responder filter dropdown. |

---

## SECTION 3 — Complete Messaging, Alert & SMS Trigger Inventory

### 3.1 All Active Outbound Triggers

| Trigger Event | File:Line | Channels | Recipient(s) | Guardrails | Verified? |
|---|---|---|---|---|---|
| **Roster Generated (Unfilled Shortages)** | `backend/app/services/committer.py:336-375, 400-406` | In-App (`Notification`), SSE (`shortage.alert`, `roster.updated`), SMS Outbox (`CRITICAL_SHORTAGE`) | `to_role="SHO"` (station) | `enqueue_sms` idempotency key `shortage:{id}:v{ver}` + `require_allowlist=True` + dry-run/cap/armed gate in `dispatch_queued_sms` | `VERIFIED` |
| **Roster Published (Initial)** | `backend/app/api/v1/rosters.py:1647-1670` | In-App (`ROSTER_PUBLISHED`), SSE (`roster.published`, `board.delta`), SMS Outbox (`ROSTER_PUBLISHED`) | All assigned officers (`to_personnel`) | `idempotency_key=pub:{id}:v{ver}:{pid}` + `require_allowlist=True` + dry-run/cap/armed gate | `VERIFIED` |
| **Roster Revision Published (Diff Only)** | `backend/app/api/v1/rosters.py:1581-1635` | In-App (`DUTY_ASSIGNED` / `DUTY_REMOVED`), SSE, SMS Outbox | Only added & removed officers (1 notice each) | `idempotency_key=rev:{id}:v{ver}:{pid}:{ASSIGNED\|REMOVED}` + dry-run/cap/armed gate | `VERIFIED` |
| **Roster Manual Override / Swap** | `backend/app/api/v1/rosters.py:1014-1064` | In-App (`DUTY_CHANGED`), SSE (`assignment.changed`, `approval.pending`) | Added & removed personnel | No SMS enqueued on draft override (fires on revision publish) | `VERIFIED` |
| **Duty Extension / Completion** | `backend/app/api/v1/rosters.py:2033-2045` | In-App (`DUTY_CHANGED`), SSE | Assigned officer | In-App + SSE only | `VERIFIED` |
| **Leave Applied** | `backend/app/api/v1/leave.py:233-245` | In-App (`LEAVE_REQUESTED`), SSE | `to_role="SHO"` | In-App + SSE only | `VERIFIED` |
| **Leave Approved / Rejected + Shortage** | `backend/app/api/v1/leave.py:414-440` | In-App (`LEAVE_APPROVED` / `LEAVE_REJECTED`, `SHORTAGE`), SSE | Applicant officer + `to_role="SHO"` | In-App + SSE only | `VERIFIED` |
| **Domino Replacement / Bandobast** | `backend/app/api/v1/domino_simulate.py:159-184, 373-468` | In-App (`DOMINO_ALERT` / `DUTY_CHANGED`), SSE (`assignment.changed`, `board.delta`, `bandobast.*`) | Affected officers / station | In-App + SSE only | `VERIFIED` |
| **Roll-Call Absence / Drift** | `backend/app/api/v1/status_rollcall.py:291-308, 371` | In-App (`DOMINO_ALERT`), SSE (`board.delta`, `domino.alert`, `drift`) | `to_role="SHO"` | In-App + SSE only | `VERIFIED` |
| **Incident Open / Assign / Transition / Overdue** | `backend/app/api/v1/incidents.py:246-290` | In-App (`INCIDENT_*`), SSE (`incident.*`) | `to_role="SHO"` / assigned `to_personnel` | Scoped to station/assignee | `BROKEN` (`test_dispatch_drill` failed at `test_incidents.py:55`) |
| **Manual Test SMS** | `backend/app/api/v1/reports_notify_audit.py:341-380` | SMS Outbox (`SMS_TEST`) + immediate `dispatch_queued_sms` | Single target phone | `TEXTBEE_ALLOWED_PHONES` + `TEXTBEE_DAILY_CAP` (40) + `TEXTBEE_DRY_RUN` + `_sms_live_armed` (`Shift+1`/`Shift+0`) | `VERIFIED` |
| **Station Broadcast** | `backend/app/api/v1/reports_notify_audit.py:408-425` | DB `Broadcast` table | Station / District | No SSE push on broadcast creation | `PARTIAL` |

### 3.2 PS-1 Module 4.8 Notification Gaps & Quota Risks

| PS-1 4.8 Requirement | Status | Gap / Quota Risk |
|---|---|---|
| New duty & roster change notifications | `VERIFIED` | **Quota Risk:** `enqueue_sms` in `rosters.py:1595, 1622` (revision diff) does NOT pass `require_allowlist=True` at enqueue time (allowlist is still enforced at dispatch in `sms_service.py:258`, logging `SKIPPED_ALLOWLIST`, so TextBee quota is protected, but outbox fills with skipped rows). Also, `dispatch_queued_sms` has **no background worker loop**—queued SMS from publish/shortage stay `QUEUED` until `POST /api/v1/sms/dispatch` is manually called. |
| Upcoming duty reminders | `MISSING` | `DUTY_REMINDER` exists only as an unused string in `sms_service.py:66`. No background scheduler generates pre-shift reminders. |
| Unfilled duties & shortage alerts | `VERIFIED` | Fires on commit (`committer.py:336`) and leave shortage (`leave.py:414`). |
| Pending roster approval alerts | `PARTIAL` | `rosters.py:1058, 1748` only emits SSE `approval.pending`; never creates a persisted `Notification` row for SHO/SP. |
| Centralized communication | `PARTIAL` | `POST /broadcasts` (`reports_notify_audit.py:408`) saves to DB without emitting an SSE event. |

---

## SECTION 4 — Honest Status: Unified Database & Semi-RAG / Semantic Layer

### 4.1 Unified / Converged Database Reality
- **Active Local Engine:** **SQLite 3** (`sqlite+aiosqlite:///.../backend/duty_forge.db`, `backend/app/core/config.py:16`, confirmed by `/api/v1/health` returning `"dialect":"sqlite"`). PostgreSQL 16 (`pgvector/pgvector:pg16`) is defined in `infra/docker-compose.yml:3` and `infra/init-pg.sql:3`, not running locally.
- **PostgreSQL-Only Features Bypassed on SQLite:**
  1. Extensions `pgcrypto`, `btree_gist`, `vector` (`001_static_semistatic_audit.py:28-31`) — skipped on SQLite.
  2. Non-overlapping `EXCLUDE USING gist` constraints on `station_charge` (`001:224`), `status_period` (`002:324`), and `assignment` (`002:331`) — **NOT enforced at DB level on SQLite** (only app-level checks).
  3. Audit hash-chain & immutability triggers `trg_audit_chain` / `trg_audit_immutable` (`001:234-275`) — **NOT enforced at DB level on SQLite** (audit rows can be modified/deleted directly in SQLite; chain computed in Python `audit.py`).
  4. Conservation trigger `fn_check_day_status_conservation` (`002:340`), C-OFF mint trigger `trg_mint_coff` (`002:385`), and publish guard trigger `trg_guard_roster_publish` (`002:415`) — **all skipped on SQLite**.
  5. `override.reason_vec_pg vector(384)` + HNSW cosine index (`002:314-315`) — **skipped on SQLite**; SQLite stores a JSON list of 384 floats in `override.reason_embedding`.
  6. Views `v_district_strength` and `v_rollcall_pool` (`002:435-459`) — PG-only (SQLite only creates `v_strength`, `v_repeat`, `v_shortage`, lines `489-534`).
  7. Cross-worker SSE `LISTEN/NOTIFY` — PG-only; SQLite uses in-process memory + `EventOutbox` table.
- **Schema / Startup Drift:** `backend/app/main.py:39-66` uses `Base.metadata.create_all` + manual `ALTER TABLE` patches on SQLite instead of invoking Alembic automatically, though local `duty_forge.db` was upgraded to Alembic rev `007_roster_generation_studio`.

### 4.2 Semi-RAG / Semantic Retrieval / `RAF` Status
- **Status:** `MOCKED_OR_STUBBED` (for neural embeddings / pgvector retrieval) / `MISSING` (for RAG / SOP retrieval / LLM).
- **Exact Evidence:**
  - `backend/app/services/forensics.py:48-64` (`embed_reason_local`): Uses a **deterministic 384-d signed-hash bag-of-words + bigrams** (`hashlib.blake2b` feature hashing into `numpy` array), NOT `sentence-transformers`, NOT MiniLM, NOT an LLM, and NOT `pgvector` queries.
  - `backend/app/services/forensics.py:255-315` (`compute_reason_clusters`): Runs `sklearn.cluster.KMeans` in-memory over those hashed lexical vectors to group override justification strings.
  - `backend/app/services/forensics.py:76-84` (`_is_vague_text`): Uses substring check against `VAGUE_PHRASES` + cosine similarity of the hashed lexical vector against one hardcoded string (`"as per order admin reason routine adjustment"`).
  - `backend/alembic/versions/002_dynamic_roster_triggers_views.py:314`: Creates `override.reason_vec_pg vector(384)` on PostgreSQL, **but zero Python code anywhere in the repo ever writes to or queries `reason_vec_pg` or uses the `pgvector` Python package** (listed in `backend/requirements.txt:20` but never imported).
  - **Zero RAG / RAF / SOP retrieval:** No document store, no chunker, no vector search endpoint, no retrieval-augmented generation exists anywhere in the codebase.

---

## SECTION 5 — Empirical Verification Snapshot (Raw Command Results)

| Check | Command | Result | Exact Raw Output / Details |
|---|---|---|---|
| **1. Pytest Suite** | `.\.venv\Scripts\python.exe -m pytest -q engine/tests backend/tests -rs` | **FAIL (1 failed, 79 passed, 0 skipped)** in `96.88s` | **Failure:** `backend/tests/test_incidents.py::test_dispatch_drill` line `55`: `assignment, = await alerts(pc, "INCIDENT_ASSIGNED")` → `ValueError: not enough values to unpack (expected 1, got 0)` (caused by `eligible[0]` no longer matching `pc1074` after seeding `pc1073`/`pc1129`/`pc1582` or PI rank change). |
| **2. Architecture Boundary** | `.\.venv\Scripts\lint-imports.exe` | **PASS** | `Analyzed 35 files, 154 dependencies. Contracts: 1 kept, 0 broken.` (`engine/` has 0 DB/HTTP/framework imports). |
| **3. Local PDF Export** | `python -c "import weasyprint; ..."` | **FAIL** | `WEASYPRINT_FAIL: OSError cannot load library 'libgobject-2.0-0': error 0x7e`. `reports.py:394-405` silently falls back to `.html`. |
| **4. Frontend Typecheck & Build** | `cd frontend; npm.cmd run typecheck; npm.cmd run build` | **PASS** | `tsc --noEmit`: 0 errors; `vite build`: `1606 modules transformed`, built in `6.22s`. |
