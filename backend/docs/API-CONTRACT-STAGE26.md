# Stage 26 — Collaboration API and live delivery

All HTTP routes are relative to `/api/v1/`, authenticated by the existing Django cookie/WorkSession and CSRF. Use the real data and collaboration adapters, not a browser-local actor identity. Existing Stage 25 data/lifecycle/configuration APIs remain compatible. UUIDs and decimal strings are used as before.

## Work commands

POST `tables/{tableId}/rows/{rowId}/work/acquire/`:
```json
{"kind":"reservation","expectedVersion":"1"}
```
Kinds reservation/edit. Optional expectedVersion (recommended, mandatory on the client Copy & Work path so a stale phone value cannot be copied). On edit acquisition while the same row has a reservation, supply reservationToken. On reservation acquisition while already editing that row, supply editToken or release editing first.

Success 201: kind, ownerId, ownerName, mine, sameSession, generation (decimal string), expiresAt, rowId, rowNumber, version, token (opaque credential returned to only the authenticated owner). No raw token is stored in the database. RowWork anchors are shared across dataset/general tables. Another actor/session or an already held reservation on a different row returns 423. A repeat acquire on an active same-login slot returns 423; recover explicitly, rather than handing the old token to an arbitrary requesting tab. Acquire and recover do not change Agent or row version.

POST `tables/{table}/rows/{row}/work/renew/`:
```json
{"kind":"reservation","token":"<secret>"}
```
For an edit under reservation also supply reservationToken. Returns projected lease metadata and new expiresAt, not the raw token. Expired/released slot 409 expired, wrong session/token 423 locked, unavailable row 404. Renewal extends only current ownership; no new version or noisy row invalidation.

GET `work/me/` returns leases, serverNow. For each active accessible lease: kind, generation, expiresAt, own/session flags, rowId, rowNumber, teamId and authorized active membership table IDs/names. A different login of the same actor is not allowed to recover another login's live work.

POST `tables/{table}/rows/{row}/work/recover/` with kind and optional expectedVersion; edit under reservation requires the current reservationToken. Only same authenticated WorkSession may deliberately recover the slot. Returns a **new** token and greater generation; original token is immediately invalid. Same session recovery, not cross-session takeover.

POST `work/release/` with rowId, kind and token. Token ownership permits explicit release even if row/view changed; returns released true or false (idempotent absent/expired). Reservation cannot be finished while an active editing slot remains. Logout/revocation deletes that session's work. Tokens should stay in active client memory, never URL/log/localStorage. Keep raw tokens out of histories/reporting. Do not recover automatically without user intent after an ambiguous result.

## Query projections and next row

POST `tables/{table}/query/` now adds `work` per active authorized row:
```json
{"reservation":{"kind":"reservation","ownerId":"<UUID>","ownerName":"Agent A","mine":false,"sameSession":false,"generation":"5","expiresAt":"2026-12-29T12:00:00Z"}}
```
May also contain edit; an available row has empty work object. No tokens. Historical/archive projections do not advertise active edit actions. Hidden rows never appear through this endpoint.

POST `tables/{table}/rows/snapshot/`: rowIds (1–200), optional datasetTypeId. Returns active authorized rows in request ID order, columns, schemaRevision and work projection. Ineligible/unavailable entries are omitted. This supports order anchoring while retaining fresh values and permissions without treating Focus as authorization.

POST `tables/{table}/next-available/`: afterRowId, optional same query fields (view/pageSize/search/filters/sort/datasetTypeId). Returns next {id,rowNumber,page} or null, reason available/end/anchorUnavailable. Scans current eligible ordered results and skips rows with any active work. Call only after confirmed release. No automatic reservation/assignment; no wrap. After releasing, server order is recalculated (pending live order may have changed). If original row vanished from view, select a new row explicitly.

## Cell save and Undo

