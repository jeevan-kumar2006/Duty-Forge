# task.md — Phased Build Checklist (vertical slice first)

Legend: `[ ]` todo · `→` depends on · **Exit** = phase gate

## P0 Foundation
- [ ] T0.1 Monorepo scaffold (`engine/`, `backend/`, `frontend/`, `seed/`, `infra/`), Makefile, `.importlinter` (engine ⟂ sqlalchemy/fastapi/httpx)
- [ ] T0.2 `infra/docker-compose.yml`: postgres:16 + pgvector, api, web, nginx (self-signed TLS 1.3) → T0.1
- [ ] T0.3 Alembic rev 001: extensions, enums, static + semi-static tables, `audit_log` + hash-chain/immutable triggers → T0.2
- [ ] T0.4 SQLAlchemy 2.0 models + pydantic schemas for rev 001 → T0.3
- [ ] T0.5 Auth: argon2id, JWT+refresh, `role_t`, `user_scope`, `require(role, scope)` deps; audit middleware → T0.4
- [ ] T0.6 Seed generator: 4 stations, Vinobanagar exact p.6 YAML, HG pool, users per role → T0.4
- [ ] T0.7 Frontend shell: Vite+TS+Tailwind, router per role, i18n kn/en, Noto Sans Kannada, openapi-typescript client → T0.5
- [ ] T0.8 Personnel CRUD + CSV import API/UI; `v_strength` (sanctioned/actual/vacant, HG excluded) → T0.5, T0.7
- **Exit:** login as each role; Vinobanagar strength grid = 1/4/6/13/25 vs 1/3/6/13/24, vacant PSI 1, PC 1; audit chain verifies.

## P1 Roster Vertical Slice (engine-first)
- [ ] T1.1 `engine/types.py`, `rules.py` (pydantic-free RuleConfig dataclass + defaults matrix) → T0.1
- [ ] T1.2 `gates.py` G1–G14 + unit tests per gate → T1.1
- [ ] T1.3 `fairness.py` normalized score + deterministic tie-break; `strain.py` SU + decay → T1.1
- [ ] T1.4 `pairing.py` composition (PC/HC+HG, women posts, HG bars) → T1.2
- [ ] T1.5 `passes.py` Pass 0–4 with MRV ordering; anchor + understudy (pass 1) → T1.2–T1.4
- [ ] T1.6 `explain.py` explain JSON + runner-up Δ; unfilled funnel → T1.5
- [ ] T1.7 `conservation.py` bucket map + Δ report; Hypothesis property tests (no missing/double; Σ=Actual) → T1.5
- [ ] T1.8 Alembic rev 002: dynamic + roster tables, `assignment`/`status_period` EXCLUDE, `day_status` + deferred conservation trigger, views `v_rollcall_pool`, `v_shortage` → T0.3
- [ ] T1.9 `SnapshotBuilder` (DB→StationSnapshot, snapshot_hash) + `Committer` (txn, version CAS, day_status upsert, audit) → T1.8, T1.7
- [ ] T1.10 API: templates/requirements CRUD, `POST /rosters/generate`, `GET /rosters/{id}`, `/explain`, `/stations/{id}/rules` (+schema) → T1.9
- [ ] T1.11 UI Command: Roster grid, Why? drawer, Unfilled cards, SU heat strip, Gini badge, Rules editor → T1.10
- [ ] T1.12 UI ಬಲಾಬಲ board (read-only, kn/en, Δ badge, print) → T1.10
- **Exit:** Vinobanagar weekly roster <2 s; 100 % explain JSON; pins unchanged; no 2‑HG/solo beats; Kote shows funnel; determinism test (same input ⇒ same hash).

