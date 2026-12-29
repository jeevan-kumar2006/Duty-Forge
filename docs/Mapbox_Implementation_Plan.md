# Duty-Forge | Mapbox and emergency response

**Person 1 · F01 and F02 · P0 · Proposed implementation**
Based on DutyForge_01_Map_and_Emergency.pdf and the current Duty-Forge working tree.

The first milestone is a read-only map that agrees with the district grid. The release milestone is a joint drill where one synthetic incident can be created, assigned, acknowledged and closed even if the basemap fails.

## 1. Architecture and ownership

Use **Mapbox GL JS** directly in the existing Vite, React and TypeScript frontend. FastAPI and SQLAlchemy own station scope, incident state and all writes. Keep the existing SQLite development and PostgreSQL deployment paths. Four station points and optional incident pins need neither an additional spatial database nor a hosted dataset.

| Owner | Deliverable | Contract to settle before integration |
| --- | --- | --- |
| Person 1 · F01/F02 | Station coordinates, map, accessible list, queue, incident API, history and shared drill | Own incident ID, transitions, authorization and version checks |
| Person 2 · F06/F07 | Role entry points, eligibility, assignment and release | Provide scoped candidates, conflict codes and a reservation service that joins the caller's database transaction |
| Person 3 · F04/F08 | Notifications, reminders and live updates | Agree on event IDs, authorized recipients, retry handling and reconnect behavior |

Start with synthetic fixtures for both handoffs. Disable real assignment until F07 can enforce conflicts. Require the actual notification path for drill sign-off.

### Access decisions for team review

| Role | Proposed access |
| --- | --- |
| SP | District map, queue, intake, assignment, closure and cancellation |
| DySP | Same actions within the assigned subdivision only |
| SHO | Station queue and intake, assign and close within own station if approved |
| Assigned responder | Only own assignment details, acknowledge and mark responding |
| DCRB | Proposed read-only station summaries, pending approval. Exclude incident details |
| SYSADMIN and other roles | Preserve existing dashboard permissions. Grant no new operational permissions by default |

Treat this matrix as a proposal. Confirm delegated roles, cancellation authority and escalation recipients before enabling writes. Gate the new fields in the API as well as the tabs. The current district endpoint already admits DCRB and SYSADMIN. Reusing its role check alone would expose new data to both.

Reuse allowed_station_ids and assert_station_scope in backend/app/core/rbac.py. Verify the DySP principal resolves to its three stations, since a district grant currently yields unrestricted scope. Apply scope before aggregation, filtering, pagination and event delivery. Check assignment ownership separately for responders. Return a generic 404 for inaccessible records and 403 for prohibited actions. Clear cached data and subscriptions when the user or scope changes.

## 2. F01 · Deliver a map that matches the grid

### A. Add station locations and migrate safely

1. Extend Station in backend/app/models/static.py with nullable latitude, longitude and location_source. Allow either all three absent or a complete valid point with a source such as synthetic or verified. Enforce paired fields and ranges at the database and request boundaries.
2. Reject non-finite values, latitude outside ±90 and longitude outside ±180. Two swapped Shivamogga values can both pass global ranges. Check against a reviewed district envelope during station import and flag a likely swap for correction. Never silently flip coordinates. Keep the jurisdiction check configurable for another district.
3. Add an Alembic revision after 002_dynamic_roster_triggers_views. Existing rows start unmapped. Test both a fresh install and an upgrade of a populated copy. Startup create_all alone cannot alter existing station rows. For unversioned development databases, compare the schema with the migration baseline before adopting it. Back up before migration.
4. Add synthetic points for Doddapete, Kote and Tunga Nagar in seed/stations.yaml and Vinobanagar in its separate seed/vinobanagar_p6.yaml fixture. Load both paths in seed/generator.py by station code. Mirror the fixtures in frontend/src/api/demoData.ts. Show “Synthetic locations” in demo mode. Do not backfill operational records with demo points.

### B. Keep one district data contract

Extend backend/app/api/v1/district_forensics.py and the existing getDistrictDashboard adapter in frontend/src/api/client.ts. The raw response is an object with a stations array. The adapter already returns a normalized array to DistrictWorkspace.tsx. Update frontend/src/types/api.ts and preserve both shapes.

