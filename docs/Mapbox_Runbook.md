# Mapbox and incident response

## Local setup

Use the existing Duty-Forge backend and frontend setup. Restart both after updating the repository. Fresh SQLite demos get four synthetic station points. On startup, development SQLite databases with a matching Shivamogga seed audit entry receive synthetic points for matching stations with all location fields empty, even after a prior schema upgrade. Existing coordinates are preserved. Never reset an existing database to enable maps.

For a database already managed by Alembic, back up first, set DATABASE_URL, then run `python -m alembic upgrade head` from backend using the project environment. Revision 003 adds the station columns and incident tables. Do not run Alembic against an unversioned create_all database without reconciling its schema.

1. Copy frontend/.env.example to frontend/.env.local if the local file does not exist.
2. Set VITE_MAPBOX_ACCESS_TOKEN to a public pk. token restricted to the frontend origins. Never use an sk. token. Restart Vite or rebuild after changes.
3. Sign in with the live seeded backend as sp. Open **District → Map & emergencies**. Offline demo authentication supports read-only fixtures.
4. Select Vinobanagar. Check 49 sanctioned, 47 actual and 2 vacant. Verify that the grid link highlights the same station. Sign in as dysp to verify three visible stations.

The map loads Mapbox GL JS 3.25.0 and its stylesheet from api.mapbox.com on demand. The station and incident overlays are local GeoJSON. Basemap traffic can disclose the viewport. Review external service approval and token restrictions before using operational locations. Set VITE_DISTRICT_MAP=false to disable map loading and keep the list.

## Synthetic drill

Use independent browser profiles for sp, sho and pc1074. Use the existing demo credentials from the repository. The only seeded PERSONNEL login is pc1074 at Vinobanagar. An officer without a linked active responder login cannot acknowledge a dispatch.

1. As sp, select Vinobanagar, choose **New incident**, enter a synthetic location or click a pin, enter a description and submit. Select the queue entry. Record the incident ID.
2. Choose **Any skill** and an available window. Select **Find responders**, review conflicts and assign PC 1074. If no candidate is eligible, escalate to SP. The first release supports one responder per incident. Reservations cover the selected time window and stop blocking new duties on closure. Supervisors must monitor responses that exceed that window.
3. As pc1074, check My Duty and mark the alert read. The incident remains Assigned. Select **Acknowledge**, then **Start response**. Responder screens reconcile on a 30-second polling interval or manual refresh. Operator screens also use authenticated SSE.
4. As sho in Station or sp in District, enter a resolution note and choose **Resolve**. Verify the active count decreases. Include closed incidents to review the history. Check the same responder's availability on another synthetic incident.
5. Block tiles and repeat using a text location. Test a disconnected screen, an excluded subdivision and two competing reservations. Record the incident ID, assignment ID, notification timestamps and any defects. Keep tokens and sensitive notes out of screenshots.

## Controls and verification

- Backend INCIDENT_INTAKE=false blocks new incidents and assignments. Set VITE_INCIDENT_INTAKE=false separately to hide those controls. Existing responses can still be closed.
- INCIDENT_REMINDER_CRITICAL, INCIDENT_REMINDER_HIGH and INCIDENT_REMINDER_NORMAL configure seconds between overdue SHO notifications. The default is 300 seconds. Acknowledging or closing stops reminders. Notifications are in-app only.
- The incident record stores the reservation and assignment ID. The shared dispatch service checks live duties, status periods, approved leave, skill and competing emergency reservations. It is the integration point for a future standalone F07 service.
- Run `python -m pytest backend/tests -q` from the repository root. Run `npm run typecheck` and `npm run build` in frontend. Before operational rollout verify real tile rendering, PostgreSQL concurrency, bilingual copy and the multi-profile drill.
