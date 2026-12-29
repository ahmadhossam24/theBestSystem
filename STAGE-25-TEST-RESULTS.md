# Stage 25 verification results

Executed against an actual disposable PostgreSQL 16.2 database using Python 3.12, the repository's pinned Django stack, and Node. Synthetic test data only. No user or production data was written to the supplied source or delivered as database contents.

## Automated regression — passed

- Django: **76/76 tests**, 42.240 seconds (23 Stage 23, 28 Stage 24, 25 Stage 25). Database-created/test database destroyed. System checks passed, no migration drift.
- Frontend: **7/7 Node adapter tests** (four Stage 24 and three Stage 25). Inline stage25.html module passed Node syntax check.
- New coverage includes PostgreSQL import atomicity/parallel preview conflict and serialized sequence allocation, stable row number, duplicate warnings, permission-aware query/search/filter/sort/page/lookup/history and computed labels, current/previous calendar month policy, direct general import, transfer/retransfer/Trash/restoration, row/batch archive independence, history/export grants, XLSX leading zeros/formula safety, recoverable deletion/restore of hidden permissions and irreversible purge/redaction, view publication and unavailable dependencies, cell version/lease/session checks, bulk/active-work guards, username assignment repair and idempotency.

Exact commands for local regression are in README-STAGE-25.md.

## Real HTTP + real JavaScript adapters — passed

Through the actual Stage 24 smoke proxy and Stage 25 data adapter:
- Real sign-in with cookie + CSRF; generated branch/team and dataset/general schemas.
- Previewed and committed duplicate-phone import; server query and lookup by permanent number.
- Transfer → general → Trash → restore, same original row reference.
- Downloaded XLSX result (verified XLSX ZIP signature); published Focus, checked filtered count; archived batch, queried archive, restored.
- Created/signed in as agent; team view query available, export and import denied; real logout invalidated session.
- Verified /stage25/ HTML and new data adapter were served through the actual loopback proxy.
- The full browser visual/manual workflow is not exercised by the automated HTTP smoke. The HTML module was syntax-checked; please run the manual acceptance checklist.

## Migration and recovery rehearsal — passed

On uniquely named disposable databases only:
- All migrations forward; reverse to zero on an empty database; forward again.
- Synthetic populated fixture (2 teams, 5 rows, 3 batches) reverse to 0001 and reapply latest, including 0004 indexing migration: identical domain table counts and fixture SHA-256.
- Actual pg_dump/pg_restore: 160,975-byte synthetic dump, restored 31 extra constraints and 15 guard triggers. Matched SHA-256: edc5946bcaf3d1b644e59b53cc103bf402328bce7995c5df4023a5fea735f5a3.
- Rehearsal databases removed.

## Query measurement

Synthetic dataset with three stored cells per row; page size 50, local Django test client and real PostgreSQL. Each median from three runs including the authenticated query and CSRF fetch. Some backend regression work was running concurrently on another DB on the same host. Each reported query had 21 SQL statements, including auth/CSRF. This is a development observation, not a production SLA or concurrency benchmark.

| Retained active rows | Default page | Broad text search | Feedback exact filter + Name descending sort |
| ---: | ---: | ---: | ---: |
| 5,000 | 99.7 ms | 359.7 ms | 229.8 ms |
| 20,000 | 157.1 ms | 1,304.9 ms | 357.1 ms |

Broad cross-column substring search uses permission-filtered SQL projections; it costs more than a normal page query. Search/index strategy and lock contention need a realistic multi-agent benchmark and optimization before production. Stage 25 commands retain the conservative global organization transaction lock. New indexes include team/origin and team/general row number paths; no production deployment or migration has been performed.

## Not verified / deferred

Docker Compose and Redis containers were not executed here; no actual WebSockets, multi-worker lease acquisition/renewal/reconnect, automatic row updates, Undo, production TLS, or real browser visual acceptance are claimed. Stage 26 is the authoritative collaboration gate; Stage 27 reconciles the normal UI with the backend, tests independent real browsers and rehearses data migration. The smoke page is not the production spreadsheet. Use synthetic records for acceptance.
