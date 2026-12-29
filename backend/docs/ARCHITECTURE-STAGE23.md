# Stage 23 — Django/PostgreSQL foundation

**Status:** Stage 23 implemented, synthetic testing only. Review this contract before Stage 24. The approved frontend stays unchanged; no real data has been moved, no client adapter has been switched.

## 1. Technical decisions

- **Python 3.12, Django 5.2 LTS series, Django REST Framework, psycopg 3, PostgreSQL 16** (tested with PostgreSQL 16.2; use a maintained 16.x image for the development environment). Exact installed Python package versions are in requirements.txt. Review security-patched packages/image digests before Stage 28.
- **ASGI/Uvicorn, Channels and Redis** scaffold only. HTTP-only ASGI router in Stage 23. No anonymous WebSockets, no simulated authentication service presented as real security.
- PostgreSQL is the authoritative data, schema, locks/reservations, identity and revision store. Redis is eventual notification transport, never authority for a row edit. Data is not written to both an authoritative server and browser storage.
- One Django app (operations) for this foundation; separate logical service modules in later stages rather than premature distributed services. Frontend remains Next.js/custom spreadsheet grid; personal themes and grid preferences remain local unless explicitly migrated later.
- UTC timestamps; Africa/Cairo business calendar (previous + current calendar months, inclusive lower and exclusive upper bound); no rolling 60 days. Unknown upload/entry dates are not guessed.
- Native UUID primary keys for new server IDs, permanent bigint team row numbers independent of UUIDs. Stage 27 must map legacy string IDs to UUIDs without losing permanent row references. No conversion or legacy migration now. JSON uses camelCase and validated values, not raw model dumps.
- Flexible column definition plus normalized cell records, text values (dates/choices validated by service). This supports recoverable columns, distinct same-label table extras and per-column access. Avoids copying whole customer records per table. This is a proposed physical design requiring query benchmarks in Stage 25; dynamic custom-column sort/filter may need additional indexes/query optimization. No performance claim yet.
- Dedicated protected keys/compound foreign keys/triggers in PostgreSQL, plus Django model constraints and later mandatory transactional role/column/membership/date validation. Database integrity is **not authorization**. No RLS or exposed generic CRUD. The runtime database role must become least-privilege in production.
- PostgreSQL transactional outbox, per-team revision streams, separate table view revision, at-least-once hints and authoritative read/resync. Outbox dispatch and actual websocket authentication deferred to 26.
- Development Docker Compose: PostgreSQL/Redis private network, only loopback HTTP port 8000 published, database volume. No production proxy/certificates/secrets provisioned. Dedicated ops_sessionid/ops_csrftoken cookie names, CSRF, security default permission class scaffold; actual auth in 24.
- Production retention, backup frequency, offsite encryption, RPO/RTO, rate limits, max import volume, access audits and migration source approval remain owner decisions. No automatic record deletion.

