# PRD — Shivamogga District Police HRMS & Smart Duty Roster (PS 1)

Source: `PESITM-ps1.pdf` pp.1–6 · Ground truth board: ವಿನೋಬನಗರ ಪೊಲೀಸ್ ಠಾಣೆ, ದಿನಾಂಕ 28‑07‑2026 (p.6)

## 1. Problem
| # | PS 1 §2 pain | Root cause |
|---|---|---|
| P1 | Manpower split across registers/spreadsheets | No single system of record |
| P2 | No real-time view of available/deployed/on-leave | Status changes not captured as events |
| P3 | Manual roster prep is slow | No rule engine |
| P4 | Repeated hard duties on same people | No workload memory |
| P5 | W/OFF, leave, training, court, emergencies untracked | No unified status timeline |
| P6 | No cross-station visibility | Station-silo data |
| P7 | Shortages + replacements found late | No look-ahead simulation |
| P8 | No record of allocation decisions | No explainability/audit |

## 2. Goals / Non-Goals
| Goals | Non-Goals |
|---|---|
| G1 Single district DB of personnel + status timeline | Payroll, pension, GPF, ACR/APAR, medical claims |
| G2 Deterministic, explainable roster engine (daily/weekly/monthly) | Recruitment, disciplinary proceedings, transfers *decision* workflow (only record transfers) |
| G3 SHO keeps final authority; every override reason-logged | Replacing SHO judgement / auto-publishing without approval |
| G4 Zero-drift headcount (conservation invariant) | CCTNS case management (only case-head counters on board) |
| G5 District monitoring, look-ahead dry-runs, bandobast harvest | Mobile native app (responsive web only in prototype) |
| G6 On-prem, RBAC, encrypted, append-only audit | ML-based assignment (ML only clusters override text) |

## 3. Page 6 Ground Truth (seed + validation oracle)
| Layer | Board element | Values (Vinobanagar) |
|---|---|---|
| Static | Ranks / ಮಂಜೂರಾದ ಸಿಬ್ಬಂದಿ | PI 1 · PSI 4 · ASI 6 · HC 13 · PC 25 |
| Static | ದಾಖಲಾದ ಪ್ರಕರಣಗಳ ವಿವರ | FIR, UDR, KP ACT, DP, FA |
| Semi-static | ಹಾಲಿ ಇರುವ | PI 1 · PSI 3 · ASI 6 · HC 13 · PC 24 |
| Semi-static | ಠಾಣಾ ಮೇಲ್ವಿಚಾರಣೆ | PI / Station Charge: PSI‑1 (IO) |
| Semi-static | Cadre tags | WASI, WHC, WPC, CPC, CHC; HG/WHG (aux) |
| Semi-static | Pinned posts | SW/ASW HC‑06, PC‑1266 · SB CHC‑472 · Computer WHC‑31 · LO Asst CHC‑120, 431, WHC‑159, 254 |
| Dynamic | ಹಾಜರಾತಿಗೆ ಹಾಜರಾಗಬೇಕಾದವರು (roll-call) | ASI V, RD · HC/WHC 06,175,431,472, WHC‑31,159,254 · PC/WPC 1074,1129,1266,1438,1543,1611,1704, WPC‑1582 |
| Dynamic | ರಜೆಯ ಮೇಲಿರುವವರು | W/OFF HC‑190, PC‑1808, 1141 · ABSENT CPC‑1213 · CL — · COM/Leave — |
| Dynamic | ಕರ್ತವ್ಯದ ಮೇಲಿರುವವರು (night/away) | Akka Pade WASI(H) · Night SHO HC‑368 · ERSS PC‑1729, PC‑1871, HC‑409 · Night Sentry PC‑1133 · G/M Beat HC‑120 · NB1&2 PC‑1823+HG‑196 · NB3&4 PC‑1154+HG‑62 · NB PC‑1185+HG‑177 · SPL/OOD PC‑1170 (JNPS) · Training ASI(I) Kadooru · Due‑from‑night ASI(R) · Due‑fm‑Com/L CPC‑1556 · Spl Duty Kundapura PC‑1073, 1820 |
| Dynamic | ಕರ್ತವ್ಯಕ್ಕೆ ನೇಮಿಸಿದ ವಿವರ (day) | Day SHO HC‑175, 171 · Process HC‑316, PC‑1611 · W/C PC‑1704 · Court PC‑1438, WPC‑1582 · Crime PC‑1074,1174,1543,1556 · Day Sentry WPC‑1857, 1891 · Day Sector ASI(V),(RD) · Petition ASI(M) · Day Duty PC‑1129, WPC‑1824 · Day HG‑220, WHG‑109 |
| Derived | Vacant | PSI 1 · PC 1 |
| Derived | ಪ್ರಸ್ತುತ (present) | PI 1 · PSI 1 · ASI 6 · HC 13 · PC 23 |