| API field | Presentation and rule |
| --- | --- |
| station_id, subdivision_id, subdivision_name, name_en, name_kn | Stable selection key, filter and localized label |
| sanctioned_total, actual_total, vacant_total | Use existing sanctioned, actual and vacant aliases. Shortage means vacant_total > 0. Label negative values as surplus |
| unfilled_slots | Display as unfilled duties, separately from vacant posts. The current query spans rosters, so avoid a “today” label |
| open_drifts | Show a separate drift indicator |
| deployed_total | Show N/A when absent. Never infer deployment from headcount or available_total |
| latitude, longitude, location_source | Build a point only for complete locations. Otherwise retain the row with “Location unavailable” |
| open_incident_count | Add after F02 using one scoped grouped query for nonterminal incidents. Hide the filter until counts are available and permitted |

Do not maintain a second staffing calculation. Share the normalized station array between grid and map. Apply subdivision, shortage and active-incident filters together. Show a count such as “3 mapped · 1 without coordinates” and an explicit reset action. Empty scope and no filter matches need distinct messages.

### C. Integrate Mapbox

1. In frontend run `npm install mapbox-gl`. Commit the lockfile with the eventual implementation. Add an empty VITE_MAPBOX_ACCESS_TOKEN example and set a dedicated public token in frontend/.env.local and deployment configuration. Restrict production and development tokens to their respective origins. Never put a secret token in Vite.
2. Add a Map tab alongside Grid in frontend/src/workspaces/district/DistrictWorkspace.tsx. Keep filters, selectedStationId, selectedIncidentId and saved camera state above the tab. Load DistrictMap.tsx lazily and import mapbox-gl/dist/mapbox-gl.css with it. Give its container a defined height.
3. In a mount effect create one map per mounted container, keep it in a ref, and remove listeners, observers and the map on unmount. Use a light street style, visible attribution, zoom controls and a “Fit stations” button. Resize after drawer or tab changes. Verify the React development remount path.
4. On style load register local GeoJSON sources for stations and active incidents. Convert named coordinates to **[longitude, latitude]** once. Give each feature its stable ID and only minimal visual properties. Use circles and vacancy labels for stations, a distinct warning symbol for incidents and an outline for selection. Include a text legend. Keep overlapping incidents reachable through the station queue.
5. Fit authorized points once with padding for the panel. For one point center at a capped zoom. For none show the list and an empty state. Preserve the camera on refresh. Update sources with setData and restore selection by ID. Do not recreate the map on every React render.
6. Keep StationList.tsx outside the map failure boundary. Selecting a row or marker opens the same StationSummary.tsx with staffing, unfilled duties, drifts, active incidents, “View station” and permitted “Create incident” actions. Open the corresponding grid record by station ID. Return focus to the invoking control on close.
7. On narrow screens stack the list below the map and use a bottom sheet. Provide English and Kannada labels, keyboard controls, visible focus and textual status. Missing token, unsupported WebGL, failed style or blocked tiles must leave list, queue and text intake usable. Separate map failure from API failure. Show last successful data sync and retry.

**Privacy boundary.** Keep operational overlays in browser memory. Do not upload datasets, officer identities, notes or incident addresses to Mapbox. Basemap requests can reveal the viewed area. Review network traffic, telemetry and deployment policy before using real locations. Retain list-only mode where external tiles are prohibited. Exclude geocoding, routing and live officer tracking from P0.

## 3. F02 · Build the incident workflow

### A. Persistence and API

Add a second migration, incident models, request schemas, services/incidents.py and api/v1/incidents.py under the backend application. Register the router in backend/app/main.py under the configured prefix. Use UTC server timestamps and localized display times.

| Record | Required data and constraints |
| --- | --- |
| Incident | UUID, station FK, category, priority, description, location text and/or complete coordinate pair, reporter from session, owner, status, created/updated times, version starting at 1, closure actor/time and note or cancellation reason |
| Request receipt | Unique actor, operation and client request ID, payload fingerprint and resulting record reference. Reuse with a changed payload returns 409 |
| Response assignment | Link incident to F07 assignment ID, responder, skill needs, start/end, assigned time, acknowledgment, responding time and release time. F07 owns availability |
| Incident history | Append actor, action, old/new status, version, timestamp and event ID. Link to existing audit log. Restrict sensitive reason text to authorized history |
| Event outbox | Unique event ID, incident ID, station ID, version, type, occurrence time and delivery metadata. Use the shared F08 table if available |

