# API / event contract — Stage 23 design freeze (for review)

Only GET /api/v1/health/ and GET /api/v1/ready/ exist in this stage. All other routes below are **planned**, to be implemented and tested in the indicated stages. They do not grant access today.

## Transport and result envelope

- All HTTP routes under /api/v1/ (trailing slash). Same origin HTTPS reverse proxy in deployment; JSON UTF-8; no wildcard CORS. Session cookie HttpOnly, Secure outside local development, SameSite=Lax; CSRF token header on every unsafe method (including login, preview and POST query). Server derives actor and scope; never accepts actorId, role, permission catalog or client timestamp as authority. Path team/table IDs are intent only. GET/HEAD never mutate.
- Success: `{"ok":true,"value":{...}}` or a list. Create 201; commands 200. Errors always logical failure, generic safe message and optional field error map, e.g. `{"ok":false,"code":"conflict","message":"The row changed. Review before retrying.","errors":{...}}`. HTTP mapping:

| HTTP | code | UI behavior |
|---|---|---|
|400|invalid|validate input, no mutation|
|401|unauthenticated|reauthenticate; no draft replay|
|403|forbidden|clear inaccessible state, reauthorize|
|404|not_found|missing or concealed unauthorized target|
|409|conflict|stale version/preview/view/schema/revision or idempotency mismatch, refresh/review|
|409|blocked|business restriction (last director, protected lifecycle)|
|409|expired|lease or confirmation expired; renew/reacquire/repreview|
|423|locked|row reserved/editing, finish/release; no partial write|
|429|rate_limited|respect Retry-After|
|503|unavailable|transient storage/service; keep authorized local draft; retry same key only|
|500|error|generic internal failure; request correlation, no secrets|

Network-unreachable/disconnected is adapter-local, not an HTTP success/failure response; response lost can mean committed. Reconnect fetches current authoritative state. Existing frontend `{ok,value/code,message/errors}` retained; HTTP parser maps transport failure accordingly.

All IDs UUID strings (legacy string IDs mapped in Stage 27). rowNumber, revisions, row versions, fencing counters are nonnegative integers; transmit bigint values as decimal **strings** to avoid JS safe-integer overflow. API adapters parse safely (compare BigInt internally or bounded safe integer for local grid); specify permanent row ref display as exact string. Dates are ISO 8601 UTC timestamps (nullable if reviewed evidence unknown) with Cairo dates YYYY-MM-DD. Usernames/text retain Unicode; phones are text, never numeric. Accepted page sizes 10,50,100,200. Stable field IDs are declared schema cellId/definition IDs, not arbitrary column names. All IDs, lengths, options, filters and limits validated server-side.

## Stage 24 — account / org / permissions

| Method & planned route | Intent/result |
|---|---|
| GET /auth/bootstrap/status/ | Fresh install needs first director? minimal status only; rate limited. |
| POST /auth/bootstrap/ | Authorized one-time installation with operator-provided bootstrap secret or offline management command; singleton lock and audit. No publicly exposed first-run registration. |
| GET /auth/csrf/ | Issue CSRF cookie, not session secret data. |
| POST /auth/login/ | username/password; normalize and verify Django password hash; rotate session; generic invalid credentials; throttling. |
| POST /auth/logout/ | Revoke session/work context and release or expire leases safely; clear session. |
| GET /auth/me/ | Current public user, scoped capabilities and auth revision, never password hash. |
| GET/POST /branches/; PATCH /branches/{id}/; POST /branches/{id}/delete/ or restore/ | Existing director/branch permissions, active/deleted list, soft-delete blockers with audit. |
| GET/POST /teams/; PATCH /teams/{id}/; POST /teams/{id}/delete/ or restore/ | Branch/team reachability; immutable branch placement. |
| GET/POST /users/; PATCH /users/{id}/; POST /users/{id}/delete/ or restore/ | Existing role rank, placement, active/deleted, username reserved; cannot disable last director. Password never returned. |
| POST /users/{id}/password/ | Authorized reset/change with strong session and audit; no plaintext logging. |
| PATCH /users/{id}/historical-access/ | Director only: `{view:bool,export:bool,operationId}`; export implies view; placement change clears both. |
| GET/PUT /teams/{teamId}/column-permissions/ | Scoped defaults + agent overrides; validated bucket/column ID/mode and revision; reset own override to inherit. |
| GET /teams/{teamId}/tables/ | Authorized table catalog (schema editing Stage 25); no raw columns hidden from agent. |

Org/list query parameters: deleted boolean, branchId/teamId optional filter, role; server intersects scope, no existence leaks. User DTO matches existing org service fields including displayName, role, branchId/teamId, deletedAt and effective historicalAccess. Explicit permissions in responses are current capabilities, not proof on future command. Use Django password validators aligned with existing frontend minimum during development; agree production password/change UX and rate limits in Stage 24. No frontend simulation session accepted by server.