**Board drift observed (twin must flag, not silently fix):**
| ID | Drift | Invariant rule hit |
|---|---|---|
| D1 | PSI: actual 3, OOD 1, present 1 → 1 PSI unaccounted | missing bucket |
| D2 | HC‑120 on G/M Beat (night) and "(CHC 120)" LO Asst | double-booked → requires `dual_charge` flag |
| D3 | CPC‑1556 "Due fm Com/L" and on Crime Duty | status transition DUE_FROM_LEAVE→ACTIVE must be recorded at roll-call |
| D4 | HC‑171, PC‑1174 assigned day duty but absent from roll-call list | assignment ∉ roll-call pool |

## 4. Personas & Acceptance Criteria
### 4.1 SW/ASW — Station Writer (data steward)
| AC | Given | When | Then |
|---|---|---|---|
| SW‑1 | Station personnel list | SW adds officer (name, rank, belt no., DOJ, gender, cadre, skills) | Profile saved; actual strength + vacant recomputed; audit row written |
| SW‑2 | Morning roll-call 08:00 | SW marks present/absent/due-from-leave reported | Status timeline updated; roll-call pool recomputed; ABSENT on a CRITICAL slot raises domino alert |
| SW‑3 | Approved CL/W‑OFF/Training exists | SW opens ಬಲಾಬಲ board | Officer shown in correct bucket; board totals satisfy conservation invariant (Δ=0) |
| SW‑4 | Any bucket sum ≠ Actual | Board renders | Red drift banner listing officer IDs + rule (missing / double / unrecorded transition); publish blocked |
| SW‑5 | Board for date D | SW clicks Print/PDF | Bilingual (kn/en) A4 board matching p.6 layout |

### 4.2 PI/SHO + Acting PSI‑1 — Station Authority
| AC | Given | When | Then |
|---|---|---|---|
| SHO‑1 | Duty requirements + statuses for week W | SHO clicks Generate | Proposal ≤2 s; every assignment has explain JSON; every unfilled slot has root-cause funnel |
| SHO‑2 | Assignment X | SHO opens "Why?" | Shows passed gates, score breakdown, top‑2 runner-ups with per-term Δ |
| SHO‑3 | Proposal | SHO swaps/removes/adds with reason code + text | Override stored with burden Δ (SU); roster version++; affected officers notified on publish |
| SHO‑4 | Override would break hard gate (e.g., 2 HG beat, rest < min) | SHO submits | Blocked with gate ID; SHO may force only for soft rules with mandatory reason |
| SHO‑5 | Leave request for D | SHO clicks Approve | 72‑h shockwave pre-flight runs <20 ms; shows cliffs (slot, block, slack) before confirm |
| SHO‑6 | Night Sentry reliever ABSENT, reserve empty | Alert fires | 2-hop domino plan shown (chain + cost); one-click atomic commit |
| SHO‑7 | Officer's W/OFF cancelled | SHO saves | C‑OFF credit minted in same txn; visible in officer ledger |
| SHO‑8 | Acting PSI‑1 has station charge | PI absent | Acting PSI‑1 has SHO permissions for that station, audit shows `acting_for` |
| SHO‑9 | Proposal reviewed | SHO Approves → Publish | State PUBLISHED; immutable snapshot hash stored; dashboard updated |

### 4.3 SP / DySP / DCRB — District Oversight
| AC | Given | When | Then |
|---|---|---|---|
| SP‑1 | All stations | SP opens District Dashboard | Station × rank grid: sanctioned/actual/vacant/available/deployed; shortage rank-ordered |
| SP‑2 | Bandobast event needing N PC + M HC, window T | SP runs Safe-Harvest | Per-station draw list <20 ms; no station below Survival Skeleton (SHO+Sentry+ERSS) in any block of T±transit; unmet quota explained |
| SP‑3 | Override history 30 d | DySP opens Forensic Radar | Per-officer directional burden Δ, station Gini, vague-reason clusters, flagged SHO/officer pairs; advisory only (no blocking) |
| SP‑4 | Any period | DCRB exports any of 8 reports | PDF + CSV, station/rank filters, generated-by + hash footer |
| SP‑5 | Audit log | DCRB runs chain verify | Returns OK or first broken row id |
| SP‑6 | DySP scope = sub-division | DySP logs in | Sees only stations in sub-division (row-level scope) |