Index station/status/priority/created time for the queue and incident/version for history. Validate category and priority against agreed choices, trim required text and reject empty locations. A text-only incident belongs in the station count and queue. Never place a fabricated point at the station.

| Proposed route under /api/v1 | Behavior |
| --- | --- |
| POST /incidents | Create with client_request_id. Return 201 and stable ID. A matching retry returns the existing result |
| GET /incidents | Scoped filters for station, status and priority, sorted by priority then oldest first, with cursor pagination |
| GET /incidents/{id} and /history subroute | Current authorized detail, available actions and ordered history |
| GET /incidents/{id}/candidates | Ask F07 for station, time window and required skills. Return eligibility and permitted conflict explanations |
| POST /incidents/{id}/assign | Accept responder ID, window, skills, expected_version and request ID. Return updated incident and F07 assignment ID |
| POST /incidents/{id}/transitions | Accept action, expected_version, request ID and required reason or note. Derive actor and time on server |

Use 422 for invalid fields and 409 for stale versions, conflicting reservations or invalid state changes. On conflict preserve the operator's inputs, reload the incident and candidates and request a fresh selection. Never silently retry a different assignment.

### B. Operator experience and state rules

Create a shared IncidentQueue, IncidentForm and IncidentDetail under frontend/src/features/incidents. Mount the queue in the district workspace and expose scoped views in StationWorkspace.tsx and MyDutyWorkspace.tsx. Keep priority, age, station, owner and last change visible. Show “Unassigned” until claimed. Selecting a pin opens the matching queue entry. “Show on map” selects the incident point or opens the station summary with the text location if no point exists.

Prefill the selected station, allow a map click or text entry, and review category, priority, description and location before submission. Generate a request ID once per submission and reuse it after a timeout. Never report success from a demo fallback when a live API write fails.

| From | Action and actor | Result |
| --- | --- | --- |
| New | Authorized operator submits | Open, one history entry and one intake event |
| Open | Supervisor reserves eligible responder through F07 | Assigned, responder alert and acknowledgment deadline |
| Assigned | Assigned responder explicitly acknowledges | Acknowledged, stop reminders |
| Acknowledged | Same responder starts response | Responding, record start time |
| Responding | Authorized supervisor supplies resolution note | Resolved, record closing actor and release reservation |
| Any active state | Authorized supervisor supplies cancellation reason | Cancelled, stop reminders and release any reservation |

Propose one active responder per incident for the first drill. Confirm multi-responder requirements before finalizing the schema. If no candidate is eligible, keep the incident Open, show conflict reasons and send a deduplicated supervisor escalation. A notification read receipt never changes incident state.

### C. Make concurrent actions safe

1. In a single database transaction check scope and request receipt, then conditionally update the incident using ID, expected version and allowed current status. Require one changed row. All downstream failures must roll back this change.
2. Have Person 2 serialize reservations per responder, recheck skills, leave, roster duties and overlapping reservations inside that transaction, then reserve the half-open interval [start, end). Use a shared responder lock on PostgreSQL and serialized writes on SQLite. All competing F07 writers must follow the same rule. Test two different incidents competing for one person.
3. Save assignment link, history, audit, receipt and outbox together. Commit once. On closure, release through F07 in the same transaction. Preserve completed assignment history. If the commit fails, emit no success event.
4. Person 3 delivers committed events with retries. Deduplicate notifications by event ID, recipient and channel. Configure acknowledgment intervals by priority. Recheck assignment, deadline and state before every reminder. Stop after acknowledgment, resolution or cancellation.

## 4. Live updates and recovery

Extend the existing backend/app/core/sse.py hub, topic allowlist in reports_notify_audit.py and frontend/src/hooks/useSSE.ts. Agree on station.changed and incident.changed alongside existing shortage, drift and assignment.changed topics.

