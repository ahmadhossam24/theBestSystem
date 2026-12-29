# Stage 25 persistent API contract

All routes below are relative to `/api/v1/`. Existing Stage 24 cookie-based WorkSession/CSRF and authorization apply. Never supply an actor ID from the browser. Responses are `{"ok":true,"value":...}` or `{"ok":false,"code":"...","message":"..."}`; HTTP 400 invalid, 401 unauthenticated, 403 forbidden, 404 unavailable/cross-scope, 409 conflict or blocked, 423 locked. Use UUID strings for IDs, decimal **strings** for row numbers and revisions (avoid JavaScript precision loss). JSON bodies must not contain unknown fields. Use the provided adapter or Stage 24 command panel; both obtain CSRF automatically.

## Configuration
| Method | Route | Body / query |
|---|---|---|
| GET | teams/{team}/tables/ | optional ?deleted=true (admin only) |
| POST | teams/{team}/tables/ | name, kind dataset/general, expectedRevision (team schema), operationId |
| GET | tables/{table}/schema/ | optional ?datasetTypeId={dataset UUID} for general projection |
| PATCH | tables/{table}/ | name and/or kind, expectedSchemaRevision, operationId |
| POST | tables/{table}/delete/ or restore/ | expectedSchemaRevision, operationId |
| GET | teams/{team}/shared-columns/ or tables/{table}/columns/ | catalog including recoverable deleted columns; revision |
| PATCH | same catalog route | action create/update/delete/restore/purge, expectedRevision, operationId; see below |
| POST | same catalog route + preview/ | purge preview only; same intent minus operationId |
| GET/PUT | teams/{team}/column-permissions/ | Stage 24 contract; deleted-column overrides retained for restoration |

Table creation uses the team schema revision from shared-columns GET. Import, row and table commands use the table schemaRevision from schema GET. Table shape: id, teamId, name, kind, schemaRevision, columns. Column shape: id (cellId), key, label, type (text/date/choices), ownerTableId, origin, mode, computed/readOnly, options, state, position.

Shared-column example: PATCH teams/{team}/shared-columns/ (custom uses tables/{table}/columns/):
```json
{"action":"create","key":"campaign","label":"Campaign","type":"choices","options":["A","B"],"expectedRevision":"0","operationId":"<new UUID>"}
```
Replace revision with the current catalog value. Update with action update, columnId and changes to label/type/options/position. Soft-delete/restore uses only action, columnId, revision, operationId. Purge preview then commit includes previewToken. Fixed system columns cannot be deleted/renamed; Feedback options are configurable. Agent choices come from the current team staff. Upload date, dataset type and Current destination are computed and cannot be written. Custom columns follow their owning dataset/general bucket, even when projected into a general table. Duplicate labels/keys are checked in scope.

## Query and history
POST tables/{table}/query/:
```json
{"page":1,"pageSize":50,"view":"personal","search":"Customer","filters":[{"cellId":"feedback","op":"in","values":["Accept"]}],"sort":[{"cellId":"@rowNumber","direction":"asc"}]}
```
All fields optional. Prefer column UUIDs; unambiguous keys are convenience references. Page size: 10/50/100/200. Filter operators in/notIn/exact/empty/notEmpty; text adds contains; dates add between/gte/lte with ISO dates. Up to 30 filters and five sort fields. Case-insensitive search of authorized columns only; case-insensitive lexical sorting (blank last), permanent number numeric sort/tie-break. Default ascending row number. Explicit general-table datasetTypeId shows that dataset's custom columns and narrows origin. Agent roles default team view, admin roles personal unless explicit. Personal filters are never published by a query.

Response includes rows (id, rowNumber, version, values keyed by column UUID, mutationStamps, allowed membership/destination metadata), columns, page/pageSize, filteredTotal, eligibleTotal, schemaRevision, teamRevisions, snapshotRevision, serverNow and projected teamView. Send snapshotRevision from previous page to reject stale pagination. Hidden columns do not participate in search/counts/filter/sort and cannot be requested; hidden destinations are neutral Restricted. 
- POST tables/{table}/historical/query/: same query, all retained membership dates; needs historical view.
- POST tables/{dataset}/archive/query/: same query, view personal, archiveScope archived/active/all (defaults archived); optional batchId; optional allDates=true requires historical view. Archive membership independent of general membership.
- GET teams/{team}/rows/by-number/{integer}/?tableId={UUID}: scoped active membership. Lookup is active-only; use the historical query for older retained records.
- GET tables/{table}/rows/{row}/history/: projected events; optional ?historical=true for authorized admins. Deleted-column recoverable values are restricted to admins; purged events retain metadata without customer values.

## Preview/commit conventions
Use the exact same command payload for preview and commit. Add previewToken and new operationId only to the commit. Generate UUID via PowerShell `[guid]::NewGuid().ToString()` or browser `crypto.randomUUID()`. Token lifetime 120 seconds; any change to team revision, user/session, intent or calendar window causes conflict. If a successful response is lost, retry with the exact original payload and operationId (same intent) rather than issuing a new operation. Never reuse an op ID for a different command. Re-query after conflict, then obtain a fresh preview.

