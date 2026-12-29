# Stage 26 verification results

Executed with real disposable PostgreSQL 16.2, Redis 6.2.14, Python 3.12 and pinned Django/Channels/WebSocket dependencies, two Uvicorn workers, a separate dispatcher process, the actual Node loopback HTTP/WebSocket proxy, and headless Chromium (independent browser contexts). Synthetic accounts and customers only. The supplied Docker Compose uses Redis 7.4; Docker Compose itself was unavailable in this environment. No user database or actual customer record was accessed or included.

## Automated regression — passed

- **96/96 PostgreSQL backend tests** in the final run (22.524 seconds; 76 prior + 20 new Stage 26). All database test fixtures created and removed by the test runner.
- Django system checks: passed. Migration drift: no changes detected. No new migration; existing Stage 25 migration current.
- **12/12 Node adapter tests** (seven existing and five new): real route wiring, authenticated command shapes, acquire-before-copy/version check, clipboard fallback, Finish & Next not auto-reserving, authorized-row anchoring and revision-based reconnect/gap/revocation. HTML inline module syntax checked.
- New backend coverage: single reservation per actor across teams/logins, two clients racing the same row, duplicate phone rows separately reservable, edit without reservation, reservation token prerequisite for edit, current session recovery and old token rejection, independent edit and reservation release, expiry and fencing after takeover, expiry marker even without a running dispatcher, stale row version, underlying identity across dataset/general membership, own reservation transfer and other-user conflict, archive blocking on all active work, Next available/skipped rows, Undo other-cell changes and same-cell change-away/back conflict, logout release, permission removal and hidden snapshot redaction, cross-team denial, Focus publication while reserved, receipt/outbox redaction, different-team lock independence, transaction rollback/no event and failed dispatch retry.

## Actual two-browser acceptance — passed

Two separate Chromium browser contexts (real cookies, CSRF, PostgreSQL rows), connected via the real loopback proxy to two Django workers and Redis. Browser automation did not use mock timers/network or bypass API authorization.
1. Agent A reserved row #1; Agent B saw the named owner and disabled conflicting action without refresh. Both independently reserved distinct rows with the same phone.
2. A acquired edit lock, saved a cell, B saw the saved value automatically. A used Undo and B saw the reversal automatically.
3. A refreshed, recovered same-login reservation explicitly, then used Finish & Next; row #2 selected and not auto-reserved.
4. Admin published Focus while an agent held a nonmatching row. Other browser saw the new focused count; active workspace deferred disruptive reorder and supported Personal View while reserved.
5. Agent typed a draft, browser went offline, Save disabled, other browser saw no unsafe write. After reconnect the draft was retained and explicit Save updated the other browser.
6. Final run captured 37 real neutral WebSocket messages (only type/revision), no page JavaScript errors, and inspected the rendered compact test workspace screenshot. Final UI is a separate real acceptance page, not the normal Next.js spreadsheet.

## Actual HTTP / WebSocket fault and authorization tests — passed

- Independent signed-in clients received actual pushed invalidation through Redis/Channels with two Uvicorn workers; first reservation request → peer notification measured **328.0 ms** on final run (earlier run 437.9 ms). This is a sample, not a latency SLA.
- Actual WebSocket denied anonymous, wrong-origin and cross-team subscriptions. Logged-out open socket closed on next heartbeat/auth check; verified new login cannot recover the old login's token.
- Real database save/Undo, duplicate-row reservations, refresh recovery/token fencing, Next Available, and published Focus checked by actual HTTP request and authorized re-query.
- Stopped the disposable Redis process while backend remained online. PostgreSQL safely accepted and released a valid reservation; HTTP opaque marker detected the missed notification. Restarted Redis, fresh authorized socket got current revision, new committed invalidation was received. Durable outbox retries tested separately and in the actual worker.
- Stopped and restarted **both Django worker processes** without removing PostgreSQL or session state. Valid cookie session and unexpired owned reservation persisted; original current token successfully renewed and released.
- Every business data change and durable invalidation is committed together; rollback cannot publish success. Redis delivery is a recoverable hint, not database mutation authority.

## Query and burst measurements

Synthetic dataset, three stored cells per row; page size 50. Local Django test client + real PostgreSQL, median of three runs including CSRF/auth; 25 SQL statements per request (includes advisory lock, authorization, work projection). Broad search is now one permission-filtered stored-cell semi-join instead of one correlated value lookup per authorized stored column per row. Computed column projection rules are unchanged.

| Active rows | Default page | Broad text search | Feedback exact filter + Name sort |
|---:|---:|---:|---:|
| 5,000 | 59.0 ms | 73.8 ms | 72.5 ms |
| 20,000 | 57.9 ms | 100.0 ms | 176.1 ms |

Stage 25 observed 157.1 ms / 1,304.9 ms / 357.1 ms respectively at 20,000 rows on a previous disposable environment; measurements are indicative, not a strictly controlled before/after performance guarantee.

### 20 independent agents, same team and 20,000-row table

Actual two-worker Django HTTP API through the Node proxy, 20 authenticated clients, simultaneous burst. Each read page, reserved its own different record, acquired edit lock, saved a note, released edit, finished. 120 successful HTTP commands including 20 saves; each measured call includes CSRF retrieval if required. Wall-clock burst elapsed 7.89 seconds. Login time excluded. Dispatcher and Redis were active, but this burst did not include 20 concurrent WebSocket browsers (two-browser test above was real).

| Operation | Median | p95 | Max |
|---|---:|---:|---:|
| Query page | 1,358.8 ms | 1,561.2 ms | 1,601.1 ms |
| Reserve | 1,347.1 ms | 2,005.2 ms | 2,243.4 ms |
| Edit lock | 1,461.8 ms | 1,540.0 ms | 1,678.8 ms |
| Save | 1,328.4 ms | 1,482.5 ms | 1,508.4 ms |
| Release edit | 1,141.4 ms | 1,290.4 ms | 1,331.2 ms |
| Finish | 892.0 ms | 1,035.7 ms | 1,184.3 ms |

No conflicting reservation or failed write in this distinct-row burst; race tests separately established correct rejection for contested rows. Unrelated-team write/read guard test passed. Same-team operations still serialize for coherent membership/version/permission snapshots, and same-team burst latency is measurable. Production thresholds, representative concurrent open WebSocket count, realistic agent calling cadence, long imports, memory/connection limits, monitoring and reverse proxy must be validated at Stage 27–28.

## Not claimed

- Full normal Next.js grid integration/migration: Stage 27.
- Docker Desktop/Compose runtime, Redis 7.4 specifically, production TLS/proxy, full team online presence roster, admin force release, or production capacity/SLA: not verified or deferred.
- Offline drafts intentionally retained only in active tab memory. Closing the tab/reloading loses unsaved text; same-login reservations can be explicitly recovered until server expiry. No localStorage token, no automatic offline writes.
- Existing production dashboard/sidebar/theme/grid workflows remain in simulation until Stage 27. Real browser acceptance above is for the separate Stage 26 test page. Run the manual acceptance steps against your own local Compose environment before proceeding.