Existing PATCH `tables/{table}/rows/{row}/cell/` requires cellId, value, expectedVersion, expectedSchemaRevision, editToken, operationId, optional reservationToken and datasetTypeId. Now real clients acquire work using routes above. Version/permission/membership/session/token are rechecked under PostgreSQL transaction guard; tokens and full stale row are never accepted as identity. Successful changed response includes version and historyId for own Undo; unchanged edit returns historyId null. Retrying exact op ID after ambiguous response returns prior committed receipt when still authorized, not a duplicate history event.

POST `tables/{table}/rows/{row}/undo/`:
```json
{"historyId":"<own edit history id>","expectedVersion":"2","expectedSchemaRevision":"3","editToken":"<current token>","operationId":"<new UUID>"}
```
Include reservationToken when reserved; optional datasetTypeId for projected custom columns. Requires current edit lease, authorization to current and original history column/table, active membership, own unredacted edit, matching last mutation stamp and expected versions. Previous value comes from server history, never from the client. Creates row history type undo with metadata undoOf; original history unchanged. Other-cell edits can coexist with a fresh row version; same-cell changes, including changing away and back, cause conflict. UI offers Undo last confirmed own cell edit; no bulk/transfer/Trash or arbitrary record rollback.

## Lifecycle during work

Transfer/Trash preview and commit now accept optional reservationToken. A holder can act only for the corresponding selected row in that session; any active edit slot or other owner's work blocks the selected command. Tokens excluded from intent fingerprints/receipts. Reservation stays while row remains active/accessible; if explicit transfer removes all authorized active membership, response includes reservationReleased true. Bulk and archive/restore commands never bypass active work, even for admins or owners. Stage 25 signed preview and idempotent command rules still apply. Lease acquisition/release/expiry changes the independent live stream; paging snapshots ignore lease-only changes, while actual command commit rechecks locks and row versions.

## Live channel and fallback

- HTTP GET `teams/{team}/live-state/` returns revision (opaque equality hash) and serverNow, authorized by current team scope. It includes row/schema/access/view/lease and org changes plus active-set expiry; no raw count or hidden predicate.
- WebSocket `/ws/v1/teams/{teamUUID}/` same origin, same Django cookie. Exact Host/Origin checked; HTTPS required in non-debug deployment. Scope/current password/session/auth revision checked on handshake, before every invalidation or heartbeat, not merely on connect. No browser-supplied actor or mutation on socket. Anonymous/cross-origin/cross-team denied; revoked connected session closed.
- Server JSON `{"type":"ready"|"invalidate"|"pong","revision":"<opaque>" }`. Only client payload `{"type":"ping"}` accepted, one per second max, bounded 128-character JSON. Server periodically rechecks every 15 seconds and sends pong; Uvicorn WS frame/queue bound. Revision is equality only, not a sequence to sort.
- Authoritative data fetched through HTTP; on ready/reconnect perform fresh query, on change marker refetch safely, on repeated or older messages trigger no stale data patch. HTTP poll every 8 seconds ensures convergence on missed notification, Redis restart or outbox delay. Client ping 12 seconds, heartbeat timeout 35 seconds and bounded reconnect backoff. WebSocket traffic contains no row content, table IDs, actor names, filters or tokens.
- Separate `python manage.py run_collaboration` dispatcher polls committed outbox entries, sends generic team/org invalidation via Redis Channels, marks published; failures retained and retried. A process crash after send may duplicate a hint. `--once` sweeps and drains up to 100 currently due events without a daemon (not required in normal Compose use). PostgreSQL remains the sole authority. Business data commit does not require successful Redis delivery.

## Concurrency / installation

No migration beyond 0004. Global advisory shared gate for team data, exclusive for org/auth/schema/permission changes; actor-specific lock and deterministic team lock order for cross-team ownership; per-team consistent reads and serialized mutations; row-level database generation and unique constraints. This separates unrelated-team throughput from same-team contention. See README and measured regression results. The smoke frontend is separate, loopback-only; no production frontend transition, real customer migration, or TLS deployment in this stage.