### Import (admin)
POST tables/{table}/imports/preview/, then POST tables/{table}/imports/:
```json
{"filename":"synthetic.xlsx","expectedSchemaRevision":"2","rows":[{"name":"Customer One","contactPhone":"00123","feedback":"Accept"}]}
```
Or use workbookBase64 (raw base64 string, not data URL), mapping (destination UUID/key -> unique header label), optional sheet (exact worksheet name; first by default), filename, expectedSchemaRevision. Preview reports recordCount and warnings duplicateRowsInFile, rowsMatchingActivePhones, numericWorkbookCellsWithoutExplicitZeroMask. Atomic commit returns batchId, count, firstRowNumber, lastRowNumber. No deduplication or automatic assignment. Direct general imports create general membership dates. Blank rows/formulas/invalid choices are not silently imported.

### Transfer & Trash (all permitted workers)
POST tables/{source}/transfers/preview/, then POST tables/{source}/transfers/:
```json
{"action":"transfer","targetTableId":"<general UUID>","rowIds":["<row UUID>"],"expectedSchemaRevision":"2"}
```
For Trash use action trash and omit targetTableId; source must be General. Transfer from dataset may retransfer an already transferred or trashed customer after confirmation. Same target is idempotent membership (no new entry date). All affected rows must be actively eligible and unlocked. Preview returns affectedCount, lockedCount and unlockedRowIds. Commit is all-or-none.

### Admin bulk choices
POST tables/{table}/bulk/preview/, then POST tables/{table}/bulk/: expectedSchemaRevision, rowIds, cellId, value, optional datasetTypeId. Choice fields only, e.g. Feedback/Agent; exact same preview/commit. No auto-assignment.

### Dataset archive
GET tables/{table}/batches/?limit=200&offset=0, optional uploadedFrom/uploadedUntil (timezone-aware ISO), archived=true/false. Counts describe recorded rows, destination states and presence of feedback, not a business-status classification.
POST tables/{dataset}/archive/preview/, then POST tables/{dataset}/archive/: expectedSchemaRevision, action archiveRows/restoreRows + rowIds OR archiveBatches/restoreBatches + batchIds. No mixed selection. Block any active work; restoration of the batch does not undo individual exclusion.

### Team Trash (admin management)
POST teams/{team}/trash/query/ with page/pageSize, search, optional rowNumber, previousTableId, allDates, snapshotRevision. POST teams/{team}/trash/restore/preview/, then POST teams/{team}/trash/restore/: rowIds, optional targetTableId (other authorized general), optional allDates. Prior general membership date restored when returning to the same target; different target gets current entry date. Agent can send a general record to Trash or retransfer its active dataset record; only scoped admins browse/recover/export Trash.

## Export (admin)
POST tables/{table}/exports/ with query fields, optional rowIds (must all match authorized query), allDates (requires historical export), includeDeletedColumns, archiveScope and batchId. Team view export should send view:"team"; export all matching eligible records, not only current page. POST teams/{team}/trash/exports/ supports rowIds, rowNumber, previousTableId, search, snapshotRevision, allDates. Response filename, contentType, base64, count; adapter workbookDownload saves the authorized workbook. The client cannot supply raw export rows. Cells are serialized as text. Caps in README.

## Published views
GET tables/{table}/team-view/ returns active, available and revision if allowed, plus mode/name/instructions/definition for an available publication. Hidden/dependent invalidation produces neutral unavailable status without disclosing predicate or revision to agents. 
PUT tables/{table}/team-view/:
```json
{"active":true,"mode":"focus","name":"Accepted customers","instructions":"Work from top to bottom","definition":{"filters":[{"cellId":"feedback","op":"exact","values":["Accept"]}],"sort":[{"cellId":"@rowNumber","direction":"asc"}]},"expectedRevision":"0","operationId":"<new UUID>"}
```
Modes prioritize (matches first, keeps remainder) and focus (matches only). To clear: active false, expectedRevision, operationId. GET tables/{table}/team-view/audit/ shows scoped publication actions. Definitions bind predicate fields/types/options and declared search fields; unavailable views can be republished by admin. Do not put restricted details in free-text instructions.

## Guarded cell write contract (Stage 26 prerequisite)
PATCH tables/{table}/rows/{row}/cell/: cellId, value, expectedVersion, expectedSchemaRevision, editToken, reservationToken if required, operationId, optional datasetTypeId. Requires active server-issued edit lease associated with authenticated WorkSession, and reservation token if applicable; expiry, permissions, schema and row version checked atomically. The Stage 25 public client cannot obtain leases. Stage 26 implements acquire/renew/release, reconnect/reservation recovery, Undo and safe outbox delivery.

## Deployment boundary
Real data adapter is `frontend/app/lib/org/djangoDataClient.mjs`. Normal Next.js simulation stays isolated. Database outbox rows persist safe scope invalidations; no channel subscriptions or push delivery yet. Do not merge real and simulated identity, or use this stage for production data.
