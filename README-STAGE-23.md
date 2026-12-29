# Stage 23 — Django architecture and data foundation

**Install after the accepted Stage 22.1 sidebar refinement.** This patch adds the backend/ folder and a CI definition; no accepted frontend files are replaced. The frontend remains in simulation mode. No data migration or login adapter switch is performed.

## What is included

- Django project, custom user model from the first migration, PostgreSQL models and generated reversible migrations, 19 domain tables, role placement/capability checks, permanent team row-number counter, scoped database relationships, exclusive current general/Trash membership, column lifecycle, batch/archive independence, row history and per-cell mutation stamps, team view, work-session/lease structure, command receipts, revision streams and outbox.
- Development Docker Compose (PostgreSQL 16, Redis 7.4, Django ASGI/Uvicorn), environment example, exact Python package requirements, GitHub Actions PostgreSQL test definition.
- Transaction-bound primitives for team allocation and outbox invalidations; Cairo calendar and historical capability checks.
- Real PostgreSQL tests, migration and backup/restore rehearsal, API and event contracts, security and future migration plan.

Only GET /api/v1/health/ and GET /api/v1/ready/ are implemented. Django session/auth, actual org and permission endpoints, persistent business commands, and live collaboration are Stages 24–26; integration and rehearsal before real migration are Stage 27. No login or database content appears in the frontend yet, by design.

## Install locally (Windows / Docker Desktop)

1. Keep a source backup. Extract the patch at the same project root that contains the accepted Next.js app/. Do not delete or reset browser site data.
2. Open PowerShell or your terminal in the new backend directory:

    cd backend
    Copy-Item .env.example .env

Open .env and replace both placeholder secrets with local-only random strings. You can generate a random string using:

    python -c "import secrets; print(secrets.token_urlsafe(48))"

Leave DEBUG=1 for this development stage. Never commit or share .env. The PostgreSQL DB/role default to operations.

3. With Docker Desktop running:

    docker compose build backend
    docker compose up -d db redis
    docker compose run --rm backend python manage.py migrate --noinput
    docker compose up -d backend
    docker compose ps

The DB and Redis are private to the compose network. API binds only 127.0.0.1:8000. If you already have another project on port 8000, change the **host** port in compose.yaml to 8001 (keep container port 8000) and use that port in the following checks. No frontend change or CORS configuration is needed.

4. Verify from browser or PowerShell:

    Invoke-RestMethod http://127.0.0.1:8000/api/v1/health/
    Invoke-RestMethod http://127.0.0.1:8000/api/v1/ready/

Expected (JSON):

    {"ok":true,"value":{"service":"operations","stage":23,"status":"ok"}}
    {"ok":true,"value":{"database":"ready","schema":"stage23"}}

If readiness is 503, inspect migration and database logs instead of assuming data is saved.

    docker compose logs --tail=100 backend db redis
    docker compose run --rm backend python manage.py showmigrations
    docker compose run --rm backend python manage.py check
    docker compose run --rm backend python manage.py makemigrations --check --dry-run
    docker compose run --rm backend python manage.py test operations.tests --noinput -v 2

Expect 23 passing backend tests; the test database is separate from the development DB. Use a disposable development server with a DB user that can create its test database. The current frontend should still behave exactly as before, including the new sidebar and themes. Stage 23 does not ask you to create a real director via the backend or sign in using Django.

## Optional PostgreSQL inspection

    docker compose exec db psql -U operations -d operations -c "\dt operations_*"
    docker compose exec db psql -U operations -d operations -c "SELECT conname FROM pg_constraint WHERE conname LIKE 'ops_%' ORDER BY conname;"

Expected: operations tables including customerrow, customercell, uploadbatch, user, datatable, worklease, rowwork, teamview, rowhistory and outboxevent; cross-scope constraints (31 PostgreSQL-specific checks/FKs) and triggers. If you changed POSTGRES_DB/USER use your values.

**Stop without deleting DB:** docker compose down (no -v). Default volume retains database across restart. Avoid down -v, deleting volumes or rolling back initial migration on a database with important data. The migration-rehearsal script creates its own random disposable databases and is not a production backup script. See security/recovery plan for details.

## Architecture and acceptance

Read the contracts in backend/docs:
- ARCHITECTURE-STAGE23.md — data model/ERD, scope constraints, transactions, mapping, indexing and decisions.
- API-CONTRACT-STAGE23.md — explicit planned API and event contracts; health endpoints implemented only.
- SECURITY-AND-MIGRATION.md — trust boundaries, migration policy, recovery rehearsal.
- openapi-stage23.yaml — machine-readable implemented endpoints.

The backend was tested against actual PostgreSQL 16.2 locally with Python 3.12 and pinned packages; migration reverse/reapply and backup/restore checks passed against synthetic fixtures. Docker/Redis startup was not available for execution here. Run the Compose checks in your environment before accepting this stage. Review the technical decisions (UUID server IDs and migration mapping, decimal string counters in API, normalized cells, populated table deletion guard, PostgreSQL 16, cookie+CSRF auth and metadata-only event approach). No real migration, security guarantee or production deployment yet.

Next: Stage 24 — actual authentication, roles, branches/teams/users and permissions APIs, including separate historical view and export grants.