### 4.4 ASI/HC/PC/WPC — Personnel
| AC | Given | When | Then |
|---|---|---|---|
| PER‑1 | Published roster | Officer logs in | Sees own duties (7 d), location, timing, partner (for paired beats) |
| PER‑2 | Duty changed post-publish | Change committed | In-app SSE notification within 5 s; reminder T‑2 h before duty |
| PER‑3 | Officer | Applies CL/EL/C‑OFF | Balance checked; request routed to SHO; status PENDING |
| PER‑4 | Officer | Opens "My Load" | 28‑d strain units, nights count, C‑OFF credits, station median |
| PER‑5 | Officer | Tries to view another officer's profile/PII | 403; access attempt audited |

## 5. Functional Requirements
### 5.1 PS 1 Baseline (§4.1–4.9)
| ID | PS 1 | Requirement |
|---|---|---|
| FR‑01 | 4.1 | Personnel profile CRUD: name, rank, belt no./official ID, posting station, DOJ, service details, gender, cadre |
| FR‑02 | 4.1 | Rank-wise strength PI/PSI/ASI/HC/PC: sanctioned, actual, vacant (derived) |
| FR‑03 | 4.1 | Service events: transfer, promotion, deputation, training, OOD (effective-dated) |
| FR‑04 | 4.1 | RBAC with station / sub-division / district scope |
| FR‑05 | 4.1 | Skills (CCTNS, Driver, Crime, SW, SB, Computer) + continuity pins |
| FR‑06 | 4.1 | Auxiliary HG/WHG pool, excluded from sanctioned/actual |
| FR‑07 | 4.2 | Dashboard: sanctioned, actual, available, deployed |
| FR‑08 | 4.2 | Station-wise and rank-wise availability |
| FR‑09 | 4.2 | Track deployment by category: Station, Beat/Patrol, Court, Traffic, Investigation, Training/Programmes, Spl/Emergency |
| FR‑10 | 4.2 | Shortage identification per station/rank/block |
| FR‑11 | 4.2 | Bilingual ಬಲಾಬಲ station board (p.6 mirror) |
| FR‑12 | 4.3 | Generate daily/weekly/monthly rosters |
| FR‑13 | 4.3 | Allocate by rank, availability, eligibility, experience, operational requirement |
| FR‑14 | 4.3 | Respect leave, W/OFF, training, previous duties, workload |
| FR‑15 | 4.3 | Rank-appropriate deployment per duty template |
| FR‑16 | 4.3 | Anti-repetition + workload caps |
| FR‑17 | 4.3 | Station-defined duty requirements + rules via `station.rule_config_json` |
| FR‑18 | 4.4 | Explain JSON per assignment (availability, rank/eligibility, history, W/OFF/leave, training, priority) |
| FR‑19 | 4.4 | Runner-up counterfactuals (top‑2, per-term Δ) |
| FR‑20 | 4.4 | Unfilled slot root-cause funnel (gate-by-gate drop) + suggestions |
| FR‑21 | 4.5 | Digital leave apply/approve |
| FR‑22 | 4.5 | Leave history + balance |
| FR‑23 | 4.5 | W/OFF + C‑OFF tracking |
| FR‑24 | 4.5 | Attendance / roll-call / duty reporting status |
| FR‑25 | 4.5 | Auto availability update on approval |
| FR‑26 | 4.5 | Shortage alert when leave approval creates gap |
| FR‑27 | 4.6 | Authorized roster modification |
| FR‑28 | 4.6 | Replacement suggestion (ranked eligible list) |
| FR‑29 | 4.6 | Mandatory reason (code + text) for every manual change |
| FR‑30 | 4.6 | Approval workflow DRAFT→PROPOSED→APPROVED→PUBLISHED |
| FR‑31 | 4.6 | Notify affected personnel |
| FR‑32 | 4.6 | Full modification history (versioned) |
| FR‑33 | 4.7 | District dashboard |
| FR‑34 | 4.7 | Cross-station + rank comparison |
| FR‑35 | 4.7 | Shortage station ranking |
| FR‑36 | 4.7 | Allocation pattern + workload distribution monitoring |
| FR‑37 | 4.7 | Admin planning reports |
| FR‑38 | 4.8 | Notify new duties / changes |
| FR‑39 | 4.8 | Reminders for upcoming duties |
| FR‑40 | 4.8 | Alerts for unfilled duties / shortages |
| FR‑41 | 4.8 | Pending-approval notices to approvers |
| FR‑42 | 4.8 | Central duty-communication feed (station broadcast) |
| FR‑43 | 4.9 | 8 reports, PDF + CSV: R1 strength · R2 rosters D/W/M · R3 duty history · R4 leave & attendance · R5 workload · R6 repeated assignments · R7 shortages & unfilled · R8 manual changes & reasons |

