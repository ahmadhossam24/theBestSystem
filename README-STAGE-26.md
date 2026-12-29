# Stage 26 — Authoritative collaboration and live synchronization

Incremental upgrade **after Stage 25**. Copy the contents of `backend/` into your Django backend project and the contents of `frontend/` into your **separate** existing Next.js project. Do not place the frontend inside the backend container. Keep your existing Docker database volume, .env and source backup.

## A. What is now real

- **Start Working / Copy & Work** acquire the underlying customer-row reservation in PostgreSQL first. One active reservation per actor across tables, teams and logins; one owner per row. Different rows with the same phone number can be reserved independently. No automatic Agent assignment.
- **Row-level editing lock**, distinct from reservation. Editing without a reservation is allowed with permission and a valid editing token. A reservation prevents other users/sessions from editing or transferring that same underlying row. A row in dataset and general table uses the same work anchor. A row reserved by you is shaded only for your actor; other users see the named owner and disabled actions.
- **Fencing and recovery:** raw tokens are returned to the owning session only, hashed in the database, and never included in row history, receipts or WebSocket events. Each acquisition/recovery increments the immutable lease generation. An expired or replaced token cannot save. Refreshing in the same authenticated login shows your reservation/edit lock in Your active work; click **Recover** to rotate its token. This explicitly fences the previous tab. Another independent login, even the same account, cannot recover work belonging to the old login.
- **Finish Working / Finish & Next:** editing must finish first. Release the reservation; Next finds the next available row in the current authorized server view and selects it, without reserving or assigning it. No wraparound. A filtered-out anchor gives a clear result rather than guessing.
- **Save and Undo:** cell-only writes, fresh version and schema checks, current permission/membership and lease checks, row/cell history, stable operation ID. Undo creates a new history event only for the actor's own edit whose per-cell mutation stamp has not changed; changes away and back still conflict. An edit to another cell is allowed after fetching the fresh row version.
- **Transfer, bulk and archive guards:** a valid reservation owner can transfer after saving/releasing the edit lock and confirming. Other active work blocks transfer. Batch archive/row archive and bulk changes still block on any affected active work. Own reservation persists across eligible memberships; explicit transfer/Trash that leaves no accessible active membership releases it with an explicit response flag. No silent partial commit.
- **Live changes:** Django ASGI + Channels + Redis + a separate collaboration dispatcher. Business transactions save data/history and durable invalidation events; dispatcher sends only committed neutral invalidations; the UI performs permission-checked reads. Independent browser sessions see reservations, saves, Focus/Prioritize publications and lifecycle changes without manual refresh. Subscription checks current session and team, including after access revocation.
- **Offline / missing events:** HTTP revision checks every 8 seconds, immediate snapshot on reconnect, WebSocket heartbeat and reconnection backoff. Redis is notification transport, not the lock authority. When ordinary connectivity is lost, retain a draft in memory for explicit review/retry, never silently replay or overwrite a newer row. When Redis alone is unavailable, HTTP remains authoritative and the test client displays HTTP fallback.
- **Stable view:** live membership/order changes are deferred during active work; fresh values/lock indicators update in existing authorized rows. Rows losing mandatory eligibility/access are removed immediately on the authorized refresh. Personal View can still be selected while a reservation is held. Explicit Apply new order is available if there is no open draft.

**Important boundary:** Stage 26 introduces a real-browser collaboration acceptance workspace at `/stage26/`. The normal Next.js spreadsheet UI is still the accepted simulation, and the Stage 25 setup/test workspace remains available at `/stage25/`. The new adapter `app/lib/org/djangoCollabClient.mjs` composes the real Stage 24–25 adapters. We have not mixed real authenticated rows with the old browser-local account, row, reservation or view store. Stage 27 is the complete normal-grid integration and migration rehearsal. Existing normal frontend themes/sidebar/clipboard/custom grid are preserved, not overwritten. Use only synthetic records until that gate.

## B. Docker upgrade

In the backend folder, with Docker Desktop running:

```powershell
docker compose stop backend collaboration
docker compose up -d db redis
docker compose build backend collaboration
docker compose run --rm backend python manage.py migrate --noinput
docker compose up -d backend collaboration
docker compose ps
docker compose logs --tail 40 collaboration
```

