# Stage 24 — Real authentication, organization and authorization

Incremental upgrade **after Stage 23**. The ZIP is split into two independent parts: `backend/` and `frontend/`. Copy the contents of each into your actual backend and Next.js source directory respectively. They do not need to be in the same parent directory or container. No existing frontend source is overwritten, and the simulation remains independently usable.

## Scope and implementation boundary

Real Django accounts and the organization/permission APIs now work end-to-end. The real client adapter is implemented in the new frontend file `app/lib/org/djangoOrgClient.mjs`. The included isolated test UI uses that adapter through real HTTP; it is not the normal production sidebar/login page.

**Intentional staging adjustment:** the roadmap nominated swapping auth/org in the existing UI in Stage 24. Mixing real UUIDs and authenticated Django sessions with the existing localStorage/IndexedDB spreadsheet, tables and permissions would create two sources of truth and risk displaying/mutating the wrong data. Therefore, the real adapter is tested separately instead of swapping the normal app shell yet. The ordinary frontend still uses the Stage 22.1 simulation (including its original login). We will switch the app's auth/data boundaries as the real data adapters become available in Stages 25–27. Never use a simulation actor as proof of Django access.

No customer data migration, table/column creation API, row/import/export command, reservation/lock command or WebSocket subscription is enabled. Existing table schemas, if any in PostgreSQL, can be read as a scoped catalog and agent permissions configured. At a fresh install this catalog is empty; the automated tests create synthetic schemas to verify permission behavior.

## A. Update the backend (Windows/PowerShell)

1. Keep a backup of source and the existing dev database. Copy the patch's **backend contents** into your Stage 23 backend folder. Preserve the existing `.env` and PostgreSQL volume. There is no need to delete volumes or install a new PostgreSQL server.
2. In the backend folder, with Docker Desktop running:

    docker compose stop backend
    docker compose up -d db redis
    docker compose build backend
    docker compose run --rm backend python manage.py migrate --noinput
    docker compose up -d backend
    docker compose ps

Only new migration `operations.0003_loginratebucket` is applied to an already-migrated Stage 23 database. No original migration was edited. Verify:

    docker compose run --rm backend python manage.py showmigrations operations
    docker compose run --rm backend python manage.py check
    docker compose run --rm backend python manage.py makemigrations --check --dry-run
    docker compose run --rm backend python manage.py test operations.tests --noinput -v 2

Expected: 51 passing tests (23 Stage 23 tests and 28 Stage 24 tests). The test runner creates/destroys a separate test DB; keep this a disposable development environment.

Health endpoints:
- http://127.0.0.1:8000/api/v1/health/ → stage 24, ok
- http://127.0.0.1:8000/api/v1/ready/ → database ready, schema stage24
- http://127.0.0.1:8000/api/v1/auth/bootstrap/status/ → needsFirstRun and method management-command.
- http://127.0.0.1:8000/api/v1/auth/me/ → initially HTTP 401 (not signed in).

If you configured a different host port in Stage 23, use that port instead.

## B. Create the first real director

If the status endpoint returns needsFirstRun=true, run the following interactive command in the backend folder:

    docker compose exec backend python manage.py bootstrap_director --username director --display-name "Director"

Enter your chosen password twice. Password is hidden in a terminal and must pass Django validation. Use a unique strong password of at least 12 characters even in dev. There is no public first-run registration or preinstalled password. If a director already exists, use that account; the command refuses to create another. Subsequent directors are created by a signed-in director using the users API.

## C. Real frontend API test (separate folder)

Copy the patch's **frontend contents** into your separate existing Next.js frontend folder. They add four new files only. Open another PowerShell in that frontend folder:

    node stage24-smoke/server.mjs

Open http://127.0.0.1:3001/ in a browser. This independent local server serves the lightweight test UI + shared adapter and forwards only /api/v1 requests to Django on 127.0.0.1:8000, preserving browser Host, Origin, CSRF and cookies. No npm install is required beyond Node.js you already use for Next. It runs only on loopback and is not a production server.

If backend host port is 8001:

    $env:STAGE24_BACKEND_PORT = "8001"
    node stage24-smoke/server.mjs

You can run your normal Next.js frontend separately as before, e.g. on localhost:3000. Do not change `orgClient.js` or `session.js` to point at Django while simulated rows are still active. Stop the smoke server with Ctrl+C. Its real Django session is cookie-based; sign out explicitly when done.

## D. Manual acceptance (use test names, not production data)

Use the sign-in form and API command section. The route field is relative to /api/v1/. Click Send request. Responses display server outcomes, including IDs. Copy the returned IDs into subsequent URLs or JSON bodies.

