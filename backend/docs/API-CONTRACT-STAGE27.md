# Stage 27 frontend integration API additions

Stage 24–26 API contracts retain authority. No migrations changed. Normal mode now instantiates the real collab/data/org adapters in one persistent authenticated shell, same-origin HTTP-only Django cookies and CSRF. Scope is permission-checked server-side and the workspace switches to the new team's table list.

## Workbook headers

POST /api/v1/tables/{tableId}/imports/headers/

Body: `{"workbookBase64":"<raw base64 .xlsx>","sheet":"optional exact sheet name"}`. Sheet defaults to first worksheet. This stateless read is restricted to scoped admins; it does not import or persist any workbook content. Same 1.5 MB compressed and 30 MB expanded bounds, 200 ZIP items, 200 columns, 1,000 records and formula/error-header handling as import; 100 worksheets maximum. Response value: `{sheets:[...],sheet,headers:[...],ignoredHeaderCount}`; only unique non-empty valid header strings are available. The subsequent normal preview independently validates full mapped workbook, including actual rows, formulas/errors, cell strings, permission and schema. A header response is **not** an import authorization or preview token.

## Lookup a permanent row and its page

GET /api/v1/teams/{teamId}/rows/by-number/{rowNumber}/?tableId={tableId}&pageSize=50

The existing route continues to return a projected active row DTO. Optional pageSize (10, 50, 100, 200) adds page in the unfiltered, ascending permanent-number, active membership for that table. It does not disclose archived or out-of-window rows, another team or hidden business columns. The frontend switches to unfiltered Personal view when navigating to a row number; it does not modify team publication. If a row is removed after lookup, a subsequent query enforces fresh authorization and may not contain it.

## Normal frontend and session

No client claimed identity, cached row authority, demo authentication, or automatic retry of arbitrary mutations. Local storage only writes user-specific theme/grid preferences and last team selection, revalidated against the server catalog. Drafts are held in the current tab's memory; refresh recovery explicitly reacquires a server-side reservation/edit lease, not unsaved text. Operation IDs and preview tokens are maintained for explicit preview commits; an ambiguous response offers retry of the same operation while its modal is open. Cell conflict and disconnect require review of the fresh row and lock.
