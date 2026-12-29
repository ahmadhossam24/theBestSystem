# Stage 25 — Persistent data and lifecycle APIs

Incremental upgrade **after Stage 24**. The archive has two independent source folders: merge the contents of `backend/` into your Django backend folder, and `frontend/` into your separate Next.js frontend folder. Do not move the frontend into the backend container. Keep your existing environment settings and database volume.

## What is now real

- Team-scoped tables, shared/default and custom column schemas; recoverable column deletion and restoration with original access settings; confirmed irreversible purge with historical values redacted.
- PostgreSQL-backed row identity and server-side filtering, search, sorting, page size (10/50/100/200), permanent number lookup, and projected row history. Default row order is ascending permanent number; sort Upload date descending for recent uploads first.
- Atomic mapped-row and XLSX imports, duplicate phone warnings (not rejection), persistent batch identities, text-preserving phone values, committed row numbers and immutable request receipts.
- One shared customer record across dataset/general memberships, confirmed transfers and retransfers, general-only Trash, recovery, archive/restore of whole upload batches and individual dataset rows. Dataset rows remain visible after transfer unless archived or expired.
- Cairo current and previous calendar month window for active table membership; old records retained. General date scope uses date entered the current general table. Director can view/export all dates, branch/team admins need separately granted historical view/export access. Recent archive management is available to scoped admins without historical permission.
- Team working views (Focus/Prioritize), personal queries independent, publication revision checks, hidden or changed predicate protection, and persisted audit entries.
- Server-enforced row/schema version checks and edit-lease validation, with no public lease acquisition yet. Import/transfer/bulk/archive/Trash restore/purge use server-signed previews and exact-intent confirmation.

**Stage boundary:** The normal Next.js spreadsheet remains the accepted simulation; the separate test workspace is wired to the real Django API, not a second simulated data store. The new `djangoDataClient.mjs` adapter covers the persistent API. We intentionally do not switch the normal grid to a partial mix of real and simulated authentication, rows, locks or views. Stage 26 adds authoritative leases, live synchronization, reconnects and Undo; Stage 27 switches the normal UI and rehearses migration. At this stage there is no automatic cross-device refresh, normal individual cell editing, Start Working/Copy & Work/Finish & Next, or automatic live reordering from the real database. The edit endpoint refuses writes without a valid server-issued lease; tests exercise it using controlled database fixtures. Bulk choice edits are already operational for admins. Use manual Refresh in the test workspace.

## 1. Update Django

In your backend directory with Docker Desktop running, back up the source and disposable dev database, then merge the backend files while keeping your current `.env` and PostgreSQL volume.

```powershell
docker compose stop backend
docker compose up -d db redis
docker compose build backend
docker compose run --rm backend python manage.py migrate --noinput
docker compose up -d backend
docker compose ps
```

Stage 25 adds migration `operations.0004_customerrow_row_dataset_number_ix_and_more`. It adds query indexes; earlier migrations are unchanged. The build installs the pinned Excel dependencies. Do **not** run `docker compose down -v`.

Verify:

```powershell
docker compose run --rm backend python manage.py check
docker compose run --rm backend python manage.py makemigrations --check --dry-run
docker compose run --rm backend python manage.py showmigrations operations
docker compose run --rm backend python manage.py test operations.tests --noinput -v 2
```

- http://127.0.0.1:8000/api/v1/health/ → stage 25
- http://127.0.0.1:8000/api/v1/ready/ → ready, schema stage25
- Reuse your Stage 24 real director and organization. A fresh installation can use `bootstrap_director` as described in README-STAGE-24.md. There are no bundled accounts or credentials.

## 2. Start the frontend API acceptance workspace

