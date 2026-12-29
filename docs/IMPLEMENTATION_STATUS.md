# DutyForge Implementation Status & Release Handoff

- **Baseline Commit**: `24a2ecc` (`feat(ui): role separation, fix leave/ledger, cleanup jargon, 1-page A4 P6 board`)
- **Date**: 2026-12-29
- **Database Tested**: Isolated SQLite (`aiosqlite`) + Alembic migrations `001` → `005` (`upgrade head`, `downgrade -1`, `upgrade head` verified on disposable SQLite DB)
- **Alembic Migrations Added**:
  - `backend/alembic/versions/004_requirements_and_roster_lifecycle.py` (non-destructive requirement metadata/cancel columns & `roster.parent_roster_id`)
  - `backend/alembic/versions/005_ledger_receipts_and_ack.py` (`assignment.acknowledged_at` & `workload_receipt` idempotency table)

## Phase Summary

| Phase | Scope | Status | Verification Evidence |
| :--- | :--- | :---: | :--- |
| **Phase 01 (P0)** | 9-role capability matrix, delegation expiry (`StationCharge.during_end`), multi-member roster normalization & grid, strict live vs. labelled demo separation | **PASSED** | `test_rbac_and_audit.py` (9 roles, ASW/SYSADMIN restrictions, Acting PSI expiry), `tsc --noEmit`, `vite build` |
| **Phase 02 (P0)** | Unified interval availability (`availability.py`), requirement CRUD, real calendar months (Feb 2028 = 29d), empty proposal rejection (`422 ADD_REQUIREMENTS`), roster lifecycle/superseding/`If-Match`, leave overlap/cross-year/cancel/replacement preview, effective-dated transfers, personal duty isolation | **PASSED** | `test_scheduling_and_approval.py` (50-staff disjoint + overlap math = 18 available, Feb 2028 = 29d, stale `412`, unapproved publish `409`, revise/supersede) |
| **Phase 03 (P1)** | Idempotent `WorkloadReceipt` + `StrainLedger` completion, emergency resolution workload, SSE monotonic `id` + `since_id`/`Last-Event-ID` replay, duty acknowledgement, station-scoped R1–R9 exports/downloads with honest HTML fallback notice & period deduplication | **PASSED** | `test_fairness_updates_reports.py`, `test_sse.py`, `test_incidents.py` |
| **Phase 04 (P1)** | Role first-action bars, A4 print register shortages/approval footer & Kannada/long-name wrapping, bilingual EN/KN polish, Alembic `001→005` upgrade/downgrade recovery | **PASSED** | `alembic upgrade head` / `downgrade -1` / `upgrade head` = `0`, `vite build` clean |
| **Phase 05 (Release)** | `hypothesis` restored (zero skipped tests), full 10-step Page 9 multi-session E2E rehearsal (`test_phase5_e2e_rehearsal.py`), import-linter boundary check | **PASSED** | `69 passed, 0 skipped`, `lint-imports` (`1 kept, 0 broken`), `typecheck` & `build` clean |

## Local Start & Verification Commands (Windows PowerShell)

```powershell
# Run full automated test suite (engine + hypothesis property tests + backend + 10-step E2E)
.\.venv\Scripts\python.exe -m pytest -q engine/tests backend/tests -rs

# Verify pure-engine architectural boundary
.\.venv\Scripts\lint-imports.exe

# Typecheck & build frontend
Set-Location frontend
npm.cmd run typecheck
npm.cmd run build
Set-Location ..

# Start live backend & frontend for demo
.\.venv\Scripts\uvicorn.exe backend.app.main:app --port 8000
# In a second terminal:
Set-Location frontend; npm.cmd run dev
```

## Unverified Environment-Dependent Integrations (Documented per Phase 5 Criteria)
- **PostgreSQL 16 + pgvector / EXCLUDE gist triggers**: Not running locally in this workspace; all schema, overlap, publish-guard, and hash-chain invariants were verified against isolated SQLite + Alembic migrations. Run against PostgreSQL separately before production deployment.
- **Native WeasyPrint PDF binary**: Verified `HAS_WEASYPRINT = False` on this Windows host (native GTK libraries not installed). PDF requests cleanly fall back to printable HTML (`fmt: "html"`) with an explicit `fallback_notice` banner; do not claim native binary PDF rendering on this host until GTK/WeasyPrint system libraries are installed.
- **Live Mapbox GL Tiles**: Requires a valid public `VITE_MAPBOX_ACCESS_TOKEN` and external network access; station list fallback and synthetic location labelling remain verified without external tiles.