## Stage 25 — schema, rows, lifecycle and views

| Method & planned route | Contract |
|---|---|
| GET /tables/{tableId}/schema/ | Authorized columns, text/choices/date metadata, row identity/computed flags, schema revision, table capability. |
| POST /teams/{teamId}/tables/; PATCH /tables/{tableId}/ | Create/update scope, schema CAS. Delete/restore through explicit soft lifecycle route; referential protection. |
| GET/PATCH /teams/{teamId}/shared-columns/ | Shared columns, lifecycle restore/new/purge preview+confirmed; stable IDs/tombstones. |
| POST /tables/{tableId}/query/ | Authorized active server page, exact eligible/filtered counts, snapshot. |
| GET /teams/{teamId}/rows/by-number/{number}/?tableId=... | Lookup only reachable eligible row/table, 404 concealed otherwise. |
| GET /tables/{tableId}/rows/{rowId}/history/?historical=... | Projected row audit, hidden/purged values redacted, date/permission check. |
| POST /tables/{tableId}/imports/preview/ | Validated Excel mapping/records, conservative duplicate warning, no unauthorized existing row details. |
| POST /tables/{tableId}/imports/ | Atomic import batch, number allocation, history, fingerprinted operation ID, no automatic dedup. |
| PATCH /tables/{tableId}/rows/{rowId}/cell/ | One cell patch, expected row/schema version, lease token(s); actual authoritative lease enforcement Stage 26 before production. |
| POST /tables/{tableId}/rows/{rowId}/undo/ | Original actor, event/stamp and lease/version check; audited new mutation. Stage 26. |
| POST /tables/{tableId}/bulk/preview/ and /bulk/ | Admin choice-only, explicit unlocked subset, stale preview rejects all. |
| POST /tables/{tableId}/transfers/preview/ and /transfers/ | Transfer/retransfer/Trash preview then commit; same row ID through dataset/general. Confirm stale targets and Trash reactivation; same-target no date reset. |
| GET /tables/{tableId}/batches/ | Scoped batch metadata/counts, historical grants required for old/mixed/unknown data. |
| POST /tables/{tableId}/archive/preview/ and /archive/ | archiveRows/restoreRows/archiveBatches/restoreBatches intent; independent dataset exclusion/batch state, block affected active work. |
| POST /tables/{tableId}/historical/query/ | Admin and historical view capability as applicable; older records read-only in grid; historical Trash/batches explicit. |
| POST /teams/{teamId}/trash/query/ | Admin Trash scope, previous membership AND Trash date for active; older/unknown needs grant. |
| POST /teams/{teamId}/trash/restore/preview/ and /restore/ | Restore same prior table with original entry timestamp; other target gets server now. |
| POST /tables/{tableId}/exports/ | Server-side XLSX authorized projection, selected active query or explicitly allDates (historical export grant required); no supplied row values. Trash export separate. Safe cell text/Excel injection handling, no sample data. |
| GET /tables/{tableId}/team-view/; PUT /tables/{tableId}/team-view/; GET /tables/{tableId}/team-view/audit/ | Read/authorize view, publish or clear expectedRevision, one active view. Prioritize/Focus; no Enforce. Personal view private. |

### Query example

```json
{
  "page": 1, "pageSize": 50, "view": "team", "datasetTypeId": null,
  "search": "optional", "filters": [{"cellId":"feedback","op":"in","values":["Interested"]}],
  "sort":[{"cellId":"name","direction":"asc"}],
  "snapshotRevision": null
}
```

Server constrains operators to type (text contains/exact/empty; choices in/not in/empty; date ranges; computed destination membership), validates permitted cell references, applies active membership/date then permitted team/personal view and stable row-number tiebreaker. Hidden predicate/sort in published view returns neutral unavailable-view state with no predicate value/order/count leakage. Agents may switch to personal view without granting history. Stage 25 must map exact existing filter vocabulary and combine rules before swapping adapter.

Success value contains authorized columns (or schemaRevision), rows with id,rowNumber,version, authorized values/extras, destination projection, membership date, page/pageSize/filteredTotal/eligibleTotal **within authorized scope**, row/view/schema/access/lease revisions, and serverNow. Use a consistent DB snapshot for rows and totals; short-lived read-only repeatable-read or equivalent, no long-lived cursor transaction. Recheck actor/capability when completing sensitive response. For next page, if expected snapshot changed return 409 with safe revision or refetch explicitly (no silently inconsistent pinned order). Live updates during active work apply eligible value patches while preserving active row/cell; explicit safe refetch/re-anchor for membership/order. Access revocation or date cutoff overrides deferral.

### Mutation contract

