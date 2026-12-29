# Stage 23 — validation results

Tested with Python 3.12.16, pinned backend dependencies, and an actual disposable PostgreSQL 16.2 instance. All database fixtures were synthetic. No customer records were copied or migrated.

## Accepted frontend baseline

The original project and accepted patches through Stage 22.1 sidebar refinement were reconstructed. The existing sidebar (222 checks), theme hotfix (94 checks), Stage 22.1 scenario groups (9), and accumulated regression suites passed. No frontend source was changed in this stage.

## Backend

- Django system check: passed, no issues.
- Migration drift check (`makemigrations --check --dry-run`): passed.
- PostgreSQL test suite: 23 tests passed, 0 failures (final run: 3.463 seconds). The test database was destroyed on completion.
- Coverage includes concurrent allocation without duplicate team row numbers; immutable identity and original batch metadata; team isolation and cross-team database references; independent batch archive and Trash membership; exclusive current general-table/Trash placement; Cairo month boundaries; historical grant constraints; row reservation/edit lease structure and competing owners; command receipts; atomic revision/outbox rollback; readiness and response envelopes.
- Python compilation, pinned dependency resolution and YAML parsing: passed.
- Actual Uvicorn ASGI HTTP smoke: health returned 200; readiness returned 503 before migrations and 200 afterwards; unimplemented tables API returned 404 as expected.

## Migration and recovery rehearsal

- Empty database: forward migration, full rollback, reapply — passed.
- Populated synthetic database: reverse and reapply the PostgreSQL invariants migration without losing domain records — passed.
- PostgreSQL dump and restore into a separate disposable database — passed. Backup size 158,309 bytes.
- Restored schema: 31 additional PostgreSQL constraints and 15 guard triggers.
- All 19 domain table counts and canonical record checksum matched. Fixtures included two teams, five customer rows, three batches, six synthetic users (unusable passwords).
- Matched SHA-256: `be7c955e3d9a0c2c8e19488c021a454422fb6abfd674d87972ac4cffed896173`
- Disposable rehearsal databases and backup removed.

During development an attempted rollback of an obsolete, unreleased migration draft failed. The final test and rehearsal used fresh databases and passed; there is no released backend migration to amend.

## Remaining local acceptance

Docker/Redis container startup and GitHub Actions were not executed in this environment. Run the Compose steps and tests in README-STAGE-23.md before acceptance. No real business/authentication endpoints, frontend adapter switch, WebSocket collaboration, production deployment or real data migration is included. These are later-stage tasks.
