# Stage 27 reviewed data migration rehearsal

## Scope and safety

This feature is an **offline Django management command**, not an online endpoint, and its apply path requires both DEBUG and the explicit `--confirm-disposable` flag. Stage 28 must design a reviewed production cutover. Do not import from arbitrary browser localStorage or infer the contents of Google Sheets. Original files remain untouched. No real source files were provided. An operator must first reconcile source sheet structure, determine stable source keys and resolve ambiguous identity and timestamps with the business owner.

### Mapping process

1. Make immutable source exports of each dataset, general table, archived batch and Trash sheet; get operation history if it exists. Retain originals, record file hash and export date. Preserve phone columns as text; numeric Excel cells may already have lost leading zeros — never guess the lost digits. 
2. Record the source team, branch, dataset origin, batch/upload evidence, destination and Trash evidence. A source row that appears in multiple views must map to a single underlying customer row only when the stable source identity establishes that relationship. Duplicate phone numbers **are not** record identities. Ambiguous matches stay separate and are reviewed rather than merged.
3. Create/map actual Django branches, teams, tables, columns, users using the admin UI/API. Use exact UUIDs. The manifest expects target team/table/column/user IDs and a specific active director ID, not labels. Record the mapping file separately. 
4. Timestamps must be verified timezone-aware ISO 8601 strings, e.g. `2026-12-15T10:00:00+02:00`. For unknown upload/general-entry dates provide JSON null (not “now”). Unknown dates are retained in authorized historical views only. For archival/Trash, verified timestamps and mapped actors are mandatory; do not invent them. Resolve uncertain archival/Trash evidence before apply. 
5. Existing verified team row numbers are optional decimal strings; preserve only if no conflict and strictly above team's existing high water. If missing, allocate deterministically after the highest supplied number/current high water; record sourceKey → rowId/rowNumber mapping. For separate team/segment manifests, use stable, collision-free source keys (not customer names/phone numbers). Keep the same operationId and payload across retries. Avoid any overlap between segments; repeated migrated source row keys in the same team are rejected.
6. Supply verified historical events only, with explicit mapped actor/table/column and timestamp plus before/after when known. They are imported as `legacy.<type>` history records (not undoable live edit events); provenance event records the actual migration action. Do not fabricate old events. New legitimate cell mutations/Undo use authoritative history normally.

## Format: operations-reviewed-v1

Strict JSON, unknown keys rejected. Limit 32 MB manifest, 1–1000 nonempty batches, 10,000 rows per manifest; 100 cells and up to 100 history events per row. Same-team active target mappings only; cross-team and computed/purged columns rejected. Legacy choice text is preserved even if the current choice list differs (review orphan choices). All cell content must be JSON strings, including phone. Source keys are stable opaque identifiers, max 250 characters; do not encode customer personal data into them. Stable UUIDs may be provided as rowId/batchId only if verified; otherwise deterministic UUID5 is derived from operationId/sourceKey. 

Illustrative JSON (placeholder IDs must be replaced with approved actual UUIDs):

    {
      "format": "operations-reviewed-v1",
      "operationId": "11111111-1111-4111-8111-111111111111",
      "teamId": "22222222-2222-4222-8222-222222222222",
      "directorId": "33333333-3333-4333-8333-333333333333",
      "batches": [
        {
          "sourceKey": "source-sheet-01-batch-05",
          "originTableId": "44444444-4444-4444-8444-444444444444",
          "filename": "reviewed-export.xlsx",
          "uploadedAt": "2026-12-15T10:00:00+02:00",
          "uploaderId": "33333333-3333-4333-8333-333333333333",
          "rows": [
            {
              "sourceKey": "source-sheet-01-record-344",
              "rowNumber": "344",
              "values": {
                "55555555-5555-4555-8555-555555555555": "0012345"
              },
              "general": {
                "tableId": "66666666-6666-4666-8666-666666666666",
                "enteredAt": null
              }
            }
          ]
        }
      ]
    }

Optional batch fields `batchId`, `archivedAt`, `archivedById`; archive only for dataset. Each row can include `rowId`, `rowNumber`, `createdAt` (null or verified date; omitted inherits reviewed batch upload date), `general:{tableId,enteredAt}` or `trash:{previousTableId,previousEnteredAt,at,actorId}` (mutually exclusive), `excludedAt`+ `excludedById` (dataset independent archive), `history` list (entry shape `{sourceKey,type,at,actorId,tableId,columnId?,before?,after?}`). A direct General origin must have current/prior general membership. Both batch and selected-row lifecycle may have archive evidence independent of current general/trash state.

## Dry run and reconcile

On a separate disposable development database, use:

    python manage.py rehearse_migration reviewed-manifest.json
    python manage.py rehearse_migration reviewed-manifest.json --apply --confirm-disposable

Dry run validates all mappings, performs the exact transaction against PostgreSQL (including actual constraints), reads back and compares row membership/identity/dates/cell text checksum, then rolls back every change, including permanent sequence, receipts, events and batch records. Apply commits one guarded transaction; if anything fails the whole transaction rolls back. Identical operationId + manifest hash returns a prior receipt, never duplicates the import. Reusing an operation ID for a different payload fails. This does not license overlapping new manifests: have the owner review a disjoint segment mapping and keep source keys stable. Preview/checksum report contains opaque identifiers, counts and mappings, no customer cell values. Store reports securely with approved operators.

Review counts for source and target rows, batch totals, cells, history, mapped general destinations, Trash, individual exclusions, archived batches, and active membership per table. Review duplicate numbers, unknown dates, orphan choices, new row-number assignments. The operator must independently compare report counts and source export totals/relationships; the command verifies normalized manifest → database, not Google Sheets → manifest. Verified source checksum and target checksum must match. Replay returns original committed reconciliation receipt — it is not a report of any post-import edits.

## Rehearsal rollback

Before rehearsing any approved segment, back up the separate target database; restore it to a NEW empty database and verify its pre-import counts and sequences. After apply, dump/restore to a different new database and compare row, batch, cell, history counts and authorized projections. Do not drop an existing database, delete customer rows, or attempt to decrement row_high_water. In real cutover the rollback strategy is restore a separately tested pre-cutover backup and stop writes; Stage 28 must explicitly approve the plan, access and downtime. Never use one source from an old demo and another from the new frontend concurrently.

Synthetic fixture script (`scripts/stage27_fixture.py`) creates only fake accounts and records on an empty DEBUG DB. Test coverage includes dry-run rollback, matching source/target checksum, duplicate phone warnings, identity allocation, history/Trash, scope rejection, conflict on changed replay, unknown timestamps and invalid numeric phone input, new workbook-header inspection/number lookup.