### 5.2 Signature Differentiators
| ID | Diff | Requirement |
|---|---|---|
| FR‑50 | D1 | Custody-chain relief graph for `CRITICAL_HANDOVER` posts (SHO, Sentry, ERSS‑112); handover edges outgoing→reliever |
| FR‑51 | D1 | 2-hop domino solver: reserve → 1-hop swap → 2-hop augmenting path; min disruption cost; atomic commit |
| FR‑52 | D2 | Conservation twin: DB-enforced one-bucket-per-officer-per-block; drift banner; publish blocked on Δ≠0 |
| FR‑53 | D2 | Continuity anchor shield: pinned posts never rotated; skill-matched understudy only when anchor unavailable |
| FR‑54 | D3 | Directional override burden Δ (SU added vs removed) per officer + per overrider |
| FR‑55 | D3 | Station Equity Gini on 28‑d SU |
| FR‑56 | D3 | pgvector clustering of override reasons; vague/rubber-stamp + beneficiary-concentration flags (advisory) |
| FR‑57 | D4 | 72‑h Leave Pre-Flight shockwave (<20 ms): detect delayed post-night/due-from-night cliffs |
| FR‑58 | D4 | District Safe-Harvest bandobast planner with Survival Skeleton hard lock |
| FR‑59 | D5 | Circadian strain ledger (weighted SU, exponential decay) + transit recovery buffer after out-station SPL/Training |
| FR‑60 | D5 | Auto C‑OFF escrow: W/OFF cancellation mints priority C‑OFF credit atomically |
| FR‑61 | D5 | Statutory pairing physics: Night Beat = 1 PC/HC + 1 HG (never 2 HG, never solo); WPC/WHC/WASI for Akka Pade/women posts; Sunday/2nd‑Sat court scaling |

## 6. Non-Functional Requirements
| ID | Requirement | Target / Verification |
|---|---|---|
| NFR‑01 | RBAC + row-level station scope | 9 roles; deny-by-default; pytest matrix role×endpoint |
| NFR‑02 | TLS in transit | TLS 1.3 at nginx; HSTS |
| NFR‑03 | Encryption at rest | LUKS volume + pgcrypto for PII columns (phone, address); argon2id passwords |
| NFR‑04 | Auditability | Append-only `audit_log`, SHA‑256 hash chain, UPDATE/DELETE revoked + trigger-blocked |
| NFR‑05 | Sovereignty | On-prem/NIC; no external SaaS calls; local embedding model; offline fonts |
| NFR‑06 | Dry-run latency | Shockwave + harvest p95 < 20 ms (60-officer station, 72 h; 4 stations) |
| NFR‑07 | Zero-drift invariant | 0 publish with Δ≠0; property tests (Hypothesis) on engine output |
| NFR‑08 | Determinism | Same snapshot + config + engine_version ⇒ identical proposal hash |
| NFR‑09 | Engine purity | `engine/` imports no DB/HTTP libs (import-linter CI contract) |
| NFR‑10 | Bilingual | kn/en toggle; Noto Sans Kannada in UI + PDF |
| NFR‑11 | Roster generation | Weekly station roster < 2 s |
| NFR‑12 | Integration-ready | Versioned OpenAPI `/api/v1`; CSV import/export |
| NFR‑13 | Concurrency safety | Optimistic `roster.version` CAS + `SELECT … FOR UPDATE` on commit |
| NFR‑14 | Backup | Nightly `pg_dump` + WAL archive; RPO 15 min |
| NFR‑15 | Data | Synthetic data only in prototype |

## 7. Success Metrics
| Metric | Baseline (manual) | Target |
|---|---|---|
| Weekly roster prep time / station | ~90 min | < 5 min incl. review |
| Assignments with explain JSON | 0 % | 100 % |
| Unfilled slots with root cause | 0 % | 100 % |
| Board drift at publish | unknown (D1–D4 seen on p.6) | 0 |
| Station SU Gini (28 d) | n/a | ≤ 0.15 |
| Max consecutive nights / officer | unbounded | ≤ `cfg.max_consecutive_nights` |
| Overrides with reason code | ~0 % | 100 % |
| Dry-run p95 | n/a | < 20 ms |
| Leave-induced next-72 h critical gaps | unknown | 0 unflagged |