Merge the **contents of frontend/** into your existing separate frontend source folder. The patch adds/updates only the real adapter and local acceptance pages/tests. It does not replace the production UI or modify npm dependencies.

In that frontend folder:

```powershell
node --test stage24-smoke/*.test.mjs
node stage24-smoke/server.mjs
```

If your backend uses a different host port, set `$env:STAGE24_BACKEND_PORT = "8001"` before starting (replace 8001 with your port). Open http://127.0.0.1:3001/, sign in with your real director account, then click **Stage 25 data workspace** or open http://127.0.0.1:3001/stage25/ in the same browser. This test server is loopback only. It forwards real API requests to Django with the Stage 24 session and CSRF; it is not a production deployment server. A normal Next.js dev server may still run on port 3000 independently.

## 3. Manual acceptance sequence

Use **synthetic data only**, not actual customer records. The test page deliberately exposes raw previews to make verification easy. For advanced commands use the API command panel on the account management page (relative routes under `/api/v1/`) and API-CONTRACT-STAGE25.md.

1. Select your test team. Create a Dataset (e.g. "Leads") and a General table ("Accepted"). Switch between them and between teams; the rows/counts must be scoped to the selected table. Reload; objects persist.
2. In Leads, preview these mapped rows:
   `[{"name":"Customer One","contactPhone":"0012345","feedback":"Accept"},{"name":"Customer Two","contactPhone":"0012345","feedback":"No Answer"},{"name":"Customer Three","contactPhone":"0098765"}]`
   Verify duplicate warning, then Confirm. They must all appear. Repeat with a small XLSX containing Name and Phone headers and text-formatted phone values; use the displayed mapping `{"name":"Name","contactPhone":"Phone"}`. Confirm. No automatic Agent assignment.
3. Search Customer One, filter exact Feedback=Accept, sort by Name or Row number, and change page size. Refresh with no search/filter; permanent numbers must not change. For pagination import over 50 synthetic rows or select page size 10. Verify the same row number via the lookup endpoint. In a second team the sequence is independent.
4. Select one dataset row, choose Accepted, Preview transfer and confirm. Open Accepted and verify the row number and values match. Return to Leads: the row remains and its Current destination is Accepted. Transfer again to the same destination: no duplicate and no date reset. Try a different general table if available. 
5. In Accepted, select the transferred row, Preview Trash, confirm. It disappears from Accepted but remains in Leads, with Current destination Trash. Choose Team Trash; as a director, select and restore, then confirm. Verify the original number and general entry timestamp are preserved. Trashing does not delete customer data.
6. In Leads, select one row, archive and confirm. It disappears from active rows and appears in Archived dataset (current window). Restore it. Click Upload batches, select the batch, Archive batch, confirm; verify its dataset rows disappear but Accepted is unchanged. Reload batches, restore batch; individually archived rows remain independently excluded until restored. If an archive workspace lists a batch-archived row, use Restore batch rather than Restore selected unless it also has the individual exclusion flag.
7. Export XLSX from active view and from a selection. Verify row numbers, leading zeros, selected scope, and no unintended formula execution. By default the workspace exports current-window records. Historical mode requires an authorized director/admin; its export additionally checks historical-export permission.
8. With the API command panel, create a shared or custom column, import its value, soft-delete, restore and check its value and hidden permissions return. Test purge on a different synthetic column only. Publish Focus for Feedback=Accept; switch workspace to Team View then Personal View. Publish Prioritize and compare order. Test stale publication revision.
9. Sign in as a different permitted agent through the account page. Verify scoped table/row visibility, team and personal views, hidden column exclusion, no import/export or Trash-management panel access; they may move an authorized general row to Trash. Verify direct requests to another team fail even with a known ID. For the director grant historical view without export to a test team admin, check historical query works while all-dates export fails; grant export then revoke both. See Stage 24 permission tests.
10. Test preview conflict: preview an import/transfer, then make a conflicting authorized mutation through another test client, and confirm the original preview. Expect conflict; refresh, preview and explicitly confirm again. Do not override by using stale tokens.
11. Stop/restart backend without deleting volumes; sign in and refresh. Check rows, batches, row numbers, Trash and team views persist.

The test workspace intentionally does not reproduce the full grid UI (clipboard, sticky columns, reservations, column chooser, full filter menu, keyboard navigation, themes, live state). Those existing approved frontend experiences remain independent until integration. The API exposes full schema/column configuration, history, row lookup, bulk updates and published views even where this smoke UI uses the API console instead of full visual controls.

## 4. Conservative choices and limits

- Preview expires after 120 seconds, is tied to the exact intent, authenticated session, current team revisions and date window. A concurrent update to the same team can invalidate a preview even when a selected row did not change; review again rather than blindly retrying. Use unchanged operation UUID on ambiguous responses. No unsafe writes or automatic retries.
- 1,000 imported records per request; 1.5 MB compressed XLSX, 200 source columns, 30 MB uncompressed ZIP, 4 MB JSON request settings, 4,000 characters per cell. Formulas/error cells in mapped imports are rejected; paste values before uploading. Numbers with explicit Excel zero masks retain leading zeros. Excel cells saved as numbers without a mask cannot recover zeros already lost in Excel; warnings are reported. Choose text-formatted phone columns. 
- Explicit row selections up to 1,000; batch archive up to 100 batches and 5,000 affected rows per command. XLSX exports are capped at 20,000 rows, 500,000 cells and 20 million stored text characters per request; use filters or smaller selections. Limits protect this synchronous development API; larger asynchronous jobs can be designed after capacity testing.
- Tables with retained rows/batches cannot be deleted or change type. Recoverable columns keep original permissions; user role/team changes still clear obsolete grants. Purge removes column values and redacts matching row-history values, not old backups or externally downloaded files. Review retention policy before production.
- Text sorting is case-insensitive PostgreSQL lexical order with blanks last; row number sorting is numeric. Browser natural numeric collation for arbitrary text, multi-device UX, full historical/custom dataset filter UI and date-range export controls will be reconciled in Stage 27. Team-view defaults are explicitly selected in the smoke UI; personal controls never write the shared view. If a predicate is unavailable, use Personal View and ask admin to republish. Invalidated definitions aren't silently broadened.
- Commands currently use the conservative existing singleton organization transaction lock for coherent permission, schema and row snapshots. This can serialize unrelated teams and is not a production concurrency benchmark. Stage 26 must move to authoritative per-row work coordination and measure realistic multi-worker load. Ordinary cell writes require valid edit and, if applicable, reservation lease tokens; transfer/archive/bulk conservatively block any active work in affected rows until release.
- Development only. No production data migration, real-time Redis/Channels subscription, offline write replay, full browser UX acceptance, or production capacity guarantee in this stage.

See `backend/docs/API-CONTRACT-STAGE25.md` and `STAGE-25-TEST-RESULTS.md`. After the manual tests pass, proceed to Stage 26 — authoritative row leases, reservation recovery and live synchronization.