References used for implementation: [Django constraints](https://docs.djangoproject.com/en/5.2/ref/models/constraints/), [Django supported database backends](https://docs.djangoproject.com/en/5.2/ref/databases/), [Django custom user model](https://docs.djangoproject.com/en/5.2/topics/auth/customizing/), [PostgreSQL foreign keys and constraints](https://www.postgresql.org/docs/16/ddl-constraints.html). Package availability was verified by installing the pinned dependencies in the test environment.

## 2. Data model and integrity

Django models are in operations/models.py. Migration 0001 creates relational tables and standard constraints. 0002 adds PostgreSQL composite FKs, JSON/digest checks and triggers. Compound unique keys on parent (id,team) or (id,team,kind) enable matching team/type FKs, even if a buggy caller tries to submit a foreign team UUID.

| Entity | Purpose and main invariants |
|---|---|
| Branch / Team | Recoverable soft-delete; active names unique case-insensitively within relevant scope. Branch membership of team immutable. Team high-water row counter monotonic. |
| User | Custom Django user from the first migration; canonical normalized username unique even on deleted user. User manager supports case-insensitive lookup. Role-placement check: director has neither branch nor team; branch admin one branch; other roles matching branch + team. Deleted user must be inactive. Director intrinsic history permissions; only branch/team admins hold separate historical flags; export implies view. Placement/role change clears flags in same update. Auth revision scaffold. Creating a last-director guard, actual role/permission actions and password policy enforcement are Stage 24. CLI superuser privilege is distinct from business director. |
| OrganizationState | Singleton initialized by migration; lock/revision for bootstrapping/last director/organization changes. |
| DataTable | Team-owned dataset or general type; active name unique by team; schema revision. Team ownership immutable. References prevent changing kind when data exists. Populated table soft-deletion blocked while retained origin/current/Trash memberships exist (protects historical data and provenance). |
| ColumnDefinition | One stable ID per column; fixed or shared team column has no owner table; custom belongs to one table. Unique stable key per namespace, independent of label. Active label uniqueness within namespace; service must enforce collisions between shared and custom labels/keys, built-in key reservations and order. State active/deleted/purged: deleted values retained; tombstone after purge, no key reuse/restoration of purged key. Fixed/system not deletable. Options JSON array. Read-only computed columns never stored in editable cells. |
| ColumnPermission | Table-bucket + column + optional agent. Null agent is team default; override wins; absent = read. Unique default and per-agent setting. Same team and proper custom column owner; only agent-specific overrides. Stage 24 enforces actor rank/reachability, current role, permissions and stale-grant cleanup. Role/placement changes must remove inappropriate overrides before user update. System columns are clamped read-only even if an edit setting exists. |
| UploadBatch | Immutable team/origin table/origin kind/provenance/initial count and upload timestamp; unique batch UUID, not timestamp. Dataset archive marker independent of individual exclusion. General direct-import batch can't use dataset archive. Legacy inferred/unknown provenance retained, with review gate later. New imports require timestamp and uploader evidence. |
| CustomerRow | One record, one immutable team-local row number and original upload/batch. Dataset membership is derived **only** when origin kind is dataset. Stores current optional general membership and entry date/source, or mutually exclusive Trash prior-general membership. Direct general import has no dataset membership. Exactly one general destination or Trash; no duplicate customer rows on transfer. Batch archive and row exclusion affect dataset only. Timestamp and origin immutable; retention, no permanent row deletion through DB row delete. Version and lease generation nondecreasing. |
| CustomerCell | Unique (row,column), same team; values are text (preserve 001234), not unique phones. Custom dataset column must belong to original dataset. Other custom general table extras remain after transfers; transaction service may only create/edit current permitted cells. Deleted column values retained, writes blocked while deleted; purge removes scoped values and redacts history before tombstone. Last mutation FK matches same row/column, supports ABA-safe undo. |
| RowHistory | Atomic row events, actor and display-name snapshots, type/time/operation ID/row version/column/from/to tables and values. Scoped FKs. Append-only except explicit before/after value redaction on column purge; no row-history deletes. Metadata must not duplicate sensitive before/after values. Projection per authorized cells later. |
| TeamView | At most one per table, revision nondecreasing. Prioritize/Focus only; clear increments revision, does not delete. Config JSON object plus author/time/instructions; validate schema and permissions at publish/read later. |
| WorkSession | Server-generated identity bound to hashed authenticated-session identifier, expiry/revocation, actor. No client tab ID is proof of ownership. |
| RowWork | One shared actor/session anchor per underlying row across dataset and general pages; composite FK ensures session belongs to same actor. Cannot transfer owner via update. Slot(s) can be deleted only as authorized release/expiry, then anchor can be replaced. |
| WorkLease | Unique (work anchor, kind) edit/reservation slot; unique reservation slot per actor across rows/sessions. Token digest and positive fencing generation, expiry after acquisition. Actor must match anchor. Acquired generation matches row generation, not mutable. **Expired slots must be cleaned in the acquisition transaction**; do not use time-dependent partial-index predicates. Row generation increments on acquisition, each live slot retains its own generation. Placeholder ownership structure, not full lock algorithm. |
| CommandReceipt | Actor + operation UUID unique across commands/scopes, fingerprint of validated intent, minimal committed result. Create alongside mutation, never reapply a different payload with same key. Must reauthorize even on replay, no sensitive cached payloads. |
| AuditEvent | Append-only org/schema/permission/view/admin events, actor snapshot, scoped targets and redacted details. Row history separate. No passwords, tokens, phone data or raw exports in audit metadata. |
| TeamRevision | Per-team rows, leases, schema, access, views counters. Org singleton handles global revision. |
| OutboxEvent | Durable team + stream + revision unique, or org stream revision unique; optional table scope and operation UUID. Pending/available indexes for relay. No arbitrary payload, customer values, filters or bearer tokens. Redis publication absent until 26. |

### Relationship diagram

```mermaid
erDiagram
  BRANCH ||--o{ TEAM : contains
  BRANCH ||--o{ USER : branch
  TEAM ||--o{ USER : placement
  TEAM ||--o{ DATA_TABLE : owns
  TEAM ||--o{ COLUMN_DEFINITION : defines
  DATA_TABLE o|--o{ COLUMN_DEFINITION : optional_owner
  DATA_TABLE ||--o{ UPLOAD_BATCH : origin
  UPLOAD_BATCH ||--o{ CUSTOMER_ROW : contains
  TEAM ||--o{ CUSTOMER_ROW : numbers
  DATA_TABLE o|--o{ CUSTOMER_ROW : current_general
  DATA_TABLE o|--o{ CUSTOMER_ROW : trash_previous
  CUSTOMER_ROW ||--o{ CUSTOMER_CELL : stores
  COLUMN_DEFINITION ||--o{ CUSTOMER_CELL : defines
  CUSTOMER_ROW ||--o{ ROW_HISTORY : audits
  DATA_TABLE ||--o| TEAM_VIEW : publication
  DATA_TABLE ||--o{ COLUMN_PERMISSION : bucket
  COLUMN_DEFINITION ||--o{ COLUMN_PERMISSION : controls
  USER ||--o{ WORK_SESSION : owns
  CUSTOMER_ROW ||--o| ROW_WORK : anchor
  WORK_SESSION ||--o{ ROW_WORK : owner
  ROW_WORK ||--o{ WORK_LEASE : slots
  TEAM ||--o| TEAM_REVISION : tracks
  TEAM o|--o{ OUTBOX_EVENT : invalidates
```

### Compatibility mapping

| Browser field | Server source |
|---|---|
| teamId, rowNumber, id | Team UUID, immutable row_number, row UUID |
| datasetTableId | origin_table_id when origin_kind=dataset; otherwise null |
| batchId / datasetBatchArchived | batch_id and batch.archived_at; no denormalized row flag |
| datasetExcluded | dataset_excluded_at/by |
| generalTableId, generalEnteredAt, generalEntrySource | general_table/entered_at/entry_source |
| trash | prior table/name/entry source and date + trash_at/by/name, or null |
| values, extras[ownerTableId] | authorized projection of shared/fixed and custom cell rows |
| cellId | fixed/shared key or ownerTableId:key (server resolves to definition UUID); computed column uses reserved key |
| uploadDate, datasetType, @currentDestination | server-computed values, permission-safe; no mutable duplicate |
| version, cellStamps | bigint version + last_mutation event UUID per persisted cell |
| published view revision | TeamView.revision; team views stream is invalidation revision, not same value |
| user historicalAccess | effective capability; director intrinsic; all others as approved |
| actorId/sessionId/token | actor from authenticated server session, server work-session ID and digest-verified token |

The schema does not infer any status from feedback, reserve by phone, assign Agent automatically, or use assignment to block unrelated work.

## 3. Transaction boundaries

Future mutation services always authenticate and validate the request before acquiring locks, then **re-read** authorization, scope, current dates, schema and versions inside the transaction. Consistent lock order: organization gate when needed → actor(s) sorted by ID (for cross-device reservations and access changes) → team(s) sorted by ID → table/schema rows sorted by ID → customer rows sorted by ID → columns, lease slots, history and receipts. Do not acquire a team lock after a row lock. For Stage 23 primitives lock team first; Stage 25 can optimize granularity only after tests. Transaction atomicity:
1. Check actor/current scope/capability and operation fingerprint. Coordinate concurrent identical commands by actor lock/unique receipt (and compare validated intent).
2. Lock team for import number allocation, affected tables/rows, active work slots. Recompute current calendar and eligibility. Stage 26 acquire lock/reservation in same transaction with row/actor locks; delete expired conflicting slots, keep live ones; use DB time and digest/fence, not client time.
3. Verify expected row/schema/view revisions, preview scope, permissions and declared cell type/options. No whole-row stale overwrites; cell patch only. On near expiry check server clock immediately before commit.
4. Apply mutation + increment appropriate version, append history/audit, update per-cell stamp. For batch/selected archive block entire operation if any active row; for bulk require explicit re-preview chosen unlocked subset.
5. Atomically advance team stream, create metadata-only outbox and command receipt; acknowledge after successful commit. If rollback, no row/event/receipt/version/counter advance. Lost response: replay same operation ID, reauthorize before returning projected committed result.
6. Relay sends outbox after durable commit; at-least-once notification, retries/backoff. Failure does not lose DB state. Replayed or missed hints trigger authorized resync. Polling and reconnect fallback in 26.

Stage 23 implements transaction-bound number allocation, revision+outbox append, fingerprint and date/capability/query foundations. It intentionally does not implement commands, lease renew/expiry, actual auth, projection, relay or bulk/archive services. A direct ORM call is not safe business mutation.

## 4. Index/query strategy

- Unique composite team and row number lookup; dataset (team, origin_table, created_at, row_number), general (team, general_table, general_entered_at, row_number), Trash (team, previous_table, trash_at), current archive via batch join; batch (team, table, upload time).
- Column order and namespace indexes, row/column unique cell lookup; team+column+row for filters; row history by row/version/time and team/date; operation UUID for audit correlation; leases by expiry; pending outbox by available time.
- All active queries first restrict actor/team and membership/date/archive; only permitted fields in search, sorting, filters, projected evidence/counts. Fetch page IDs then bulk-project cells; avoid N+1 or fetching all rows. Test real actual query plans (EXPLAIN ANALYZE) for 5k/20k and realistic concurrency in Stage 25–28. No arbitrary regex/SQL identifiers from clients.
- Snapshot revision from consistent DB read; stable row-number tie-breaker, fixed page sizes. If order revision changes, client refetches anchored to stable row ID at safe boundary; access invalidation always overrides pinning. See API contract.

## 5. Known limits requiring later owner validation

- PostgreSQL cross-team references, state checks and row uniqueness are enforced; rule interpretation (permissions, last director, active lease guards, row versions, dynamic types, filter projection, purge service, idempotent replay and all-date export) requires authoritative service implementation in 24–26. Do not serve database data to the current simulated frontend.
- Deleting a populated table is conservatively blocked for retained origin/current/Trash membership. If the owner needs to retire such a table in future, design archival/restore separately rather than breaking customer provenance.
- Dedicated server IDs use UUID mapping, not raw legacy browser IDs/credentials; migration must reconcile and maintain references, not silently reassign numbers.
- Testing here uses disposable PostgreSQL 16.2 and synthetic fixture; Docker Compose/Redis container startup not executed here. Redis not required for Stage 23 DB tests. Production benchmarks and backup automation deferred to 28.
