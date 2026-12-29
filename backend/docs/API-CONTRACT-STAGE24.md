# Stage 24 API status (supersedes Stage 23 authentication/organization proposal)

All endpoints run under /api/v1/ with trailing slash. JSON response:
`{"ok":true,"value":...}` or `{"ok":false,"code":"...","message":"...","errors":{...}}`.
Errors: 400 invalid, 401 unauthenticated, 403 forbidden including CSRF, 404 not_found (concealed inaccessible target where applicable), 409 conflict or blocked, 429 rate_limited + Retry-After. 201 create, 200 successful read/command. Unimplemented routes return 404 (unsafe requests without CSRF may receive 403 first). Authorization is enforced server-side. GET responses and auth/organization commands are no-store. Use JSON with Content-Type application/json.

## Session and network

Browser: same-origin proxy, cookies `ops_sessionid` and `ops_csrftoken` (both HttpOnly, SameSite=Lax, Secure when DEBUG=false). GET auth/csrf/ gives masked CSRF token; include it as X-CSRFToken on unsafe requests including login. Fetch a new token after login, which rotates both session and CSRF. Include credentials same-origin. No wildcard CORS or trusted actor ID. No token in localStorage. The WorkSession uses HMAC digest of Django session key, current user revision and absolute expiry; no WebSocket route yet. Default DRF authentication also validates the WorkSession; future mutation handlers must still recheck scope in their transaction. Revoked sessions fail every authenticated request. For a split frontend/backend production deployment, put the reverse proxy on the browser origin (Next /api/v1 rewrite or dedicated reverse proxy) and configure actual TLS/trusted proxy headers at Stage 28. Development test server included separately uses preserved Host + Origin on 127.0.0.1. Do not use frontend container service names as browser URLs.

| Method | Path | Input / notes |
|---|---|---|
| GET | health/ | stage 24 |
| GET | ready/ | checks operations.0003 migration |
| GET | auth/bootstrap/status/ | needsFirstRun, method management-command |
| — | auth/bootstrap/ | intentionally unavailable; offline one-time command |
| GET | auth/csrf/ | csrfToken |
| POST | auth/login/ | username,password; public DTO |
| POST | auth/logout/ | {} ; revokes current work session; idempotent for signed-out client with CSRF |
| GET | auth/me/ | fresh public DTO; 401 if invalid |
| GET,POST | branches/ | deleted=true/false; create {name} director only |
| PATCH | branches/{id}/ | {name} |
| POST | branches/{id}/delete/ or restore/ | {} |
| GET,POST | teams/ | deleted,branchId; create {name,branchId} |
| PATCH | teams/{id}/ | {name}; branch immutable |
| POST | teams/{id}/delete/ or restore/ | {} |
| GET,POST | users/ | deleted,branchId,teamId,role; create {role,username,password,displayName?,branchId?,teamId?}; scope derived |
| PATCH | users/{id}/ | {username?,displayName?,role?,branchId?,teamId?} |
| POST | users/{id}/delete/ or restore/ | {} |
| POST | users/{id}/password/ | {password,currentPassword} where currentPassword is acting admin's |
| PATCH | users/{id}/historical-access/ | {view:boolean,export:boolean,operationId?:UUID}; director only, export implies view |
| GET | teams/{teamId}/agents/ | assignable active agents + super agents only |
| GET | teams/{teamId}/tables/ | permitted table list and authorized columns, no customer data |
| GET,PUT | teams/{teamId}/column-permissions/ | admin-only snapshot and revision-checked commands |
| GET | audit/?limit=200 | scoped auth/org/permission event projection, limit 1..200 |

User DTO: id, username, displayName, name, role, branchId, teamId, createdAt, updatedAt, deletedAt, historicalAccess:{view,export}, authRevision (decimal string). UUID IDs and timestamps ISO. Branch/Team DTO: id,name,createdAt,updatedAt,deletedAt, team also branchId,branchName. All user list results rank then name. Actor identity derived from Django session, never in payload. Role/admin rules from approved architecture; actual database parent/team lifecycle verified.

## Column permission command contract

GET returns `{teamId,revision,tables,agents,settings}`. Table entries have id,teamId,name,kind,schemaRevision,columns. Column catalog contains id,key,label,type,ownerTableId,readOnly,computed. Settings list is explicit records {tableId,columnId,agentId:null | UUID,mode}. Missing entries inherit team default then read. Catalog excludes deleted/purged columns/tables. In agents' table catalog each visible column has mode; no hidden column metadata and no table when all business columns hidden. Admins/super agents can read/edit business columns, not computed/read-only ones.

PUT sends action,tableId,expectedRevision (exact string), optional operationId UUID, plus:
- default: entries {column UUID: mode}
- agent: agentId + entries
- resetAgent: agentId only; removes that agent's entire table bucket
- applyAll: entries + confirmedReplaced integer (number of existing individual settings that would change, derive from current snapshot); updates all currently active regular agents, not super agents; no silent change to defaults.

Example:
```json
{"action":"default","tableId":"<table UUID>","expectedRevision":"4","entries":{"<column UUID>":"edit"},"operationId":"<new UUID>"}
```
Conflict if access revision is stale, count differs, or operation ID reused for another intent. Matching replay returns fresh authorized snapshot; no duplicate write. For historical access matching replay is accepted only if the requested flags still hold; otherwise conflict. Operation IDs optional but adapter should generate once per explicit submission for these commands. Never auto-retry ambiguous non-idempotent org commands without refreshing. Custom columns can only be set in their owning table's bucket. The server verifies team, table, active column and agent role/placement; rejects edits for read-only columns. The table permission catalog is not a row authorization proof; future row actions must call access helpers inside their own authoritative guarded command.

Stage 25 table/row commands, Stage 26 authenticated subscriptions/leases, Stage 27 full integration and data migration are not implemented by this contract.
