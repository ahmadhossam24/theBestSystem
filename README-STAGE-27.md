# Stage 27 — real frontend integration and migration rehearsal

**This is the first normal Next.js workspace backed entirely by Django, PostgreSQL and Redis/Channels.** The main login, sidebar, table routes, editors, admin pages and live collaboration now use the real Stage 24–26 adapters. No customer rows, organization records, roles, user identity, session credential or lease token are read from or written to the old browser simulation. The only browser-persisted data is user-specific appearance, last selected team preference (revalidated against the server catalog), and harmless grid display preferences. Session cookies are managed by Django; lease tokens are in memory.

This package has an intentionally different installation boundary from the preceding incremental patches:

- **backend/**: incremental Stage 27 overlay on your Stage 26 backend. Keep the existing .env and Docker volumes.
- **frontend/**: **complete clean Next.js source**, independent of Docker. Do not merge it into the old simulation app directory. Old app route files could shadow the new catch-all route. Keep the entire old frontend as a separate demo/backup if desired. You can retain a separate copy of your previously accepted Stage 22.1 frontend for synthetic exercises; never point it at production data or use it as authority for a real account.
- The Stage 24–26 smoke pages remain optional diagnostic tools, not normal application routes. Do not run their server on the main application port.

## 1. Upgrade the Django backend

Copy the overlay files into your Stage 26 backend folder, respecting paths. In a PowerShell terminal in the backend folder:

    docker compose stop backend collaboration
    docker compose build backend collaboration
    docker compose run --rm backend python manage.py migrate --noinput
    docker compose up -d
    docker compose ps

No new database migration is required; Stage 27 adds a workbook-header endpoint, permanent-row lookup pagination and an offline rehearsal command. Keep your real database. Do not run `docker compose down -v` or delete the database volume.

Regression:

    docker compose exec backend python manage.py test operations.tests --noinput

Use the real director and agent accounts created in Stage 24–26. If you have never bootstrapped a database, use the original offline bootstrap command, in a development database only until deployment is approved:

    docker compose exec backend python manage.py bootstrap_director --username director --display-name "Director"

## 2. Set up the separate frontend folder

1. Stop your existing frontend dev server. Rename/copy that frontend to a backup folder; **do not overwrite its existing app/ with these files**.
2. Extract the new package's `frontend/` into a fresh separate folder (e.g. `operations-frontend-real`). This includes package.json and package-lock.json. No dependency installation inside the backend container.
3. In its own PowerShell terminal, with a supported Node.js version (tested with Node 24; Node 20+ recommended), run:

       npm ci
       npm test
       npm run dev

4. Open **http://localhost:3000** (or http://127.0.0.1:3000). Sign in with the SAME real username/password you created in Django. The frontend defaults to talking to the host's Django port 8000: its local server proxies API and WebSocket routes on the browser origin preserving Host and Origin for CSRF. No CORS relaxation and no client-side server password required. If your backend exposes another **local** port, set e.g. `$env:OPS_BACKEND_PORT="8001"` before npm run dev. Optional frontend port: `$env:PORT="3002"`.

For a local production-mode build (not a public deployment):

    npm run build
    npm start

Keep both the backend/collaboration services and frontend running. The dev proxy is explicitly loopback-only and HTTP; Stage 28 must configure TLS, host allowlist, reverse proxy, WebSocket routing, secure cookies, CSRF, backup/recovery, rate limiting and monitoring. Do not publish the development proxy on a public interface.

## 3. Main workflow

- Home / All tables lists currently authorized tables. Director/branch admin selects scope; the old table is immediately removed, table list loads with a spinner, and only authorized tables of the new team appear.
- The sidebar uses the approved Stage 22.1 groups/palette; Appearance is a main navigation item. Six previously approved themes apply per account. Organization setup, users, historical grants, permissions, table/column lifecycle, export and Trash use real API commands.
- Grid displays authorized columns and server-paged rows (10, 50, 100, 200). Click/Shift-click or Shift+arrow selects cells; Ctrl/Cmd+C or Copy cells copies only projected values on the displayed page. Enter/F2 or double-click acquires a real editing lease first; row-level ownership is visible. Keyboard navigation and cell-selection ranges are page-local in this real integration. Page changes, sort, and exact permanent-number lookup are server-backed. The actions column and row reference stay sticky horizontally. Personal filters, sort and dataset-origin projection are independent of published Team Working View. To apply a filter, select its field/operator and value; choose exact/in/empty rather than contains for choices. Team view can be Prioritize or Focus. On live updates while working or editing, existing displayed row identities are anchored and reloaded with current authorized values; click Apply latest order or explicitly change view/page to reorder. The server may still remove now-ineligible rows or columns, regardless of anchoring.
- Start Working / Copy & Work reserve the underlying row (not phone number), one current reservation per actor, no automated assignment. If clipboard access fails, the reservation remains; copy manually. When you refresh, the login persists and your existing reservation appears in the global work banner. Explicitly click **Recover reservation** to replace its prior token, or recover then release. Same-login recovery deliberately fences another tab using that login. Another independent login cannot take over your lease; wait for expiry or release from its original session. Edit locks are separate; recover/release a stranded edit lock as appropriate. Successful logout releases that login's leases.
- Drafts are retained in active tab memory while disconnected. No unsafe save is sent deliberately offline; if the response is ambiguous, review the latest authorized value and acquire a new editing lock before explicitly saving. Drafts are intentionally not persisted to localStorage/IndexedDB (customer confidentiality); a hard reload/closing a tab loses the unsaved draft. Navigation prompts before intentionally discarding. A row/column that becomes unauthorized is removed. The earlier simulated reload-draft behavior is not a promise in normal real mode; hard-reload recovery refers to **reservation ownership**, not unsaved text.
- Finish & Next releases, re-evaluates current authoritative server order, and selects next available row, without automatically reserving or assigning.
- Undo is for the last confirmed own cell edit within the open workspace; Django independently validates history, current lease, per-cell mutation stamp and version. Not a cross-operation or general history rollback.
- Upload .xlsx: choose workbook, choose worksheet, map header names to authorized editable columns, review duplicate/format warnings, confirm. The server caps a workbook at 1.5 MB / 1,000 rows and rejects formulas/error cells. Excel numbers that already lost leading zeroes cannot be reconstructed; use text/masks. Import carries current upload date; old records require reviewed migration, not normal import.
- Select rows for Transfer (including retransfer to General), Send to Trash (only general membership), Admin Bulk choice edit or Archive. Preview/confirm is in a centered dialog; no top-of-page confirmation lost below the fold. Whole batch archive and individual row archive are independent of general destination. Active work blocks archive/bulk; transfer by reservation owner is allowed only after editing has stopped. Trash is recoverable by admins. The normal date window is strict current and previous calendar months in Cairo; historical viewing/export is separately granted by Director only; no old data is removed.
- Export matching / export selected produces the XLSX from the backend, not browser rows. A historical-view-only admin cannot export historical records. The Director's historical checkbox is available; default export remains the normal two-month window.
- A requested historical/archived history link may require a historical view grant; this is intentionally enforced by the server.

## 4. Migration rehearsal (do NOT use production customer data yet)

See `backend/docs/MIGRATION-STAGE27.md`. We do not have your actual Google Sheets, Excel files, legacy IndexedDB export, exact history or approved cross-team mapping. The automated rehearsal creates synthetic records on a disposable DEBUG database only. **No production data has been migrated.**

If you want to reproduce the synthetic fixture, use a wholly separate empty development database/compose project and verify its name/volume first. The fixture explicitly refuses to seed a database with users or teams. Do not run it on your existing Stage 26 database.
 
    docker compose exec backend python manage.py shell -c "from scripts.stage27_fixture import seed; seed('/tmp/stage27-manifest.json')"
    docker compose exec backend python manage.py rehearse_migration /tmp/stage27-manifest.json
    docker compose exec backend python manage.py rehearse_migration /tmp/stage27-manifest.json --apply --confirm-disposable
    docker compose exec backend python manage.py rehearse_migration /tmp/stage27-manifest.json --apply --confirm-disposable

The first command creates a new synthetic organization and manifest. Dry run rolls back all manifest writes. The second invocation with apply writes only in a disposable DEBUG database; repeating the exact operation returns its receipt. Synthetic passwords and example accounts in the fixture are for testing only. Do not enable the fixture or its credentials in deployment.

## 5. Manual acceptance gate before Stage 28

Use real accounts in independent browser profiles (normal/incognito, or separate browsers). For each check, wait for the requested team/table to load.

1. Login as director, branch admin, team admin, super agent, regular agent. Verify the actual role menu. Change director/branch team while inside a table: old table closes, new scoped table list loads, no old table data remains. Try a foreign table URL and verify unavailable.
2. Open the same dataset as two agents. Start Working / Copy & Work on row #344. Verify other agent sees owner without refresh, cannot reserve same row. Try a duplicate phone row with different ID. On owner reload, recover, switch to Personal View, edit a permitted cell, check lock name and live value in the other browser. Verify assignment is still manual. Finish & Next releases, selects next, does not automatically reserve. Logout must release working sessions; same login recovery requires explicit action.
3. During reservation publish Focus then Prioritize as admin. Other agent sees update without full-page refresh. Owner's displayed order should hold until Apply latest order, but values/permissions update and personal view remains accessible. Revoke a column permission while concurrently viewing/editing and confirm hidden data is removed. Try saving after reconnect only with review and new lock.
4. Real upload preview, duplicate warning, confirm. Test row numbers after filter/sort/page, page size, sticky Actions, range copy, history links. Check phone leading zeroes and theme change.
5. Transfer+retransfer as agent, send general member to Trash, confirm dataset record remains. Restore in Team Trash. Archive upload batch and selected rows, ensure general memberships remain; block archiving active work. Restore batch, verify individual exclusions preserved. Test old date cutoff and historical viewing/export grants, including historical view without historical export. Test Excel downloads.
6. Admin creation/update/deactivation of branches/teams/users, table/column lifecycle, recoverable deletion/purge, team/default/individual permissions and Apply to All. Explicitly review destructive confirmations.
7. Simulate network loss with browser dev tools while typing. Draft stays in memory, save is paused, reconnect then explicitly review, do not hard reload until saved or intentionally discarded.
8. Verify synthetic migration report before planning any actual data import. Confirm exact production mappings and archival/Trash evidence with owner. Keep source files unchanged and do not dual-write.

The server-side invariants are covered by the automated PostgreSQL regression suite; browser smoke is a subset, not a guarantee of full UX parity. The Stage 27 UI is a new server-paged integration retaining the accepted design and core custom-grid interactions, not a pixel-for-pixel copy of the Stage 22.1 simulation. Full workflow manual approval remains necessary. The old demo and separate diagnostic pages are not alternate real production modes.

## 6. Next stage

Stage 28 is production readiness and controlled pilot, not automatically customer go-live. Review real data mapping and migration report first; complete deployment security, actual workload/pilot acceptance, backup/restore, monitoring, retention, cutover and rollback. Keep old Sheets intact/read-only once cutover is approved. 
