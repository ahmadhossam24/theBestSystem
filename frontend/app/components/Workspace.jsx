"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import { FaHistory, FaLink } from "react-icons/fa";
import {
  emptyQuery,
  op,
  displayError,
  phoneFor,
  visibleRange,
  copyMatrix,
  projectedRows,
  queryForMode,
  leaseMatches,
} from "../lib/org/realState.mjs";
import { workbookDownload } from "../lib/org/djangoDataClient.mjs";
import {
  Confirmation,
  Field,
  Loading,
  Modal,
  Notice,
  Pager,
  useRead,
} from "./Common.jsx";
import { BatchPanel, ImportPanel } from "./Management.jsx";
export default function Workspace(props) {
  const {
    api,
    table,
    tables,
    user,
    team,
    admin,
    live,
    tick,
    refresh,
    go,
    work,
    getToken,
    remember,
    forget,
    releaseLease,
    refreshWork,
    setDraft,
  } = props;
  const [personal, P] = useState(() => emptyQuery()),
    [mode, M] = useState(admin ? "personal" : "team"),
    [scope, S] = useState("active"),
    [page, Page] = useState(1),
    [size, Size] = useState(50),
    [dataset, Dataset] = useState(""),
    [snapshot, V] = useState(null),
    [loading, L] = useState(true),
    [message, Message] = useState(""),
    [error, ErrorMsg] = useState(""),
    [selected, Select] = useState(new Set()),
    [active, A] = useState(null),
    [anchor, Anchor] = useState(null),
    [draft, D] = useState(null),
    [busy, B] = useState(false),
    [pending, Pending] = useState(false),
    [modal, ModalState] = useState(null),
    [confirm, Confirm] = useState(null),
    [widths, Widths] = useState({}),
    [compact, Compact] = useState(false),
    [target, Target] = useState(""),
    [rowNumber, RowNumber] = useState(""),
    [filter, Filter] = useState({ cellId: "", op: "contains", value: "" }),
    [undo, Undo] = useState(null),
    [force, F] = useState(0),
    [jump, Jump] = useState(null),
    [online, Online] = useState(true),
    [readFailed, ReadFailed] = useState(false);
  const prefsKey = "ops-grid-ui-v1:" + user.id + ":" + table.id,
    prefsReady = useRef(false);
  const seq = useRef(0),
    mounted = useRef(true),
    snapRef = useRef(null),
    draftRef = useRef(null),
    lastQuery = useRef(""),
    lastForce = useRef(0),
    activeRef = useRef(null),
    busyRef = useRef(false),
    offlineRef = useRef(false),
    cells = useRef(new Map()),
    resize = useRef(null),
    editRef = useRef(null);
  const own = work.find((x) => x.kind === "reservation"),
    owns = own?.sameSession && getToken("reservation", own.rowId),
    offline = live === "disconnected" || !online || readFailed;
  const query = useMemo(
    () => ({
      ...queryForMode(personal, mode),
      page,
      pageSize: size,
      view: mode,
      ...(dataset ? { datasetTypeId: dataset } : {}),
    }),
    [personal, mode, page, size, dataset],
  );
  const queryKey = JSON.stringify({ query, scope });
  snapRef.current = snapshot;
  draftRef.current = draft;
  activeRef.current = active;
  offlineRef.current = offline;
  const columns = snapshot?.columns || [],
    rows = snapshot?.rows || [],
    bounds = visibleRange(rows, columns, anchor, active);
  const canWrite =
    !offline && !!snapshot && scope === "active" && !loading && !busy;
  function say(s, err = false) {
    if (!mounted.current) return;
    if (err) {
      ErrorMsg(s);
      Message("");
    } else {
      Message(s);
      ErrorMsg("");
    }
  }
  function changeDraft(d) {
    D(d);
    setDraft(!!d);
    draftRef.current = d;
  }
  function clearSelection() {
    Select(new Set());
    A(null);
    Anchor(null);
  }
  function manual(fn) {
    if (draft) {
      say("Save or discard the draft before changing the view.", true);
      return;
    }
    fn();
    clearSelection();
    Pending(false);
    F((n) => n + 1);
  }
  useEffect(() => {
    try {
      const pref = JSON.parse(localStorage.getItem(prefsKey) || "{}");
      if ([10, 50, 100, 200].includes(pref.size)) Size(pref.size);
      if (typeof pref.compact === "boolean") Compact(pref.compact);
      if (pref.widths && typeof pref.widths === "object")
        Widths(
          Object.fromEntries(
            Object.entries(pref.widths).filter(
              ([k, v]) => typeof v === "number" && v >= 90 && v <= 600,
            ),
          ),
        );
    } catch {}
    prefsReady.current = true;
  }, [prefsKey]);
  useEffect(() => {
    if (!prefsReady.current) return;
    try {
      localStorage.setItem(prefsKey, JSON.stringify({ size, compact, widths }));
    } catch {}
  }, [prefsKey, size, compact, widths]);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      seq.current++;
      setDraft(false);
      const d = draftRef.current;
      if (d?.lease) void releaseLease(d.lease);
    };
  }, []);
  useEffect(() => {
    Online(navigator.onLine);
    const reconnect = () => Online(true);
    const f = () => {
      Online(false);
      if (draftRef.current) {
        const d = { ...draftRef.current, review: true };
        D(d);
        draftRef.current = d;
      }
    };
    window.addEventListener("offline", f);
    window.addEventListener("online", reconnect);
    return () => {
      window.removeEventListener("offline", f);
      window.removeEventListener("online", reconnect);
    };
  }, []);
  useEffect(() => {
    if (!message) return;
    const timer = setTimeout(() => Message(""), 7000);
    return () => clearTimeout(timer);
  }, [message]);
  useEffect(() => {
    if (offline && draft) D((d) => (d ? { ...d, review: true } : d));
  }, [offline]);
  useEffect(() => {
    const id = ++seq.current;
    const prev = snapRef.current,
      manualChange =
        lastQuery.current !== queryKey || lastForce.current !== force;
    lastQuery.current = queryKey;
    lastForce.current = force;
    const anchorView =
      !manualChange &&
      scope === "active" &&
      prev?.rows?.length &&
      (!!draftRef.current || !!own?.sameSession);
    if (manualChange) L(true);
    (async () => {
      const r = await (scope === "history"
        ? api.historical(table.id, query)
        : scope === "archive"
          ? api.archiveQuery(table.id, {
              ...query,
              view: "personal",
              archiveScope: "archived",
            })
          : api.query(table.id, query));
      if (id !== seq.current || !mounted.current) return;
      if (!r.ok) {
        L(false);
        ReadFailed(["disconnected", "unavailable"].includes(r.code));
        if (
          [401, 403, 404].includes(r.status) ||
          !["disconnected", "unavailable"].includes(r.code)
        ) {
          V(null);
          clearSelection();
          if (draftRef.current) {
            const d = draftRef.current;
            changeDraft(null);
            if (d.lease) void releaseLease(d.lease);
          }
          say(displayError(r), true);
        } else {
          say(displayError(r), true);
          if (draftRef.current) D((d) => (d ? { ...d, review: true } : d));
        }
        return;
      }
      ReadFailed(false);
      let value = r.value;
      if (anchorView) {
        const ids = prev.rows.map((r) => r.id);
        const s = await api.visibleSnapshot(table.id, {
          rowIds: ids,
          ...(dataset ? { datasetTypeId: dataset } : {}),
        });
        if (id !== seq.current || !mounted.current) return;
        if (s.ok) {
          const kept = projectedRows(s.value, ids);
          const newIds = value.rows.map((r) => r.id);
          const different =
            ids.length !== newIds.length || ids.some((x, i) => x !== newIds[i]);
          value = {
            ...value,
            columns: s.value.columns,
            schemaRevision: s.value.schemaRevision,
            rows: kept,
          };
          Pending(different);
        } else {
          L(false);
          V(null);
          clearSelection();
          if (draftRef.current) {
            changeDraft(null);
          }
          say(displayError(s), true);
          return;
        }
      } else Pending(false);
      if (
        !anchorView &&
        value.page > Math.max(1, Math.ceil(value.filteredTotal / size))
      ) {
        Page(Math.max(1, Math.ceil(value.filteredTotal / size)));
        return;
      }
      V(value);
      L(false);
      const allowed = new Set(value.rows.map((x) => x.id));
      Select((old) => new Set([...old].filter((x) => allowed.has(x))));
      if (
        activeRef.current &&
        (!allowed.has(activeRef.current.rowId) ||
          !value.columns.some((c) => c.id === activeRef.current.cellId))
      ) {
        A(null);
        Anchor(null);
      }
      const d = draftRef.current;
      if (d) {
        const col = value.columns.find((c) => c.id === d.cellId),
          row = value.rows.find((r) => r.id === d.rowId);
        if (!col || col.mode !== "edit" || col.readOnly || !row) {
          changeDraft(null);
          void releaseLease(d.lease);
          say(
            "The row or column is no longer available. Unsaved data was discarded to protect access.",
            true,
          );
        } else if (
          row.version !== d.version ||
          !leaseMatches(d.lease, row.work?.edit)
        ) {
          D((old) => (old ? { ...old, review: true } : old));
        }
      }
    })().catch(() => {
      if (id === seq.current) {
        L(false);
        ReadFailed(true);
        say("Unable to refresh. No write was made.", true);
      }
    });
    return () => {
      seq.current++;
    };
  }, [table.id, queryKey, tick, force, scope]);
  useEffect(() => {
    const n = new URLSearchParams(location.search).get("row");
    if (!n || !/^\d+$/.test(n)) return;
    let alive = true;
    api.rowByNumber(team, n, table.id, 50).then((r) => {
      if (!alive) return;
      if (r.ok) {
        M("personal");
        Page(r.value.page || 1);
        Jump({ id: r.value.id });
      } else say(displayError(r), true);
    });
    return () => {
      alive = false;
    };
  }, [table.id]);
  useEffect(() => {
    if (!jump || !snapshot || loading) return;
    const r = rows.find((x) => x.id === jump.id);
    if (r && columns.length) {
      focus({ rowId: r.id, cellId: columns[0].id });
      Jump(null);
    }
  }, [jump, snapshot, loading]);
  function focus(ref, extend = false, scroll = true) {
    A(ref);
    if (!extend) Anchor(ref);
    else Anchor((old) => old || active || ref);
    const el = cells.current.get(ref.rowId + ":" + ref.cellId);
    el?.focus({ preventScroll: true });
    if (scroll) el?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }
  function sort(id) {
    manual(() => {
      M("personal");
      P((q) => ({
        ...q,
        sort: [
          {
            cellId: id,
            direction:
              q.sort[0]?.cellId === id && q.sort[0]?.direction === "asc"
                ? "desc"
                : "asc",
          },
        ],
      }));
      Page(1);
    });
  }
  function addFilter() {
    if (!filter.cellId) return;
    let f = {
      cellId: filter.cellId,
      op: filter.op,
      ...(["empty", "notEmpty"].includes(filter.op)
        ? {}
        : {
            values:
              filter.op === "between"
                ? filter.value.split(",").map((x) => x.trim())
                : filter.op === "in" || filter.op === "notIn"
                  ? filter.value.split(",").map((x) => x.trim())
                  : [filter.value],
          }),
    };
    manual(() => {
      M("personal");
      P((q) => ({
        ...q,
        filters: [...q.filters.filter((x) => x.cellId !== f.cellId), f],
      }));
      Page(1);
    });
  }
  function setView(next) {
    manual(() => {
      M(next);
      Page(1);
    });
  }
  function changeScope(next) {
    manual(() => {
      S(next);
      M("personal");
      Page(1);
    });
  }
  async function run(fn) {
    if (busyRef.current) return;
    busyRef.current = true;
    B(true);
    try {
      await fn();
    } catch (e) {
      say(e.message || "Request failed.", true);
    } finally {
      busyRef.current = false;
      if (mounted.current) B(false);
    }
  }
  function reservationBody(row) {
    const l = getToken("reservation", row.id);
    return l ? { reservationToken: l.token } : {};
  }
  function blocked(row) {
    return Object.values(row.work || {}).some(
      (w) => !w.sameSession || !getToken(w.kind, row.id),
    );
  }
  async function start(row, copy) {
    if (!canWrite || draft || own || blocked(row)) return;
    const phone = phoneFor(row, columns);
    if (copy && !phone) {
      say("No visible phone number to copy.", true);
      return;
    }
    await run(async () => {
      const r = await api.acquire(table.id, row.id, {
        kind: "reservation",
        expectedVersion: row.version,
      });
      if (!r.ok) {
        say(displayError(r), true);
        refresh();
        return;
      }
      if (!mounted.current) {
        void api.release({
          rowId: row.id,
          kind: "reservation",
          token: r.value.token,
        });
        return;
      }
      remember(r.value, table.id);
      if (copy) {
        try {
          await navigator.clipboard.writeText(phone);
          say("Number copied. Reservation active; Agent assignment unchanged.");
        } catch {
          say(
            "Reservation active; clipboard unavailable. Copy the visible number manually.",
          );
        }
      } else
        say(
          "Working on row #" + row.rowNumber + ". Agent assignment unchanged.",
        );
      refresh();
    });
  }
  async function finish(next = false) {
    if (!owns || draft) return;
    await run(async () => {
      const id = owns.rowId;
      const r = await releaseLease(owns);
      if (!r.ok) {
        say(displayError(r), true);
        return;
      }
      Pending(false);
      F((n) => n + 1);
      if (next) {
        const n = await api.nextAvailable(table.id, {
          ...query,
          afterRowId: id,
        });
        if (n.ok && n.value.next) {
          Page(n.value.next.page);
          Jump(n.value.next);
          say(
            "Next available row #" +
              n.value.next.rowNumber +
              " selected. Start Working to reserve it.",
          );
        } else
          say(
            n.ok
              ? "Finished. No next available row in this view."
              : displayError(n),
            !n.ok,
          );
      } else say("Reservation released.");
    });
  }
  async function begin(row, c, restored = null) {
    if (!canWrite) {
      say(
        loading
          ? "Wait for the latest table data to load."
          : "Editing is unavailable while disconnected or outside active rows.",
        true,
      );
      return;
    }
    if (
      (draft && !restored) ||
      c.mode !== "edit" ||
      c.readOnly ||
      c.computed ||
      (!restored && blocked(row))
    ) {
      say("This cell is read-only, locked or another draft is open.", true);
      return;
    }
    await run(async () => {
      const r = await api.acquire(table.id, row.id, {
        kind: "edit",
        expectedVersion: row.version,
        ...reservationBody(row),
      });
      if (!r.ok) {
        say(displayError(r), true);
        refresh();
        return;
      }
      if (!mounted.current) {
        void api.release({ rowId: row.id, kind: "edit", token: r.value.token });
        return;
      }
      remember(r.value, table.id);
      const d = {
        rowId: row.id,
        cellId: c.id,
        original: row.values[c.id] ?? "",
        value: restored?.value ?? row.values[c.id] ?? "",
        version: row.version,
        schemaRevision: snapshot.schemaRevision,
        lease: r.value,
        review: false,
        operationId: op(),
      };
      changeDraft(d);
      focus({ rowId: row.id, cellId: c.id });
      say("");
    });
  }
  async function discard() {
    if (!draft) return;
    const d = draft;
    changeDraft(null);
    if (d.lease) await releaseLease(d.lease);
    refresh();
    say("Draft discarded.");
  }
  async function reviewDraft() {
    if (!draft || offline) return;
    const old = draft,
      row = rows.find((r) => r.id === old.rowId),
      c = columns.find((c) => c.id === old.cellId);
    if (!row || !c || c.mode !== "edit") return;
    const existing = getToken("edit", old.rowId);
    if (existing) {
      const r = await releaseLease(existing);
      if (!r.ok) {
        say(displayError(r), true);
        return;
      }
    }
    await begin(row, c, old);
  }
  async function save() {
    if (!draft || offline || !navigator.onLine || draft.review || busy) return;
    const d = draft;
    await run(async () => {
      const token = getToken("edit", d.rowId);
      if (!token || token.generation !== d.lease.generation) {
        D((x) => ({ ...x, review: true }));
        say("Edit lock is no longer yours. Review the draft.", true);
        return;
      }
      const body = {
        cellId: d.cellId,
        value: String(d.value),
        expectedVersion: d.version,
        expectedSchemaRevision: d.schemaRevision,
        editToken: token.token,
        ...reservationBody({ id: d.rowId }),
        operationId: d.operationId,
        ...(dataset ? { datasetTypeId: dataset } : {}),
      };
      const r = await api.patchCell(table.id, d.rowId, body);
      if (r.ok) {
        if (r.value.historyId)
          Undo({
            rowId: d.rowId,
            historyId: r.value.historyId,
            cellId: d.cellId,
          });
        changeDraft(null);
        await releaseLease(token);
        say("Saved.");
        refresh();
      } else {
        say(displayError(r), true);
        if (
          ["disconnected", "unavailable"].includes(r.code) ||
          [409, 423].includes(r.status)
        )
          D((x) => ({ ...x, review: true }));
        if ([401, 403, 404].includes(r.status)) {
          changeDraft(null);
          await releaseLease(token);
        }
        refresh();
      }
    });
  }
  async function undoLast() {
    if (draft || !undo || !canWrite) return;
    await run(async () => {
      let row = rows.find((r) => r.id === undo.rowId);
      if (!row) {
        say("Open the row containing your last edit before undoing it.", true);
        return;
      }
      let a = await api.acquire(table.id, row.id, {
        kind: "edit",
        expectedVersion: row.version,
        ...reservationBody(row),
      });
      if (!a.ok) {
        say(displayError(a), true);
        return;
      }
      try {
        const r = await api.undo(table.id, row.id, {
          historyId: undo.historyId,
          expectedVersion: row.version,
          expectedSchemaRevision: snapshot.schemaRevision,
          editToken: a.value.token,
          ...reservationBody(row),
          operationId: op(),
          ...(dataset ? { datasetTypeId: dataset } : {}),
        });
        if (r.ok) {
          Undo(null);
          say("Last edit undone.");
        } else say(displayError(r), true);
      } finally {
        await api.release({
          rowId: row.id,
          kind: "edit",
          token: a.value.token,
        });
        refresh();
      }
    });
  }
  async function clipboard(text) {
    try {
      await navigator.clipboard.writeText(text);
      say("Copied.");
    } catch {
      say("Clipboard unavailable. Select the cells and use Ctrl+C.", true);
    }
  }
  function matrix(whole = false) {
    return whole
      ? copyMatrix(
          rows.filter((r) => selected.has(r.id)),
          columns,
        )
      : bounds
        ? copyMatrix(
            rows.slice(bounds.r0, bounds.r1 + 1),
            columns.slice(bounds.c0, bounds.c1 + 1),
          )
        : "";
  }
  function key(e, row, col) {
    if (e.target !== e.currentTarget || draft) return;
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
      e.preventDefault();
      void undoLast();
      return;
    }
    if (e.key === "F2" || e.key === "Enter") {
      e.preventDefault();
      void begin(row, col);
      return;
    }
    let rr = rows.findIndex((x) => x.id === row.id),
      cc = columns.findIndex((x) => x.id === col.id);
    if (e.key === "ArrowRight" || (e.key === "Tab" && !e.shiftKey)) cc++;
    else if (e.key === "ArrowLeft" || (e.key === "Tab" && e.shiftKey)) cc--;
    else if (e.key === "ArrowDown") rr++;
    else if (e.key === "ArrowUp") rr--;
    else return;
    if (rows[rr] && columns[cc]) {
      e.preventDefault();
      focus(
        { rowId: rows[rr].id, cellId: columns[cc].id },
        e.shiftKey && e.key !== "Tab",
      );
    }
  }
  function toggle(id, on) {
    Select((old) => {
      const s = new Set(old);
      on ? s.add(id) : s.delete(id);
      return s;
    });
  }
  function confirmCommand(title, body, preview, commit, details) {
    Confirm({
      title,
      preview: () => preview(body),
      commit: (token, id) => commit(body, token, id),
      details,
    });
  }
  function transfer(action) {
    if (!selected.size || !snapshot) return;
    const rowIds = [...selected];
    const body = {
      action,
      rowIds,
      expectedSchemaRevision: snapshot.schemaRevision,
      ...(action === "transfer" ? { targetTableId: target } : {}),
      ...(rowIds.length === 1 && getToken("reservation", rowIds[0])
        ? { reservationToken: getToken("reservation", rowIds[0]).token }
        : {}),
    };
    confirmCommand(
      action === "trash"
        ? "Move selected rows to Team Trash"
        : "Transfer selected rows",
      body,
      (b) => api.previewTransfer(table.id, b),
      (b, t, id) => api.transfer(table.id, b, t, id),
      action === "trash"
        ? "Remove only the general-table membership. The underlying dataset record remains."
        : "Review the selected records, including customers already transferred or trashed. Existing general destination may change.",
    );
  }
  function archiveRows(restore = false) {
    const body = {
      action: restore ? "restoreRows" : "archiveRows",
      rowIds: [...selected],
      expectedSchemaRevision: snapshot.schemaRevision,
    };
    confirmCommand(
      restore
        ? "Restore selected dataset rows"
        : "Archive selected dataset rows",
      body,
      (b) => api.previewArchive(table.id, b),
      (b, t, id) => api.archive(table.id, b, t, id),
      "Dataset visibility changes independently of the general destination. Active work blocks archiving.",
    );
  }
  async function jumpRow(e) {
    e.preventDefault();
    if (draft || !rowNumber) return;
    const r = await api.rowByNumber(team, rowNumber, table.id, size);
    if (!r.ok) {
      say(displayError(r), true);
      return;
    }
    const id = r.value.id;
    const found = rows.find((x) => x.id === id);
    if (found && columns.length) {
      focus({ rowId: id, cellId: columns[0].id });
      return;
    }
    manual(() => {
      M("personal");
      P(emptyQuery());
      Dataset("");
      Page(r.value.page || 1);
      Jump({ id });
    });
  }
  const activeRow = rows.find((x) => x.id === active?.rowId),
    pub = snapshot?.teamView,
    historical = user.historicalAccess?.view;
  return (
    <>
      <div className="row between">
        <div className="stack">
          <div className="row">
            <h1>{table.name}</h1>
            <span className="tag">
              {table.kind === "dataset" ? "Dataset" : "General"}
            </span>
          </div>
          <small>
            {scope === "active"
              ? "Current and previous calendar months · Cairo time"
              : scope === "archive"
                ? "Archived dataset records"
                : "Retained historical records · read only"}
          </small>
        </div>
        <div className="row">
          <span
            className={"tag " + (offline ? "warning" : "")}
            data-testid="live-status"
          >
            {offline
              ? "Disconnected"
              : live === "live"
                ? "Live • connected"
                : live === "polling"
                  ? "Live • fallback polling"
                  : "Connecting…"}
          </span>
          <button
            onClick={() => {
              refresh();
              if (!draft) F((n) => n + 1);
            }}
            disabled={busy}
          >
            Refresh
          </button>
        </div>
      </div>
      {loading && snapshot && <Loading>Loading selected view…</Loading>}
      {error && <Notice text={error} error />}
      {message && <Notice text={message} />}
      <div className={"view-banner " + (mode === "team" ? "team" : "")}>
        <div className="stack">
          <strong>
            {mode === "team" ? "Team Working View" : "Personal View"}
            {mode === "team" && pub?.active && pub.available
              ? ": " + pub.name
              : ""}
          </strong>
          <small>
            {mode === "team"
              ? pub?.available
                ? pub.mode === "focus"
                  ? "Focus — matching customers only"
                  : "Prioritize — matching customers first"
                : pub?.active
                  ? "Published view is unavailable."
                  : "No active team priority."
              : "Your search, filters and sort affect only you."}
          </small>
          {mode === "team" && pub?.available && pub.instructions && (
            <span>{pub.instructions}</span>
          )}
        </div>
        <div className="row">
          <div className="tabs">
            <button
              className={mode === "team" ? "active" : ""}
              onClick={() => setView("team")}
              disabled={scope !== "active" || !!draft}
            >
              Team view
            </button>
            <button
              className={mode === "personal" ? "active" : ""}
              onClick={() => setView("personal")}
              disabled={!!draft}
            >
              Personal view
            </button>
          </div>
          {admin && scope === "active" && (
            <button
              onClick={() => ModalState("view")}
              disabled={!!draft || !snapshot || offline}
            >
              Publish team view
            </button>
          )}
        </div>
      </div>
      {pending && (
        <div className="notice warning row between">
          <span>
            Live changes are available. Current order is held while you work;
            values and permissions are refreshed.
          </span>
          <button
            disabled={!!draft}
            onClick={() => {
              Pending(false);
              F((n) => n + 1);
            }}
          >
            Apply latest order
          </button>
        </div>
      )}
      <div className="card toolbar-card">
        <div
          className={
            "row between " +
            (!admin && table.kind === "dataset" ? "empty-toolbar-row" : "")
          }
        >
          <div className="row">
            {admin && (
              <button
                className={scope === "active" ? "primary" : ""}
                disabled={!!draft}
                onClick={() => changeScope("active")}
              >
                Active rows
              </button>
            )}
            {admin && table.kind === "dataset" && (
              <button
                disabled={!!draft}
                className={scope === "archive" ? "primary" : ""}
                onClick={() => changeScope("archive")}
              >
                Archived rows
              </button>
            )}
            {historical && admin && (
              <button
                disabled={!!draft}
                className={scope === "history" ? "primary" : ""}
                onClick={() => changeScope("history")}
              >
                Historical data
              </button>
            )}
            {table.kind === "general" && (
              <label>
                Dataset type{" "}
                <select
                  aria-label="Dataset type"
                  value={dataset}
                  disabled={!!draft}
                  onChange={(e) =>
                    manual(() => {
                      Dataset(e.target.value);
                      Page(1);
                      P(emptyQuery());
                    })
                  }
                >
                  <option value="">All origins</option>
                  {tables
                    .filter((t) => t.kind === "dataset")
                    .map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.name}
                      </option>
                    ))}
                </select>
              </label>
            )}
          </div>
          <div className="row">
            {admin && scope === "active" && (
              <button
                disabled={!canWrite || !!draft}
                onClick={() => ModalState("import")}
              >
                Upload Excel
              </button>
            )}
            {admin && table.kind === "dataset" && (
              <button disabled={!!draft} onClick={() => ModalState("batches")}>
                Upload batches
              </button>
            )}
            {admin && (
              <button
                disabled={!snapshot || !!draft || offline}
                onClick={async () => {
                  const r = await api.exportRows(table.id, {
                    ...query,
                    ...(scope === "history"
                      ? { allDates: true }
                      : scope === "archive"
                        ? { archiveScope: "archived" }
                        : {}),
                    ...(selected.size ? { rowIds: [...selected] } : {}),
                  });
                  if (!workbookDownload(r)) say(displayError(r), true);
                  else say("Export downloaded.");
                }}
              >
                Export {selected.size ? "selected" : "matching"}
              </button>
            )}
          </div>
        </div>
        <div className="row">
          <input
            aria-label="Search customers"
            placeholder="Search customers"
            value={personal.search}
            disabled={!!draft}
            onChange={(e) =>
              manual(() => {
                M("personal");
                P((q) => ({ ...q, search: e.target.value }));
                Page(1);
              })
            }
          />
          <select
            aria-label="Filter column"
            value={filter.cellId}
            onChange={(e) =>
              Filter({ cellId: e.target.value, op: "exact", value: "" })
            }
          >
            <option value="">Filter column</option>
            {columns.map((c) => (
              <option key={c.id} value={c.id}>
                {c.label}
              </option>
            ))}
          </select>
          <select
            aria-label="Filter operator"
            value={filter.op}
            onChange={(e) => Filter((f) => ({ ...f, op: e.target.value }))}
          >
            {[
              "exact",
              "contains",
              "in",
              "notIn",
              "empty",
              "notEmpty",
              "between",
              "gte",
              "lte",
            ]
              .filter(
                (x) =>
                  !["between", "gte", "lte"].includes(x) ||
                  columns.find((c) => c.id === filter.cellId)?.type === "date",
              )
              .filter(
                (x) =>
                  x !== "contains" ||
                  columns.find((c) => c.id === filter.cellId)?.type === "text",
              )
              .map((x) => (
                <option key={x}>{x}</option>
              ))}
          </select>
          {!["empty", "notEmpty"].includes(filter.op) && (
            <input
              aria-label="Filter value"
              placeholder="Value(s)"
              value={filter.value}
              onChange={(e) => Filter((f) => ({ ...f, value: e.target.value }))}
            />
          )}
          <button disabled={!filter.cellId || !!draft} onClick={addFilter}>
            Apply filter
          </button>
          <button
            disabled={!!draft}
            onClick={() =>
              manual(() => {
                P(emptyQuery());
                Page(1);
                M("personal");
              })
            }
          >
            Clear personal filters
          </button>
        </div>
        {personal.filters.length > 0 && (
          <div className="row">
            {personal.filters.map((f) => (
              <button
                key={f.cellId}
                disabled={!!draft}
                onClick={() =>
                  manual(() => {
                    P((q) => ({
                      ...q,
                      filters: q.filters.filter((x) => x.cellId !== f.cellId),
                    }));
                    Page(1);
                  })
                }
              >
                {columns.find((c) => c.id === f.cellId)?.label || "Filter"}{" "}
                {f.op} {f.values?.join(", ")} ×
              </button>
            ))}
          </div>
        )}
        <div className="row between">
          <form className="row" onSubmit={jumpRow}>
            <input
              aria-label="Permanent row number"
              type="text"
              inputMode="numeric"
              pattern="[0-9]+"
              placeholder="Row #"
              value={rowNumber}
              onChange={(e) => RowNumber(e.target.value)}
              style={{ width: 95 }}
            />
            <button disabled={!!draft || scope !== "active"}>Go to row</button>
          </form>
          <span className="muted">
            Click and Shift-click to select cells · Enter/F2 to edit · Ctrl+C to
            copy
          </span>
        </div>
      </div>
      {own?.rowId && owns && (
        <div className="row">
          <button
            disabled={!!draft || busy || offline}
            onClick={() => finish(false)}
          >
            Finish working
          </button>
          <button
            className="primary"
            disabled={
              !!draft ||
              busy ||
              offline ||
              !rows.some((r) => r.id === own.rowId)
            }
            onClick={() => finish(true)}
          >
            Finish &amp; Next
          </button>
        </div>
      )}
      {draft && (
        <div className="notice warning row between">
          <span>
            {draft.review
              ? "Draft preserved — review the latest cell value below, then reacquire the lock."
              : offline
                ? "Disconnected — draft retained, writes paused."
                : "Editing row " +
                  (rows.find((r) => r.id === draft.rowId)?.rowNumber || "")}
          </span>
          {draft.review && (
            <small>
              Latest server value:{" "}
              {rows.find((r) => r.id === draft.rowId)?.values?.[draft.cellId] ||
                "(empty)"}{" "}
              · Your draft: {draft.value || "(empty)"}
            </small>
          )}
          <div className="row">
            {draft.review ? (
              <button disabled={offline || busy} onClick={reviewDraft}>
                Review draft
              </button>
            ) : (
              <button
                className="primary"
                disabled={offline || busy}
                onClick={save}
              >
                Save cell
              </button>
            )}
            <button disabled={busy} onClick={discard}>
              Discard draft
            </button>
          </div>
        </div>
      )}
      <div className="row">
        <label>
          <input
            type="checkbox"
            checked={compact}
            onChange={(e) => Compact(e.target.checked)}
          />{" "}
          Compact
        </label>
        <button disabled={!bounds} onClick={() => clipboard(matrix())}>
          Copy cells
        </button>
        <button
          disabled={!selected.size}
          onClick={() => clipboard(matrix(true))}
        >
          Copy selected rows
        </button>
        <button onClick={() => Widths({})}>Reset widths</button>
        <button disabled={!undo || !!draft || !canWrite} onClick={undoLast}>
          Undo last saved edit
        </button>
        {activeRow && scope === "active" && (
          <>
            <button
              disabled={!canWrite || !!own || !!draft || blocked(activeRow)}
              onClick={() => start(activeRow, false)}
            >
              Start Working (selected row)
            </button>
            <button
              disabled={!canWrite || !!own || !!draft || blocked(activeRow)}
              onClick={() => start(activeRow, true)}
            >
              Copy &amp; Work (selected row)
            </button>
          </>
        )}
      </div>
      {!!selected.size && (
        <div className="view-banner">
          <strong>{selected.size} selected</strong>
          <div className="row">
            {scope === "active" && (
              <>
                <select
                  aria-label="Transfer destination"
                  value={target}
                  onChange={(e) => Target(e.target.value)}
                >
                  <option value="">Transfer to…</option>
                  {tables
                    .filter((t) => t.kind === "general" && t.id !== table.id)
                    .map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.name}
                      </option>
                    ))}
                </select>
                <button
                  disabled={!target || !canWrite || !!draft}
                  onClick={() => transfer("transfer")}
                >
                  Transfer
                </button>
                {table.kind === "general" && (
                  <button
                    className="danger"
                    disabled={!canWrite || !!draft}
                    onClick={() => transfer("trash")}
                  >
                    Send to Trash
                  </button>
                )}
                {admin && (
                  <button
                    disabled={!canWrite || !!draft}
                    onClick={() => ModalState("bulk")}
                  >
                    Bulk edit
                  </button>
                )}
                {admin && table.kind === "dataset" && (
                  <button
                    disabled={!canWrite || !!draft}
                    onClick={() => archiveRows(false)}
                  >
                    Archive rows
                  </button>
                )}
              </>
            )}
            {scope === "archive" && admin && (
              <button
                disabled={offline || !!draft}
                onClick={() => archiveRows(true)}
              >
                Restore rows
              </button>
            )}
            <button onClick={() => Select(new Set())}>Clear selection</button>
          </div>
        </div>
      )}
      {loading && !snapshot ? (
        <Loading>Loading spreadsheet…</Loading>
      ) : (
        <div
          className="grid-scroll"
          data-testid="real-grid"
          aria-busy={loading}
          onCopy={(e) => {
            if (e.target.closest("input,select,textarea")) return;
            const text = matrix(e.target.type === "checkbox");
            if (text) {
              e.preventDefault();
              e.clipboardData.setData("text/plain", text);
              say("Copied.");
            }
          }}
        >
          <table className={"grid-table " + (compact ? "compact" : "")}>
            <thead>
              <tr>
                <th className="ref">
                  <input
                    aria-label="Select page"
                    type="checkbox"
                    checked={
                      !!rows.length && rows.every((r) => selected.has(r.id))
                    }
                    onChange={(e) =>
                      Select(
                        e.target.checked
                          ? new Set(rows.map((r) => r.id))
                          : new Set(),
                      )
                    }
                  />{" "}
                  <button onClick={() => sort("@rowNumber")}># ↕</button>
                </th>
                {columns.map((c) => (
                  <th
                    key={c.id}
                    style={{
                      width: widths[c.id] || 145,
                      minWidth: widths[c.id] || 145,
                    }}
                  >
                    <button disabled={!!draft} onClick={() => sort(c.id)}>
                      {c.label}{" "}
                      {personal.sort[0]?.cellId === c.id
                        ? personal.sort[0].direction === "asc"
                          ? "↑"
                          : "↓"
                        : "↕"}
                    </button>
                    <span
                      className="resize"
                      role="separator"
                      aria-label={"Resize " + c.label}
                      onPointerDown={(e) => {
                        e.currentTarget.setPointerCapture(e.pointerId);
                        resize.current = {
                          id: c.id,
                          start: e.clientX,
                          w: widths[c.id] || 145,
                        };
                      }}
                      onPointerMove={(e) => {
                        if (
                          resize.current?.id === c.id &&
                          e.currentTarget.hasPointerCapture(e.pointerId)
                        )
                          Widths((w) => ({
                            ...w,
                            [c.id]: Math.max(
                              90,
                              Math.min(
                                600,
                                resize.current.w +
                                  e.clientX -
                                  resize.current.start,
                              ),
                            ),
                          }));
                      }}
                      onLostPointerCapture={() => (resize.current = null)}
                    >
                      ⋮
                    </span>
                  </th>
                ))}
                <th className="actions">Actions</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr
                  data-row-number={r.rowNumber}
                  key={r.id}
                  className={
                    r.work?.reservation?.mine
                      ? "own"
                      : selected.has(r.id)
                        ? "selected"
                        : ""
                  }
                >
                  <td className="ref">
                    <input
                      type="checkbox"
                      aria-label={"Select row " + r.rowNumber}
                      checked={selected.has(r.id)}
                      onChange={(e) => toggle(r.id, e.target.checked)}
                    />{" "}
                    <button
                      title="Copy permanent reference"
                      onClick={() =>
                        clipboard(
                          (props.teams.find((t) => t.id === team)?.name ||
                            "Team") +
                            " #" +
                            r.rowNumber,
                        )
                      }
                    >
                      {r.rowNumber}
                    </button>
                  </td>
                  {columns.map((c, j) => {
                    const ref = { rowId: r.id, cellId: c.id },
                      id = r.id + ":" + c.id,
                      editing = draft?.rowId === r.id && draft.cellId === c.id,
                      focused =
                        active?.rowId === r.id && active.cellId === c.id,
                      range =
                        bounds &&
                        i >= bounds.r0 &&
                        i <= bounds.r1 &&
                        j >= bounds.c0 &&
                        j <= bounds.c1;
                    const editable =
                      c.mode === "edit" && !c.readOnly && !c.computed;
                    return (
                      <td
                        key={c.id}
                        ref={(el) => {
                          if (el) cells.current.set(id, el);
                          else cells.current.delete(id);
                        }}
                        tabIndex={
                          focused || (!active && i === 0 && j === 0) ? 0 : -1
                        }
                        data-cell-id={c.id}
                        data-row-id={r.id}
                        aria-label={
                          c.label + ": " + (r.values[c.id] || "empty")
                        }
                        title={String(r.values[c.id] ?? "")}
                        className={
                          "cell " +
                          (editing ? "editor " : "") +
                          (focused ? "active " : "") +
                          (range && !focused ? "range " : "") +
                          (!editable ? "readonly" : "")
                        }
                        onClick={(e) => {
                          if (!editing) focus(ref, e.shiftKey, false);
                        }}
                        onDoubleClick={() => begin(r, c)}
                        onKeyDown={(e) => key(e, r, c)}
                      >
                        {editing ? (
                          c.type === "choices" ? (
                            <select
                              autoFocus
                              aria-label={"Edit " + c.label}
                              value={draft.value}
                              onChange={(e) =>
                                D((d) => ({ ...d, value: e.target.value }))
                              }
                              onKeyDown={(e) => {
                                if (e.key === "Enter") save();
                                if (e.key === "Escape") discard();
                              }}
                            >
                              {[
                                ...new Set([
                                  "",
                                  ...(c.options || []),
                                  draft.original,
                                  draft.value,
                                ]),
                              ].map((x) => (
                                <option key={x} value={x}>
                                  {x || "—"}
                                </option>
                              ))}
                            </select>
                          ) : (
                            <input
                              autoFocus
                              aria-label={"Edit " + c.label}
                              type={c.type === "date" ? "date" : "text"}
                              value={draft.value}
                              onChange={(e) =>
                                D((d) => ({ ...d, value: e.target.value }))
                              }
                              onKeyDown={(e) => {
                                if (e.key === "Enter") save();
                                if (e.key === "Escape") discard();
                              }}
                            />
                          )
                        ) : (
                          r.values[c.id] || <span className="muted">—</span>
                        )}
                      </td>
                    );
                  })}
                  <td className="actions">
                    <div className="row">
                      {Object.values(r.work || {}).map((w) => (
                        <small key={w.kind} style={{ color: "#92400e" }}>
                          {w.kind === "edit" ? "Editing" : "Reserved"}:{" "}
                          {w.mine ? "you" : w.ownerName}
                        </small>
                      ))}
                    </div>
                    <div className="row">
                      {scope === "active" && (
                        <>
                          <button
                            disabled={
                              !canWrite || !!draft || !!own || blocked(r)
                            }
                            onClick={() => start(r, false)}
                          >
                            Start Working
                          </button>
                          <button
                            disabled={
                              !canWrite || !!draft || !!own || blocked(r)
                            }
                            onClick={() => start(r, true)}
                          >
                            Copy &amp; Work
                          </button>
                        </>
                      )}
                      <button
                        title="Transaction history"
                        aria-label="History"
                        onClick={() =>
                          go(
                            "/tables/" +
                              table.id +
                              "/history/" +
                              r.id +
                              (scope !== "active" ? "?historical=true" : ""),
                          )
                        }
                      >
                        <FaHistory aria-hidden="true" />
                      </button>
                      <button
                        aria-label="Copy row link"
                        title="Copy row link"
                        onClick={() =>
                          clipboard(
                            location.origin +
                              "/tables/" +
                              table.id +
                              "?row=" +
                              r.rowNumber,
                          )
                        }
                      >
                        <FaLink aria-hidden="true" />
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
              {!rows.length && (
                <tr>
                  <td
                    colSpan={columns.length + 2}
                    style={{ padding: 25, textAlign: "center" }}
                  >
                    {loading ? "Loading…" : "No matching rows."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
      <Pager
        page={page}
        size={size}
        total={snapshot?.filteredTotal || 0}
        disabled={!!draft || loading}
        onPage={(p) => manual(() => Page(p))}
        onSize={(s) =>
          manual(() => {
            Size(s);
            Page(1);
          })
        }
      />
      {modal === "import" && (
        <ImportPanel
          {...props}
          table={table}
          columns={columns}
          schemaRevision={snapshot.schemaRevision}
          close={() => ModalState(null)}
          done={() => {
            ModalState(null);
            refresh();
            say("Import completed.");
          }}
        />
      )}
      {modal === "batches" && (
        <BatchPanel
          {...props}
          table={table}
          schemaRevision={snapshot?.schemaRevision || table.schemaRevision}
          close={() => ModalState(null)}
        />
      )}
      {modal === "view" && (
        <PublishPanel
          api={api}
          table={table}
          personal={{
            ...personal,
            ...(dataset ? { datasetTypeId: dataset } : {}),
          }}
          close={() => ModalState(null)}
          done={() => {
            ModalState(null);
            refresh();
            say("Team view updated.");
          }}
        />
      )}
      {modal === "bulk" && (
        <BulkPanel
          columns={columns}
          close={() => ModalState(null)}
          onChoose={(cellId, value) => {
            ModalState(null);
            const body = {
              cellId,
              value,
              rowIds: [...selected],
              expectedSchemaRevision: snapshot.schemaRevision,
              ...(dataset ? { datasetTypeId: dataset } : {}),
            };
            confirmCommand(
              "Bulk choice edit",
              body,
              (b) => api.previewBulk(table.id, b),
              (b, t, id) => api.bulk(table.id, b, t, id),
              "All selected rows are updated atomically. Active work blocks bulk edits.",
            );
          }}
        />
      )}
      {confirm && (
        <Confirmation
          {...confirm}
          onClose={() => Confirm(null)}
          onDone={(v) => {
            Confirm(null);
            Select(new Set());
            refresh();
            say("Completed: " + (v.count ?? "") + " records.");
            if (v.reservationReleased && own) forget("reservation", own.rowId);
          }}
        />
      )}
    </>
  );
}
function PublishPanel({ api, table, personal, close, done }) {
  const { value, loading, error } = useRead(
    () => api.teamView(table.id),
    [table.id],
  );
  const [name, N] = useState(""),
    [mode, M] = useState("prioritize"),
    [instructions, I] = useState(""),
    [err, E] = useState(""),
    [busy, B] = useState(false);
  useEffect(() => {
    if (value) {
      N(value.name || "");
      M(value.mode || "prioritize");
      I(value.instructions || "");
    }
  }, [value]);
  async function submit(active) {
    B(true);
    const r = await api.publishView(table.id, {
      active,
      expectedRevision: value.revision,
      operationId: op(),
      ...(active
        ? {
            mode,
            name,
            instructions,
            definition: {
              filters: personal.filters,
              sort: personal.sort,
              ...(personal.search ? { search: personal.search } : {}),
              ...(personal.datasetTypeId
                ? { datasetTypeId: personal.datasetTypeId }
                : {}),
            },
          }
        : {}),
    });
    B(false);
    if (r.ok) done();
    else E(displayError(r));
  }
  return (
    <Modal title="Publish team working view" onClose={close} busy={busy}>
      {loading ? (
        <Loading />
      ) : (
        <>
          <Notice text={error || err} error />
          <p>
            Publish the current personal filters and sort to the team. Agents
            retain independent personal searches.
          </p>
          <Field label="View name">
            <input value={name} onChange={(e) => N(e.target.value)} />
          </Field>
          <Field label="Mode">
            <select
              aria-label="Publication mode"
              value={mode}
              onChange={(e) => M(e.target.value)}
            >
              <option value="prioritize">
                Prioritize — matching rows first
              </option>
              <option value="focus">Focus — matching rows only</option>
            </select>
          </Field>
          <Field label="Instructions">
            <textarea
              value={instructions}
              onChange={(e) => I(e.target.value)}
            />
          </Field>
          <div className="row">
            <button
              className="primary"
              disabled={busy || !value || !name.trim()}
              onClick={() => submit(true)}
            >
              Publish
            </button>
            <button
              disabled={busy || !value?.active}
              onClick={() => submit(false)}
            >
              Clear publication
            </button>
          </div>
        </>
      )}
    </Modal>
  );
}
function BulkPanel({ columns, onChoose, close }) {
  const opts = columns.filter(
    (c) => c.mode === "edit" && c.type === "choices" && !c.readOnly,
  );
  const [id, I] = useState(opts[0]?.id || ""),
    [value, V] = useState("");
  return (
    <Modal title="Bulk edit choice" onClose={close}>
      <Field label="Column">
        <select
          value={id}
          onChange={(e) => {
            I(e.target.value);
            V("");
          }}
        >
          {opts.map((c) => (
            <option key={c.id} value={c.id}>
              {c.label}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Value">
        <select value={value} onChange={(e) => V(e.target.value)}>
          {["", ...(opts.find((c) => c.id === id)?.options || [])].map((x) => (
            <option key={x} value={x}>
              {x || "Empty"}
            </option>
          ))}
        </select>
      </Field>
      <button
        className="primary"
        disabled={!id}
        onClick={() => onChoose(id, value)}
      >
        Review selection
      </button>
    </Modal>
  );
}