Every write has `operationId` UUID generated once per explicit user submission; server binds actor, team/table and canonical validated intent fingerprint (including expected revision/target/typed values). A matching successful retry returns a reauthorized safe receipt, conflicting reuse returns 409. Concurrent attempts serialize and share only one committed mutation. No unacknowledged writes reported saved. Direct import submissionId acts as stable operationId through adapter mapping; intentional repeat import uses a new operation ID.

Example cell request:
```json
{
  "operationId":"00000000-0000-4000-8000-000000000001",
  "cellId":"agentNotes", "value":"Called",
  "expectedVersion":"4", "expectedSchemaRevision":"2",
  "editToken":"<opaque server token>", "reservationToken":null
}
```
Return projected committed cell/version/stamp/revision; no raw whole-row save. Server rechecks table membership, date, column permission, type and expected versions inside transaction. If own reservation exists token required; editing without reservation uses edit lock. Any conflicting owner denies. Stage 25 must not expose unsafe real writes without guard; Stage 26 enables required lease workflow. Assignment remains manual.

Preview returns opaque signed/short-lived token and explicitly scoped facts (affected count, destination, conflict/inferred warning). Proposed token binds actor/session, team/table, command/target, exact row/batch IDs, versions, membership, schema/access revision and Cairo date window; use server time. Revalidate at commit; TTL proposed 2 minutes, settle before Stage 25 UI integration. No silent selection changes, no leaking hidden destinations, no per-phone duplicate reservation.

Exports generated server-side from authorized inputs; allDates opt-in and separate historical export flag, include permanent row ref/membership date/archive status. Any asynchronous export in future must recheck user authorization on download; no public file links and no raw values in filenames/logs.

## Stage 26 — working leases / collaboration

| Method & planned route | Intent |
|---|---|
| GET /tables/{tableId}/leases/ | Permitted rows' owner display/status, expiry; own active lease across reachable tables; token only in own authorized session response (see recovery). |
| POST /tables/{tableId}/rows/{rowId}/leases/acquire/ | kind=reservation/edit, cellId for edit, operation ID; acquire before enabling editor or Copy & Work. |
| POST .../leases/renew/ or release/ | kind, opaque token, generation, operation ID; exact same actor/work-session only, expiry and revoke checks. |
| POST /auth/work-session/recover/ | Same authenticated server session recovers its unexpired reservation after reload. Other login/session can't inherit. |
| WS /ws/v1/events/ | Authenticated origin-controlled session; subscribe to authorized team IDs only, server revalidates access; unauthorized table IDs not disclosed. |

Reservation TTL 5 min, edit TTL 1 min, heartbeat renew. Use DB clock, cryptographically random token returned only to owner, keyed digest at rest; for refresh recovery use rotation/fresh token in the *same* authorized session under row/actor lock (not plaintext token storage). Rotation can replace slot and bump generation; old token fenced. Session identity derives from secure authenticated session; ordinary tabs with same cookie are one auth session, distinct logins separate. If tab-specific contexts needed at 26, issue additional server-bound work context; never trust client ID. Reserve one row per actor; editing different row without reservation still allowed if edit lock. Both lease kinds on same row must share session; expired slots removed atomically before next acquisition. Lease ownership is not Agent assignment. Finish & Next selects next eligible row without auto-reservation/call/assignment/wrap. Redis presence isn't proof of lock.

### Event envelope

Metadata only; JSON strings for revisions:
```json
{
  "eventId":"00000000-0000-4000-8000-000000000002",
  "type":"invalidate", "stream":"rows",
  "teamId":"00000000-0000-4000-8000-000000000003", "tableId":null,
  "revision":"42", "committedAt":"2026-12-28T08:00:00Z"
}
```
Streams rows, leases, schema, access, views per team, org global. Table ID only when authorized; org events are invalidation hints without user/customer payload. No row content, phone, filter definitions, hidden data, tokens, passwords or owner session IDs. Per-table view revision separately returned in view DTO. Team stream can increment when subscriber is denied table context; use safe team invalidation rather than revealing hidden table identity. Event IDs/revisions are hints; duplicates ignored, gaps coalesced/refetch; don't ack revision until successful authorized snapshot. On reconnect refetch serverNow, access/schema/rows/views/leases; resolve local draft only after fresh lease/current value and deliberate user action. No unsafe offline queue.

Relay claims pending outbox via transactional row locks/skip-locked and retries; publish at least once after commit, mark sent only after successful transport. Redis restart/loss does not lose PostgreSQL state. Channels layer is not durable history; authorization and snapshot are the recovery source.

## Review before next stage

These endpoint names, UUID/string integer wire design, idempotency envelope, same-origin login, preview TTL and normalized cell format are Stage 23 technical proposals. The frontend adapter is not switched yet; resolve changes with owner during Stage 24–25. Current work stays in browser simulation until explicit later integration. Only health/readiness are served from the bundled backend.
