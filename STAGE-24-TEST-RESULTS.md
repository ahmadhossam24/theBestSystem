# Stage 24 verification

All testing used disposable synthetic records. The user's real customer data and Stage 22.1 simulation storage were not modified.

## Automated checks
- Python 3.12, the unchanged pinned Stage 23 dependencies, actual PostgreSQL 16.2.
- Django system check and makemigrations --check --dry-run: passed.
- Final full backend suite: 51/51 passed (11.244 seconds), including 23 Stage 23 regression tests and 28 Stage 24 tests.
- New coverage: CSRF including anonymous login and hostile Origin; normalized login and generic credentials failures; session rotation, expiry, logout/replay, deletion, restoration, placement change and password-reset revocation; shared throttle counters; real password hashing; initial director race; concurrent director deletion; all five roles and scope; rank/placement boundaries; reserved usernames; dependent-data deletion blockers; separate historical view/export grants; permission inheritance/override/reset, stale confirmation, apply-all, custom column bucket, hidden table and cross-team isolation; scoped audit and outbox; idempotent access commands; default DRF authentication validates live WorkSession.
- Node 4/4 adapter tests passed (CSRF, server failures, network errors, no simulation fallback or automatic write retry).
- Python compilation and Node syntax checks passed.
- Actual Uvicorn + independent Node frontend proxy + JavaScript adapter smoke: passed. Real login, CSRF, cookies, branch and team creation, user creation, role-scoped list, protected deletion and agent enforcement, logout. Initial startup readiness retries were expected while the two processes started. No browser visual interaction test.

## Migration / recovery
- Stage 23 schema upgraded to 0003 with existing synthetic branch/team records preserved.
- Empty DB forward/full rollback/reapply passed.
- Populated synthetic DB rollback to 0001 and reapply latest passed.
- PostgreSQL separate-database dump/restore matched all 20 operations table counts including the empty new throttle bucket table; 31 extra constraints and 15 guards; backup 160,250 bytes; canonical SHA256 867d61ecbe20403d3e534d10b1c3813e88c19583c40f6a9dde4f8c7619c74a2c. All disposable rehearsal databases removed.
- In development a docstring edit caused a startup syntax error; corrected before final run. One CSRF expectation on the unknown public bootstrap route was adjusted to test 404 after supplying valid CSRF (without it, CSRF correctly yields 403). Final suite passed.

## Remaining local verification
Docker Desktop/Redis and CI execution unavailable here; run the provided Compose commands locally. Main frontend source remains unchanged; separate adapter + smoke UI implemented and real API exercised via a Node client. Normal app auth/org switch deferred to the next data integration stage to avoid mixing real and simulated state; a deliberate deviation from the initial Stage 24 roadmap. No production deployment/TLS, WebSocket/lease enforcement, real table or row mutation APIs, or actual customer-data migration.