- Send only event_id, type, station_id, incident_id when permitted, version and occurred_at. Enforce role and recipient restrictions in addition to station filters. Station-wide access alone must not expose unrelated incidents to responders.
- Verify authenticated stream delivery with Person 3. The current hook places the token in the URL. Prefer an authenticated fetch stream with an authorization header, and keep credentials out of URLs, screenshots and logs.
- Treat events as refresh signals. Coalesce updates by station ID, refetch the scoped dashboard for the four-station dataset and update affected features. Refresh the selected detail and queue when needed. Ignore duplicate event IDs and older incident versions.
- On reconnect, subscribe and reconcile against fresh scoped snapshots. Ignore stale responses from earlier requests. If streaming fails, poll while the tab is visible at a proposed 30-second interval. Show stale status and sync time. Do not queue offline dispatch writes.

## 5. Suggested delivery sequence

Indicative engineering days for Person 1 with parallel teammate work. Re-estimate after the assignment and notification contracts are agreed.

| Days | Work | Exit check |
| --- | --- | --- |
| 1 | Confirm access, transitions, tokens, F07/F08 payloads and synthetic test fixtures | All owners can work from the same examples |
| 2–3 | Location migration, seed, scoped dashboard and typed adapter | Grid parity and coordinate tests pass |
| 4–5 | Mapbox, list, station summary, filters and failure handling | F01 usable with tiles blocked |
| 6–7 | Incident schema, idempotent intake, queue, pin and history | Duplicate submission produces one incident |
| 8–9 | Assignment, conflict recovery, acknowledgment, closure and audit | Concurrent reservation and rollback tests pass |
| 10–11 | Alerts, escalation, SSE, reconnect and role-specific screens | Read and acknowledgment timestamps remain independent |
| 12 | Joint drill, defect review and release decision | All owners sign off on one incident ID |

## 6. Verification and release

Add backend tests alongside backend/tests/test_seed_and_board.py and test_sse.py. Run the relevant pytest suite on disposable databases, including PostgreSQL concurrency tests. Run npm run typecheck and npm run build in frontend. The current package has no browser test script. Start with the manual drill and automate it with Playwright when available.

| Scenario | Required evidence |
| --- | --- |
| Scope | SP sees four seeded stations, DySP three. Wrong-subdivision navigation, direct API, totals and stream reveal no restricted details |
| Staffing | Vinobanagar shows 49 sanctioned, 47 actual and 2 vacant in grid, marker summary and list. Missing deployment shows N/A |
| Location failure | Reject reversed and partial pairs on write. Clear a test location completely, block tiles and verify all authorized rows and text intake remain usable |
| Retry and rollback | Repeat the same request concurrently and after a simulated timeout. One ID and initial alert. Force a failed assignment and verify no reservation, history change or alert survives |
| Contention | Two supervisors compete for one responder. One succeeds, one receives 409. Test stale versions, overlapping duty, no candidates and adjacent windows |
| Accountability | Reject skipped transitions, missing cancellation reason and blank closure note. Verify reminder stops after acknowledgment and terminal states reject edits |
| Recovery | Disconnect and reconnect during a change. Queue, marker, audit and responder availability converge without duplicate notifications or lost selection |

### Joint emergency drill

1. Prepare a disposable seed, separate SP, DySP, SHO and responder profiles, one in-scope and one excluded station, one eligible person and one conflicting duty. Capture baseline totals.
2. SP filters to Vinobanagar, creates a synthetic incident and opens it from the pin. Record the incident ID for every subsequent artifact.
3. Person 2 demonstrates the conflict, assigns the eligible responder and records the assignment ID. Person 3 confirms one assignment alert. Mark it read, wait, then acknowledge separately.
4. Disconnect the responder, change state from a permitted session, reconnect and verify reconciliation. Test denied access from the other subdivision. Resolve with a note and verify release, restored active counts and history.
5. Person 1 supplies the map screenshot, history and defect owners. Person 2 supplies anonymized scope and reservation results. Person 3 reconciles events and receipts. Record reviewer, date, incident ID, assignment ID, test references and all three decisions before P1 work.

Release behind independent map and incident-write flags. Deploy additive migrations and API support first, then enable the read-only map. Enable writes only after the integrated drill. For rollback disable new intake and assignment while preserving active incident handling, history and pending alert delivery. Turning off Mapbox must leave the list available.

### Mapbox references

- [React integration](https://docs.mapbox.com/help/tutorials/use-mapbox-gl-js-with-react/)
- [Updating GeoJSON with setData](https://docs.mapbox.com/mapbox-gl-js/example/live-update-feature/)
- [Public token management and URL restrictions](https://docs.mapbox.com/accounts/guides/tokens/)
