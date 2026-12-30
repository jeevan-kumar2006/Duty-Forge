# Duty Forge — Shivamogga District Police HRMS & Smart Duty Roster (PS 1)

On-prem, bilingual (`kn`/`en`), deterministic, explainable HRMS and Smart Duty Roster platform built for Shivamogga District Police (`PESITM-ps1.pdf`).

## Architecture
- **`engine/`** — Pure Python roster core (stdlib + dataclasses only; zero DB/HTTP imports enforced via [`.importlinter`](.importlinter)). Implements gates `G1–G14`, passes `0–4`, fairness scoring (`1 - C_hat` escrow; override burden never used), pairing physics (composite `PC/HC + HG` Night Beats, ERSS driver lead, women posts), explain JSON with top-2 runner-ups, zero-drift conservation check (`Δ=0`), `0/1/2`-hop domino solver, 72-h Leave Pre-Flight shockwave, and District Safe-Harvest with Survival Skeleton hard lock.
- **`backend/`** — FastAPI + SQLAlchemy 2.0 async + Alembic migrations (`001`–`006`) targeting PostgreSQL 16 (`pgcrypto`, `btree_gist`, `pgvector` for override reasons only) with a clean SQLite dev/test fallback enforcing equivalent invariants. Includes argon2id auth, JWT (15m) + refresh, 9 roles, Acting PSI-1 `acting_for` support, append-only SHA-256 audit hash chain, partial-overlap roster superseding, approval invalidation on material edits, actual vs. scheduled duty hours (`/start`, `/extend`, `/complete`), durable `EventOutbox` SSE with recipient/role/station-scoped delivery & replay gap detection, provider-independent bilingual EN/KN `SmsOutbox` (simulated mode by default), and Jinja2/WeasyPrint R1–R9 reports with SHA-256 footer & date filtering.
- **`frontend/`** — React 18 + TypeScript + Vite + Tailwind CSS with bilingual `kn`/`en` i18n, Noto Sans Kannada typography, 4 role-based workspaces (`Station`, `Command`, `District` — `Strength Grid`, `Map & Emergencies`, real-time `Special Deployment`, and `My Duty`), shared print-ready bilingual `ಬಲಾಬಲ` Station Board mirroring Page 6, reusable entity hover previews & slide-over detail drawers (`PersonnelLink` / `StationLink`), and interactive Mapbox station pin popups with **More Info** drill-down.
- **`seed/`** — Deterministic `random.Random(2026)` 4-station synthetic dataset:
  - **Vinobanagar (`ವಿನೋಬನಗರ`)**: Exact Page 6 strength (`1/4/6/13/25` vs `1/3/6/13/24`), belt nos., HG pool (`HG-196, 62, 177, 220, WHG-109`), pinned posts, and drifts `D1–D4`.
  - **Doddapete (`ದೊಡ್ಡಪೇಟೆ`)**: Surplus donor station for Safe-Harvest.
  - **Kote (`ಕೋಟೆ`)**: Under-staffed station with CL/Training causing unfilled-slot root-cause funnels.
  - **Tunga Nagar (`ತುಂಗಾನಗರ`)**: 60-day override anomaly (`PC-2207` relieved 11× with vague reasons, `PC-2231` absorbing burden) for Forensic Radar.
- **`infra/`** — `docker-compose.yml` (`pgvector/pgvector:pg16`, `api`, `web`, `nginx` TLS 1.3), `nginx.conf`, `backup.sh`, `generate-cert.sh`.

## Documentation
- [docs/PRD.md](docs/PRD.md) — Product Requirements & Page 6 Ground Truth
- [docs/implementation_plan.md](docs/implementation_plan.md) — Architecture, Schema, Engine Spec, API, Seed & Policy Matrix
- [docs/task.md](docs/task.md) — Phased Build Checklist (P0–P5)

## Confirmed Policy Defaults
- Court scaling (`rule_config_json.court_scaling`): `SUN=0`, `SAT2=0`, `SAT4=1`, `HOLIDAY=0`.
- Hard gates (`G1–G6, G8–G10, G12`) **cannot be forced**; soft rules (`G7, G11, G13, G14`) may be forced with a mandatory reason (`override_reason_min_chars=10`).

## Demo Accounts (Password: `Demo@2026`)
| Username | Role | Scope |
|---|---|---|
| `sp` | `SP` | Full District (Shivamogga) |
| `dysp` | `DYSP` | Shivamogga Urban Sub-Division |
| `dcrb` | `DCRB` | District (Audit & Reports) |
| `sho` | `SHO` | Vinobanagar PS |
| `acting_psi` | `ACTING_PSI` | Vinobanagar PS (`acting_for` active) |
| `sw` | `SW` | Vinobanagar PS |
| `asw` | `ASW` | Vinobanagar PS |
| `pc1074` | `PERSONNEL` | Own duties & profile only |
| `sysadmin` | `SYSADMIN` | Full District |

## Quick Start (Docker / PostgreSQL 16 + TLS 1.3)
```bash
cp infra/.env.example infra/.env
bash infra/generate-cert.sh
docker compose -f infra/docker-compose.yml up -d --build
```

## Local Development (Without Docker)
```bash
# Backend (uses local SQLite fallback + auto-seed)
python -m seed.generator --reset --apply
python -m uvicorn backend.app.main:app --reload --port 8000

# Frontend
cd frontend && npm install && npm run dev
```

## Tests & Checks
```bash
.\.venv\Scripts\python.exe -m pytest -q engine/tests backend/tests -rs   # 74 passed, 0 skipped
.\.venv\Scripts\lint-imports.exe                                       # 1 kept, 0 broken
Set-Location frontend; npm.cmd run typecheck; npm.cmd run build
```

## TextBee SMS setup

1. Copy `backend/.env.example` to `backend/.env` if you have no backend configuration yet. Keep real credentials out of Git. Existing shell variables take precedence, followed by backend, root and then SMS-only settings from `infra/.env`.
2. Connect an Android device with SMS permission and an active SIM to TextBee. Enter the API key and approved numbers in `TEXTBEE_ALLOWED_PHONES`. Use international numbers separated by commas. Device ID is optional. Set `TEXTBEE_DRY_RUN=false` only when ready for live use.
3. Run one backend process with `python -m uvicorn backend.app.main:app --port 8000`. The live switch and dispatch lock are process-local. Do not run multiple workers. Restart after editing environment variables.
4. Sign in as SHO in online mode. Open SMS in the header. Check the allowlist and use Link number to officer to associate a verified number with the correct personnel record. This changes the stored profile number. Demo profiles use generated numbers.
5. Enable live SMS. This arms automatic delivery server-wide, including eligible upcoming reminders. Enter an allowed number and use Send one test SMS. Use Refresh status and check the TextBee dashboard for the batch ID. SENT records mean gateway acceptance. Verify delivery on the receiving phone. Disable live SMS after testing.

Publication, revised duties, critical shortages, upcoming shifts within an hour, incident assignments, leave decisions, deployment changes and published replacements use automatic alerts when live. Notices and station broadcasts have an explicit SMS checkbox. Their contents stay inside DutyForge. Accounts without linked eligible contact numbers receive in-app updates only.

The queue runs every five seconds while armed. Transient errors receive up to three attempts. Rate limits and daily caps stop sending. Old messages from before arming are never replayed. Test messages are dispatched separately. No delivery receipts are inferred.