## P2 Leave, Attendance, Overrides, Approval
- [ ] T2.1 Roll-call API/UI → `attendance`, DUE_FROM_LEAVE→ACTIVE transition, pool recompute → T1.9
- [ ] T2.2 Status entry API/UI (W/OFF, CL, TRAINING, OOD, SPL, ABSENT; out_station flag) → T1.9
- [ ] T2.3 Leave apply/approve/reject + balance; auto `status_period` on approve → T2.2
- [ ] T2.4 `mint_coff` trigger + C‑OFF ledger UI; G11 redemption → T2.2
- [ ] T2.5 Override API (`PATCH …/assignments`, If-Match) with reason code/text, gate check, burden SU; `/slots/{id}/candidates` → T1.10
- [ ] T2.6 State machine DRAFT→PROPOSED→APPROVED→PUBLISHED; Acting PSI‑1 via `station_charge`; publish blocked if Δ≠0 → T2.5
- [ ] T2.7 Roster history/version diff UI; Override + Approve bar UI → T2.6
- [ ] T2.8 Service events (transfer/promotion/deputation/training) API/UI → T0.8
- **Exit:** approve CL → re-generate excludes officer; W/OFF cancel mints C‑OFF in same txn; hard-gate override blocked; history shows all versions.

## P3 Differentiators
- [ ] T3.1 `engine/bitsets.py` eligibility bitsets per (tpl, block) → T1.2
- [ ] T3.2 `engine/shockwave.py` + `POST /simulate/shockwave` + `/leave/{id}/preflight`; Pre-flight modal → T3.1, T2.3
- [ ] T3.3 `engine/domino.py` 0/1/2-hop + disruption cost; `/domino/plan`, `/domino/{id}/commit` (FOR UPDATE, atomic); Domino modal + SSE `domino.alert` on ABSENT critical → T3.1, T2.1
- [ ] T3.4 `engine/harvest.py` Safe-Harvest + skeleton proof; bandobast CRUD; Harvest planner UI → T3.1
- [ ] T3.5 Drift detector D1–D4 (`drift_flag`), resolver UI, board interactive bucket drag → T1.12, T2.1
- [ ] T3.6 Forensics: burden Δ, overrider concentration, Gini; local embedder job → `override.reason_vec`; k-means clusters; Radar UI → T2.5
- [ ] T3.7 pytest-benchmark: shockwave & harvest p95 <20 ms (60 officers × 72 h; 4 stations) → T3.2, T3.4
- **Exit:** demo steps 2:15–4:25 run green; benchmarks pass; domino commit leaves Δ=0.

## P4 District, Notifications, Reports
- [ ] T4.1 District dashboard API/UI (station×rank grid, shortage heat map, equity panel), scope-filtered → T1.9
- [ ] T4.2 SSE hub on `LISTEN/NOTIFY`; `useSSE`; events per §6 → T2.6
- [ ] T4.3 Notifications: assignment changes, T‑2 h reminders (APScheduler), shortage, pending approval; broadcasts feed → T4.2
- [ ] T4.4 Reports R1–R8 (Jinja2→WeasyPrint PDF kn/en + CSV), sha256 footer, `report_job` → T2.7
- [ ] T4.5 Audit viewer + `/audit/verify` → T0.3
- **Exit:** all 8 reports export; SSE refresh <5 s; DySP sees only sub-division.

## P5 Hardening + Demo
- [ ] T5.1 RBAC matrix tests (role × endpoint × scope); PII masking; pgcrypto key via env/secret file → T4.*
- [ ] T5.2 nginx TLS 1.3 + HSTS; rate-limit login; backup script (`pg_dump` + WAL) → T0.2
- [ ] T5.3 Seed final 4-station scenarios (Tunga Nagar 60‑d override history, Kote shortage, Doddapete surplus) → T0.6, T3.6
- [ ] T5.4 Demo script rehearsal per plan §9 (≤5 min), reset script `make demo-reset` → T5.3
- [ ] T5.5 README: run, roles/creds, architecture, traceability link → T5.4
- **Exit:** clean `docker compose up` → seeded demo end-to-end with zero manual DB edits.

## Critical Path
`T0.1 → T0.3 → T1.8 → T1.9 → T1.10 → T2.5 → T2.6 → T3.3 → T4.2 → T5.4` (engine track T1.1–T1.7 runs in parallel with T0.2–T0.8)