If `collaboration` did not exist before merging the patch, that is expected; it is a new service. The patched Compose file starts a separate `python manage.py run_collaboration` process using the same code and environment, and Redis remains private to the Docker network. Do **not** run `docker compose down -v`. The build installs the pinned WebSocket protocol dependency; no new database migration is required (Stage 25's 0004 still current).

- http://127.0.0.1:8000/api/v1/health/ → stage 26
- http://127.0.0.1:8000/api/v1/ready/ → ready, schema stage26 (database readiness; not a guarantee that the notification worker is running)
- Collaboration logs should say `Collaboration dispatcher started.` (may be buffered until first flush if not using the supplied Docker image).

Check automated tests:

```powershell
docker compose run --rm backend python manage.py check
docker compose run --rm backend python manage.py makemigrations --check --dry-run
docker compose run --rm backend python manage.py test operations.tests --noinput -v 2
```

Expected: 96 backend tests (76 existing + 20 new).

## C. Separate frontend folder

Copy the frontend patch into your existing Next.js project; no new npm dependency is required. Open that folder in a separate PowerShell window:

```powershell
node --test stage24-smoke/*.test.mjs
node stage24-smoke/server.mjs
```

Expected: 12 Node tests. If your backend host port differs, set `$env:STAGE24_BACKEND_PORT = "8001"` before starting, substituting your actual port. The loopback smoke proxy now forwards both authorized /api/v1/ HTTP and /ws/v1/teams/{UUID}/ WebSocket traffic. Open:

- http://127.0.0.1:3001/ — real authentication, org setup and API console.
- http://127.0.0.1:3001/stage25/ — real data setup, import/export/archive/Trash.
- http://127.0.0.1:3001/stage26/ — live acceptance workspace.

The normal Next.js server can run independently on port 3000. Use the same **exact host** (127.0.0.1 or localhost, not a mixture) for login and the test workspace, because session/origin binding is deliberate.

## D. Manual acceptance — use test data only

Prepare a dataset and general table within a test team through Stage 25. Import at least four synthetic rows; give two rows the same phone number and assign different feedback choices to some. Create two real agents in that team through Stage 24. Grant edit rights on Agent notes, Feedback and Agent for both agents (agents default to read, by approved rules). In the Stage 24 API console:
- GET `teams/{teamId}/column-permissions/` to get the current access revision and column UUIDs for the test table.
- PUT same route with `{"action":"default","tableId":"<dataset id>","entries":{"<Agent notes UUID>":"edit","<Feedback UUID>":"edit","<Agent UUID>":"edit"},"expectedRevision":"<revision>","operationId":"<new UUID>"}`. Use actual UUIDs; repeat for General if needed. Director and superAgent already have edit capability for non-read-only fields.
- Open two **independent browser profiles** (normal and incognito, or two different browsers), sign in as Agent A and Agent B. A third admin profile is useful. Open Stage 26 in each agent's browser.

### 1. Live reservation and editing
1. Select the same team/dataset in both browsers. Wait for **Live**. If it says HTTP fallback, check collaboration service, Redis and the backend logs.
2. Agent A selects Start Working on row #1. Agent B must see Reserved: Agent A without refreshing; B's Start Working/Copy & Work for that row must be disabled. A sees the whole row shaded. Agent column remains unchanged.
3. Try Start Working on a different row by A (UI disables it, direct request must return 423). B can reserve another row even if its phone is the same. Try Copy & Work and clipboard permission failure (the customer stays reserved and manual copy is offered).
4. A double-clicks Agent notes (or focuses that cell and presses Enter), changes it and Saves. B must see Editing: Agent A while the lock is held and the saved value after acknowledgement. A's reservation remains. B should be able to make a correction on an unreserved row without starting work.
5. A clicks Undo my last edit; B sees the previous value. Have B edit that same cell after A finishes; A's Undo must reject rather than overwrite the new value. Try two users editing different rows concurrently.

### 2. Refresh and next customer
6. A reserves a row, refreshes the browser, then select the original table if necessary. Your active work shows the reservation and **Recover**. Click Recover; you have control again. Another tab with the previous token cannot save or renew. A new independent login of the same user sees ownership but cannot recover it from the old login.
7. A clicks Finish & Next: reservation releases and next available row is selected, including on a later page; no automatic reservation or Agent assignment. It skips held rows. At end, it reports no next row. Explicit logout releases the signing-out session's work; closing a tab with no heartbeat allows leases to expire.

### 3. Admin views and lifecycle
8. A reserves a row. From the separate admin profile, publish Focus/Prioritize using Stage 25's API console (see API-CONTRACT-STAGE25.md for payload). Other agents see the changed list/order automatically. A sees pending reorder and can switch Personal View while still reserved. After Finish, the updated order applies. Test hidden/changed predicate fails closed.
9. While A is reserved, transfer the row by A using the Stage 26 destination control after editing is saved; confirm, and verify it remains reserved across eligible dataset/general memberships. Another actor cannot transfer it. Stage 25 batch archive preview must show active work and block commit even if performed by admin; after Finish, archive succeeds. Try Trash and bulk conflicts through Stage 25.

### 4. Connection loss and expiry
10. Open an editor, type a draft, toggle browser DevTools Network → Offline. Save must be disabled or report disconnected without claiming success. In the other browser the committed cell stays unchanged. Reconnect; check authorized row and version. If edit lock expired, Recover edit, review current server value and explicitly Save or discard. Never automatically resend a draft. Closing/reloading the tab deliberately does not persist unsaved customer text.
11. On a **disposable development environment only**, optionally stop Redis: `docker compose stop redis`. HTTP mutations still validate PostgreSQL leases; the live client may show HTTP fallback or temporary disconnect until the HTTP check succeeds. `docker compose up -d redis collaboration` restores notification transport. Confirm the reconnect fetch reflects the latest authorized data. Do not stop a production service for testing.
12. Restart backend without deleting volumes. Existing unexpired leases remain bound to valid server sessions. Reconnect, renew or Recover as appropriate. If expiry passed, acquire new work. Log out or reset a user's password from admin; their leases are released and old socket/HTTP access revoked.

## E. Choices, limits and production gates

- Reservation TTL 5 minutes; edit TTL 60 seconds; browser renews held tokens approximately every 18 seconds while connected. Server time is authoritative. An explicit same-login recovery rotates a token rather than storing reusable raw tokens in localStorage. Long browser suspension can expire the lease; no background guarantee. No admin force release in this stage (not approved; explicit owner release or expiry).
- Permission changes release leases that no longer have an eligible accessible membership/edit capability. Strict month cutoff still applies, including during work. Authenticated user can release their own work via token even if their original view changed. Logout/password reset/role movement revoke session work.
- Neutral WebSocket payloads carry only type and opaque revision, never customer values, names, row/table IDs, predicates, tokens or counts. A scoped user may observe that *some* team data changed; safe HTTP projections determine what they can read. No full team presence roster: the client separately displays connection status and named row work.
- PostgreSQL transaction advisory locks: global shared for ordinary team requests, exclusive for organization/auth/schema/permission mutations, ordered actor/teams for ownership, team shared for consistent read snapshots, team exclusive for mutations; new generations protected by physical row lock and DB uniqueness constraints. Unrelated teams can progress independently. Same-team bursts still queue briefly; see test results. Broad text search uses a semi-join for authorized stored cells instead of per-column correlated lookups, retaining safe computed-label semantics.
- Work command rate limits share database counters (1,800 per actor per 15 minutes; generous shared IP protection); websocket accepts only bounded heartbeat messages, one per second per socket, with 4 KB frame limit in supplied backend command. No remote socket writes. Production proxy/TLS and adversarial capacity/connection abuse controls remain Stage 28.
- Outbox delivery is at-least-once; missed, duplicate and out-of-order invalidations cause safe snapshot checks, not application of stale patches. Redis outage does not authorize writes or erase PostgreSQL state. Worker marks published events and retries failures with capped backoff; expired slots are swept about every 5 seconds. Even without the worker, HTTP live marker detects expiry and requests check lease expiry. Retention/pruning of published outbox entries is a Stage 28 operational policy, not silently performed now.
- The test workspace deliberately does not replace the full spreadsheet editing experience; Stage 27 integrates the approved keyboard/grid, multi-cell copy, selection, personal saved views, themes, sidebar and all real workflows. No real customer migration yet. No production guarantee from local measurements. Docker Compose itself was not available here; real PostgreSQL, Redis, two ASGI workers, actual loopback proxy and separate Chromium browser sessions were exercised.

Read `backend/docs/API-CONTRACT-STAGE26.md` and `STAGE-26-TEST-RESULTS.md`. Once the manual tests pass, Stage 27 is real frontend integration and migration rehearsal.