1. Sign in with your real director username/password (unlike simulated accounts, verified against PostgreSQL). Check refresh: identity remains. Wrong passwords return generic 401. Unknown or deleted users cannot sign in. Sign out; Check session returns 401.
2. As director, use POST `branches/` with `{"name":"Test Cairo"}`; create another branch, e.g. Test Alexandria. Use POST `teams/` with `{"name":"Test Sales","branchId":"<actual branch ID>"}`. Create a team in the second branch too. GET branches/ and teams/ show both.
3. Create branch admin: POST `users/` with `{"role":"branchAdmin","branchId":"<branch ID>","username":"test.ba","displayName":"Test Branch Admin","password":"<strong test password>"}`. Create team admin and agent in Test Sales by using role teamAdmin or agent and teamId instead of branchId. Create an agent in the other team too. All user IDs come from the real server; never send actorId.
4. Sign out, sign in as the branch admin. GET `teams/` and `users/` must only return the authorized branch. Attempt PATCH `teams/<other team ID>/` with `{"name":"Not allowed"}` → 404. Attempt POST `branches/` → 403. Branch admin cannot create or manage same-rank branch admins or directors.
5. Sign in as team admin. GET users/ returns the team's staff. POST teams/ → 403; creating a peer teamAdmin or moving an agent to the other team is denied. Sign in as an agent; GET users/ and audit/ → 403. GET teams/ returns only their team; GET `teams/<own team ID>/agents/` returns its eligible agents and super agents.
6. Sign in as director. PATCH `users/<team admin ID>/historical-access/` with `{"view":true,"export":false}`. Observe the team admin's `historicalAccess` in their response to auth/me/ after they sign in. Grant both, then revoke both. `{"view":false,"export":true}` → 400. A team admin cannot grant these capabilities. The data/export endpoints themselves come next stage.
7. As director, attempt POST `teams/<team containing users>/delete/` with `{}` → 409. POST `users/<agent ID>/delete/` → success. Trying a new user with that same username (any casing) → conflict. Restore with `users/<agent ID>/restore/`, then the user must sign in anew. Branch/team deletion is blocked when dependent active users or retained data exist.
8. As a scoped admin, reset a subordinate user's password: POST `users/<agent ID>/password/` with `{"password":"<new strong password>","currentPassword":"<acting admin's own password>"}`. Existing agent sessions no longer work. Agent self-reset denied. Director self-reset also revokes the current session.
9. Permission catalog: GET `teams/<own team ID>/column-permissions/` as admin shows revision, agent list, current tables and explicit settings. Cross-team catalog requests denied. As agent, the admin permission endpoint is forbidden. Because Stage 25 creates tables, a fresh database has no column entries. The automated suite verifies hidden/read/edit, override, reset, apply-all confirmation, stale revision, read-only clamp, whole-table hiding and cross-team prevention using synthetic tables.
10. GET audit/ as director or scoped admin. Entries are restricted to the role's scope; passwords, tokens, hashes, raw customer values and unfiltered audit details never appear. Verify existing simulated frontend still runs independently.

## E. Design choices and restrictions

- Existing five-role hierarchy retained (director can manage other directors; otherwise strictly lower rank and in scope). Director alone can modify their own profile/password, never self-demote/delete. All mutations use a fresh session actor and serialize short org operations under the singleton DB lock; no trusted local actor state.
- Django database sessions + a server-bound WorkSession with digest, fixed 12-hour expiry, secure HttpOnly cookies outside development, CSRF even for anonymous login. Production HTTPS and explicit trusted reverse proxy configuration remain deployment work. Logout, password reset, role/team movement and deletion revoke relevant sessions; restoration does not revive an old session. Historical permissions are read fresh on each request.
- Password validators retain six-character frontend minimum in DEBUG mode, plus common/numeric/similarity checks; non-debug minimum is 12. Resets require current acting admin password; no self-service agent password reset (existing rule). No plaintext password or raw session token in audit.
- PostgreSQL-backed rate counters apply 10 attempts per normalized username and 60 per direct IP per 15 minutes (shared across workers); bootstrap status separately capped. Account throttling can deny legitimate attempts temporarily; production reverse-proxy source IP and operational policy require review in Stage 28. Counter retention: periodically run `docker compose exec backend python manage.py prune_auth_state` to clean expired counters and Django sessions.
- Column permissions: explicit mode overrides default; default read; only role agent limited. Apply-all requires current access revision plus exact changed-setting count; system columns cannot be editable, and computed metadata alone does not make a hidden table visible. Role or placement changes clear obsolete individual overrides and historical grants. Grants and permission updates support optional stable UUID operationId receipts. Other org commands should refresh after ambiguous transport failure instead of auto-retrying.
- Conservative guard: changing an existing username is blocked if a retained customer cell still uses it as the Agent assignment. The full audited rename cascade needs Stage 25–26 row/version/lease semantics. Fresh accounts can rename normally. No unsafe bulk mutation of row assignments was introduced here.
- The audit endpoint deliberately projects only scoped organization/permission/auth metadata; row history endpoints and production auditing/retention follow later. WorkSession revocation is the groundwork for authenticated WebSockets; no WebSocket subscribers are accepted until Stage 26. Outbox invalidations persist, but Redis delivery has not been enabled yet.
- Docker Compose/Redis container execution, production TLS and browser visual acceptance were not available in this execution environment; actual PostgreSQL, real HTTP and the isolated frontend proxy/adapter were exercised. Run your local acceptance above.

Read `backend/docs/API-CONTRACT-STAGE24.md` for exact payloads. Once accepted, Stage 25 implements persistent tables/columns, imports, filtering/search/pagination, transfers, archive, Trash, history and exports. No real customer records should be loaded until migration and production gates.
