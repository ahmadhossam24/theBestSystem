# Stage 23 security, migration and recovery plan

Stage 23 is a development foundation, not a production deployment. Browser simulation is not secure authentication or real cross-device collaboration. Do not enter real customer data in this environment or copy browser credentials into Django.

## Trust boundaries and security review

| Risk | Required controls and next gate |
|---|---|
| Direct request with guessed ID or forged actor/role/team | Authenticate server session; resolve user/rank/placement freshly; check every read/write/export/history/preview/replay and WS subscription. Cross-team compound FKs prevent invalid references, not user access. Conceal inaccessible row/table existence. Stage 24–26. |
| Client-origin permissions, hidden field search/count/order leaks | Server projects allowed columns/destinations; whitelist filter/sort/lookup; neutral unavailable view on hidden predicate/sort; permission-safe aggregates/index pages. Revocation immediately invalidates cache and draft visibility. Stage 24–26. |
| Session theft/fixation/CSRF | Session rotation, secure HttpOnly cookie, same-origin TLS, CSRF on unsafe methods including login, rate limits, password hashing/validators, audit of account changes, logout/expiry revokes work context. Origin validation on websocket. Secure reverse proxy configured explicitly; no trusting forwarded proto from arbitrary clients. Stage 24,26,28. |
| Last director deleted or excessive grant | Singleton org lock, rank/scope checks; verify director for historical grants, transaction update plus audit, invalidate auth/access revision, enforce export implies view. Last director guard implemented with service in 24. |
| Lost update, ABA, double import, race, expiry | Transactional team number allocator, row/version/cell stamp, shared work anchor + slots, server-generated fenced token with digest and server time; compare expected versions and receipt fingerprint. Acquire/revalidate before write. Rollback no ack/outbox. Stage 25–26. |
| Data loss by archive/Trash/purge/deletion | Dataset archive and individual exclusion independent; no permanent customer-row deletion; Trash previous general membership retains date/snapshots; protected origin; column tombstones, scoped purge and history redaction. Audit explicit preview/confirmation, no deletion of active work. Stage 25–26. |
| XML/Excel/CSV abuse, formula injection, huge file | Validate size, actual file type, mapping and type vocabulary; no external links/macros execution; formulas treated/rejected by policy; preserve phone text; safe Excel cell types on export; no unauthorized row IDs/values/predicate from client. Rate/resource limits, upload storage handling. Stage 25. |
| Leaked events / logs / exports | Only metadata invalidations; no PII, token, password, hidden filter, request body in logs. Access check at read/download; short retention/temp files and secure cleanup; receipt minimal data and reauthorization. No public archive URL. Stage 25–28. |
| Redis outage, lost/duplicate hints | PostgreSQL remains durable authority. Transactional outbox committed before relay. Reconnect/poll refetch authorized revisions and recover draft deliberately, no unsafe replay. Stage 26. |
| Database credential misuse | Compose loopback only; DB/Redis internal. Secrets out of ZIP/Git. In production separate migration and least-privileged runtime DB roles, no broad DDL/TRUNCATE access, independent Redis auth/network, TLS, rotated secrets, backups encrypted. Stage 28. |
| Backup leakage / restore errors | Restrict access, encrypted offsite storage, test restoration and reconciliation in isolated environment; restore sessions/leases securely (revoke old sessions/leases, rotate secrets, invalidate revisions/resync) before real traffic. Agree RPO/RTO/retention with owner. Stage 27–28. |

Defense in depth only: the prototype PostgreSQL constraints cannot infer actor identity, enforce date eligibility on reads, authorize column projection, classify data, or enforce API limits. The database must never be exposed directly to agents. Use no public CRUD endpoints until complete service-level tests.

## Migration policy (Stage 27, not now)

1. Owner identifies real source of truth (Google Sheets/Excel or approved data export). Decide which history and legacy record numbering are trustworthy, not necessarily browser demo storage. Review permissions, secret handling, and privacy before any real data transfer.
2. Export a secure read-only snapshot and preserve original file hashes, sheet names, source IDs, dates and row-reference mapping. Do not migrate simulated local passwords or session IDs. Recreate accounts through controlled onboarding/reset in Stage 24/27.
3. Map branch/team/table names and stable legacy IDs to server UUIDs (mapping manifest in migration tool, audit/reconciliation). Preserve team row numbers where proven, including gaps; never invent origin or renumber committed row references. Set team counter to maximum imported row number; new imports allocate after it. If numbering is absent/ambiguous, prepare deterministic mapping and owner review.
4. Map schema and shared/custom keys with original ownership, types/settings and retired tombstones. Preserve text, zero prefixes, exact phone duplicates (warn only), membership and archived flags. Unknown upload provenance becomes inferred batch with documented evidence and review; unknown general entry date stays NULL + unknown source. If original upload table identity is not trustworthy, quarantine in migration review rather than create fictional origin FK. No last-update substitution or feedback classification.
5. Deduplicate migration submissions by operation fingerprint, not customers. Load in a transaction/batches with stable idempotency and mapping; validate counts and hash projections per branch/team/origin, general memberships/Trash, batches/cells/history, date windows and grant matrix. Reject unresolved cross-team relationships rather than silently repair.
6. Rehearse twice on synthetic/approved secure snapshots with access checks, reconciliation, backup and restoration; business owner approves numbers, legacy review decisions, and sample workflow. Keep prior Sheets read-only until cutover signoff. Plan downtime/one authoritative writer, final delta and rollback. Never dual-write without a written synchronization strategy.
7. Real cutover only after Stage 27 acceptance, Stage 28 security/recovery gates and permission review. No automatically destructive reset. Retention/purge/privacy and records policy must be approved; indefinite retention is not a final privacy policy.

## Rehearsal

The included backend/scripts/rehearse.py requires a development PostgreSQL account with create/drop database and local matching-major pg_dump/pg_restore. It creates new random prefixed databases, checks full forward/reverse/reapply on an empty DB, seeds synthetic rows, reverses and reapplies only 0002 with populated data, and custom-format dumps/restores to a different disposable database. It compares SHA-256 of all domain-table rows, counts, and restored SQL guard/constraint inventory. It cleans up exactly the databases it created. No persistent backup file or production DB migration is shipped.

For Docker users: normal Stage 23 acceptance is migrations + Django tests + health/readiness. The test runner needs a test database and a dev role permitted to create it. For a manual backup smoke test in a **separate, disposable development database**, PostgreSQL container has matching pg_dump and pg_restore tools. Never use real/customer data for this rehearsal. Example:

    docker compose exec db pg_dump -Fc -U operations -d operations -f /tmp/stage23-local.dump

Then create a fresh restore database with createdb, restore with pg_restore --exit-on-error and compare counts. Do not overwrite a database you need. For automated checksum rehearsal, use the script on a development PostgreSQL installation with matching local executables; the default Compose backend image deliberately does not contain DB CLI utilities. Backup retention, encryption, restoration drills and recovery of live session/lease state are Stage 28 obligations.
