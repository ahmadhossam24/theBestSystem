"use client";
import { useEffect, useMemo, useState } from "react";
import { op, displayError, emptyQuery } from "../lib/org/realState.mjs";
import { ROLE_LABELS, rolesBelow, RANK } from "../lib/org/roles.js";
import { workbookDownload } from "../lib/org/djangoDataClient.mjs";
import {
  Field,
  Loading,
  Notice,
  Modal,
  Confirmation,
  Pager,
  useRead,
} from "./Common.jsx";
function useAction(refresh) {
  const [error, E] = useState(""),
    [busy, B] = useState(false),
    [notice, N] = useState("");
  const run = async (fn, done) => {
    B(true);
    E("");
    N("");
    try {
      const r = await fn();
      if (r.ok) {
        N("Saved.");
        done?.(r.value);
        refresh?.();
      } else E(displayError(r));
      return r;
    } finally {
      B(false);
    }
  };
  return { error, busy, notice, run };
}
const fmt = (s) => (s ? new Date(s).toLocaleString() : "Unknown");
export function Organization({
  api,
  user,
  team,
  teams,
  branches,
  tick,
  refresh,
  admin,
  section,
  sub,
  go,
}) {
  const deleted = sub === "deleted",
    members = section === "teams" && sub === "members",
    type = members ? "users" : section,
    cap = type === "branches" ? "Branch" : type === "teams" ? "Team" : "User",
    canCreate =
      admin &&
      !deleted &&
      !members &&
      (type === "branches"
        ? user.role === "director"
        : type === "teams"
          ? ["director", "branchAdmin"].includes(user.role)
          : true);
  const org = api.org;
  const read = useRead(
    () =>
      type === "branches"
        ? org.listBranches({ deleted })
        : type === "teams"
          ? org.listTeams({ deleted })
          : members
            ? team
              ? org.listAgents(team)
              : Promise.resolve({ ok: true, value: [] })
            : org.listUsers({ deleted }),
    [type, sub, team, tick],
  );
  const [modal, M] = useState(
      sub === "add" ? { kind: "edit", record: null } : null,
    ),
    act = useAction(refresh);
  const list = read.value || [];
  return (
    <>
      <div className="row between">
        <h1>
          {members
            ? "Team Members"
            : (deleted ? "Deleted " : "") +
              section[0].toUpperCase() +
              section.slice(1)}
        </h1>
        {canCreate && (
          <button
            className="primary"
            onClick={() => M({ kind: "edit", record: null })}
          >
            Add {cap}
          </button>
        )}
      </div>
      <Notice text={read.error || act.error} error />
      <Notice text={act.notice} />
      {read.loading ? (
        <Loading />
      ) : (
        <div className="card scroll">
          <table className="simple-table">
            <thead>
              <tr>
                <th>Name</th>
                {type === "users" && (
                  <>
                    <th>Username</th>
                    <th>Role</th>
                  </>
                )}
                {type === "teams" && <th>Branch</th>}
                {type === "users" && admin && !members && (
                  <th>Historical access</th>
                )}
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {list.map((r) => {
                const manage =
                  admin &&
                  !members &&
                  (type === "users"
                    ? RANK[user.role] > RANK[r.role]
                    : type === "branches"
                      ? user.role === "director"
                      : ["director", "branchAdmin"].includes(user.role));
                return (
                  <tr key={r.id}>
                    <td>{r.displayName || r.name}</td>
                    {type === "users" && (
                      <>
                        <td>{r.username}</td>
                        <td>{ROLE_LABELS[r.role]}</td>
                      </>
                    )}
                    {type === "teams" && <td>{r.branchName}</td>}
                    {type === "users" && admin && !members && (
                      <td>
                        {r.historicalAccess?.view ? "View" : "Current months"}
                        {r.historicalAccess?.export ? " · Export" : ""}
                      </td>
                    )}
                    <td>
                      <div className="row">
                        {manage &&
                          (deleted ? (
                            <button
                              disabled={act.busy}
                              onClick={() => {
                                if (
                                  window.confirm(
                                    "Restore this " + cap.toLowerCase() + "?",
                                  )
                                )
                                  act.run(() => org["restore" + cap](r.id));
                              }}
                            >
                              Restore
                            </button>
                          ) : (
                            <>
                              <button
                                onClick={() => M({ kind: "edit", record: r })}
                              >
                                Edit
                              </button>
                              {type === "users" && (
                                <>
                                  <button
                                    onClick={() =>
                                      M({ kind: "password", record: r })
                                    }
                                  >
                                    Reset password
                                  </button>
                                  {user.role === "director" &&
                                    ["branchAdmin", "teamAdmin"].includes(
                                      r.role,
                                    ) && (
                                      <button
                                        onClick={() =>
                                          M({ kind: "history", record: r })
                                        }
                                      >
                                        Historical access
                                      </button>
                                    )}
                                </>
                              )}
                              <button
                                className="danger"
                                disabled={act.busy}
                                onClick={() => {
                                  if (
                                    window.confirm(
                                      "Deactivate " +
                                        (r.displayName || r.name) +
                                        "?",
                                    )
                                  )
                                    act.run(() => org["delete" + cap](r.id));
                                }}
                              >
                                Delete
                              </button>
                            </>
                          ))}
                      </div>
                    </td>
                  </tr>
                );
              })}
              {!list.length && (
                <tr>
                  <td colSpan={6}>No records.</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
      {modal && (
        <OrgEditor
          key={modal.kind + modal.record?.id}
          {...{ org, user, team, teams, branches, cap, modal }}
          close={() => M(null)}
          done={() => {
            M(null);
            refresh();
            if (sub === "add") go("/" + section + "/all");
          }}
        />
      )}
    </>
  );
}
function OrgEditor({
  org,
  user,
  team,
  teams,
  branches,
  cap,
  modal,
  close,
  done,
}) {
  const r = modal.record,
    kind = modal.kind;
  const [name, N] = useState(r?.displayName || r?.name || ""),
    [username, U] = useState(r?.username || ""),
    [password, P] = useState(""),
    [current, C] = useState(""),
    [role, R] = useState(r?.role || rolesBelow(user.role).at(-1) || "agent"),
    [branch, B] = useState(
      r?.branchId || user.branchId || branches[0]?.id || "",
    ),
    [selected, T] = useState(r?.teamId || team || ""),
    [view, V] = useState(!!r?.historicalAccess?.view),
    [exp, X] = useState(!!r?.historicalAccess?.export);
  const act = useAction();
  const isTeamRole = ["teamAdmin", "superAgent", "agent"].includes(role);
  async function submit(e) {
    e.preventDefault();
    let body;
    if (kind === "password")
      return act.run(() => org.resetPassword(r.id, password, current), done);
    if (kind === "history")
      return act.run(
        () =>
          org.historicalAccess(r.id, { view, export: exp, operationId: op() }),
        done,
      );
    if (cap === "User") {
      body = {
        username,
        displayName: name,
        role,
        ...(role === "branchAdmin"
          ? { branchId: branch }
          : isTeamRole
            ? { teamId: selected }
            : {}),
      };
      if (!r) body.password = password;
    } else
      body = { name, ...(cap === "Team" && !r ? { branchId: branch } : {}) };
    return act.run(
      () => (r ? org["update" + cap](r.id, body) : org["create" + cap](body)),
      done,
    );
  }
  return (
    <Modal
      title={
        kind === "history"
          ? "Historical access"
          : kind === "password"
            ? "Reset password"
            : (r ? "Edit " : "Add ") + cap
      }
      onClose={close}
      busy={act.busy}
    >
      <form className="stack" onSubmit={submit}>
        <Notice text={act.error} error />
        {kind === "history" ? (
          <>
            <p>
              Separate permissions. Exporting historical records also requires
              view access.
            </p>
            <label>
              <input
                type="checkbox"
                checked={view}
                onChange={(e) => {
                  V(e.target.checked);
                  if (!e.target.checked) X(false);
                }}
              />{" "}
              View historical data
            </label>
            <label>
              <input
                type="checkbox"
                checked={exp}
                onChange={(e) => {
                  X(e.target.checked);
                  if (e.target.checked) V(true);
                }}
              />{" "}
              Export historical data
            </label>
          </>
        ) : kind === "password" ? (
          <>
            <Field label="New password">
              <input
                type="password"
                required
                value={password}
                onChange={(e) => P(e.target.value)}
              />
            </Field>
            <Field label="Your current password">
              <input
                type="password"
                required
                value={current}
                onChange={(e) => C(e.target.value)}
              />
            </Field>
          </>
        ) : (
          <>
            <Field label={cap === "User" ? "Display name" : "Name"}>
              <input
                value={name}
                required
                onChange={(e) => N(e.target.value)}
              />
            </Field>
            {cap === "User" && (
              <>
                <Field label="Username">
                  <input
                    value={username}
                    required
                    onChange={(e) => U(e.target.value)}
                  />
                </Field>
                {!r && (
                  <Field label="Password">
                    <input
                      type="password"
                      required
                      value={password}
                      onChange={(e) => P(e.target.value)}
                    />
                  </Field>
                )}
                <Field label="Role">
                  <select value={role} onChange={(e) => R(e.target.value)}>
                    {rolesBelow(user.role).map((x) => (
                      <option key={x} value={x}>
                        {ROLE_LABELS[x]}
                      </option>
                    ))}
                  </select>
                </Field>
              </>
            )}
            {((cap === "Team" && !r) ||
              (cap === "User" && role === "branchAdmin")) && (
              <Field label="Branch">
                <select
                  value={branch}
                  required
                  onChange={(e) => B(e.target.value)}
                >
                  {branches.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.name}
                    </option>
                  ))}
                </select>
              </Field>
            )}
            {cap === "User" && isTeamRole && (
              <Field label="Team">
                <select
                  required
                  value={selected}
                  onChange={(e) => T(e.target.value)}
                >
                  <option value="">Select team</option>
                  {teams.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name}
                    </option>
                  ))}
                </select>
              </Field>
            )}
          </>
        )}
        <button type="submit" className="primary" disabled={act.busy}>
          Save
        </button>
      </form>
    </Modal>
  );
}
export function Setup({ api, team, tables, tick, refresh, go }) {
  const shared = useRead(
      () =>
        team
          ? api.sharedColumns(team)
          : Promise.resolve({
              ok: true,
              value: { revision: "0", columns: [] },
            }),
      [team, tick],
    ),
    deleted = useRead(
      () =>
        team
          ? api.listTables(team, { deleted: true })
          : Promise.resolve({ ok: true, value: [] }),
      [team, tick],
    );
  const [form, F] = useState(null),
    [columnBucket, CB] = useState(""),
    act = useAction(refresh);
  const [name, N] = useState(""),
    [kind, K] = useState("dataset");
  function edit(t) {
    N(t?.name || "");
    K(t?.kind || "dataset");
    F(t || {});
  }
  return (
    <>
      <div className="row between">
        <h1>Setup Table</h1>
        <button
          className="primary"
          disabled={!team || !shared.value}
          onClick={() => edit(null)}
        >
          Create table
        </button>
      </div>
      <Notice text={act.error || shared.error || deleted.error} error />
      <Notice text={act.notice} />
      <div className="card">
        <h2>Tables</h2>
        <table className="simple-table">
          <thead>
            <tr>
              <th>Table</th>
              <th>Type</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {[...tables, ...(deleted.value || [])].map((t) => (
              <tr key={t.id}>
                <td>{t.name}</td>
                <td>{t.kind}</td>
                <td className="row">
                  {t.deletedAt ? (
                    <button
                      onClick={() =>
                        act.run(() =>
                          api.tableLifecycle(t.id, "restore", {
                            expectedSchemaRevision: t.schemaRevision,
                            operationId: op(),
                          }),
                        )
                      }
                    >
                      Restore
                    </button>
                  ) : (
                    <>
                      <button onClick={() => go("/tables/" + t.id)}>
                        Open
                      </button>
                      <button onClick={() => edit(t)}>Edit</button>
                      <button onClick={() => CB(t.id)}>Columns</button>
                      <button
                        className="danger"
                        onClick={() => {
                          if (
                            confirm(
                              "Delete empty table? Retained customer records prevent deletion.",
                            )
                          )
                            act.run(() =>
                              api.tableLifecycle(t.id, "delete", {
                                expectedSchemaRevision: t.schemaRevision,
                                operationId: op(),
                              }),
                            );
                        }}
                      >
                        Delete
                      </button>
                    </>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="card">
        <div className="row between">
          <h2>Columns</h2>
          <select
            aria-label="Column scope"
            value={columnBucket}
            onChange={(e) => CB(e.target.value)}
          >
            <option value="">Shared / fixed columns</option>
            {tables.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
          </select>
        </div>
        <ColumnManager
          key={columnBucket || team}
          {...{ api, team, tick, refresh }}
          tableId={columnBucket}
        />
      </div>
      {form && (
        <Modal
          title={form.id ? "Edit table" : "Create table"}
          onClose={() => F(null)}
          busy={act.busy}
        >
          <Notice text={act.error} error />
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              act.run(
                () =>
                  form.id
                    ? api.updateTable(form.id, {
                        name,
                        kind,
                        expectedSchemaRevision: form.schemaRevision,
                        operationId: op(),
                      })
                    : api.createTable(team, {
                        name,
                        kind,
                        expectedRevision: shared.value.revision,
                        operationId: op(),
                      }),
                () => F(null),
              );
            }}
          >
            <Field label="Name">
              <input
                required
                value={name}
                onChange={(e) => N(e.target.value)}
              />
            </Field>
            <Field label="Type">
              <select value={kind} onChange={(e) => K(e.target.value)}>
                <option value="dataset">Dataset</option>
                <option value="general">General</option>
              </select>
            </Field>
            <button className="primary" disabled={act.busy}>
              Save
            </button>
          </form>
        </Modal>
      )}
    </>
  );
}
function ColumnManager({ api, team, tableId, tick, refresh }) {
  const read = useRead(
    () => (tableId ? api.customColumns(tableId) : api.sharedColumns(team)),
    [team, tableId, tick],
  );
  const update = (body) =>
      tableId
        ? api.updateCustomColumns(tableId, body)
        : api.updateSharedColumns(team, body),
    preview = (body) =>
      tableId
        ? api.previewCustomPurge(tableId, body)
        : api.previewSharedPurge(team, body);
  const act = useAction(refresh);
  const [form, F] = useState(null),
    [name, N] = useState(""),
    [key, K] = useState(""),
    [type, T] = useState("text"),
    [opts, O] = useState(""),
    [pos, P] = useState(""),
    [purge, PU] = useState(null);
  function edit(c) {
    F(c || {});
    N(c?.label || "");
    K(c?.key || "");
    T(c?.type || "text");
    O((c?.options || []).join("\n"));
    P(c?.position ?? "");
  }
  const revision = read.value?.revision;
  return (
    <>
      <Notice text={read.error || act.error} error />
      <Notice text={act.notice} />
      <button
        disabled={!revision && revision !== "0"}
        onClick={() => edit(null)}
      >
        Add column
      </button>
      {read.loading ? (
        <Loading />
      ) : (
        <div className="scroll">
          <table className="simple-table">
            <thead>
              <tr>
                <th>Column</th>
                <th>Type</th>
                <th>State</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {(read.value?.columns || []).map((c) => (
                <tr key={c.id}>
                  <td>
                    {c.label}
                    {c.origin === "fixed" ? " · System" : ""}
                  </td>
                  <td>{c.type}</td>
                  <td>{c.state}</td>
                  <td className="row">
                    {c.state === "deleted" ? (
                      <>
                        <button
                          onClick={() =>
                            act.run(() =>
                              update({
                                action: "restore",
                                columnId: c.id,
                                expectedRevision: revision,
                                operationId: op(),
                              }),
                            )
                          }
                        >
                          Restore
                        </button>
                        <button
                          className="danger"
                          onClick={() =>
                            PU({
                              action: "purge",
                              columnId: c.id,
                              expectedRevision: revision,
                            })
                          }
                        >
                          Purge
                        </button>
                      </>
                    ) : (
                      <>
                        {(c.origin !== "fixed" || c.key === "feedback") && (
                          <button onClick={() => edit(c)}>Edit</button>
                        )}
                        {c.origin !== "fixed" && (
                          <button
                            className="danger"
                            onClick={() => {
                              if (confirm("Recoverably delete this column?"))
                                act.run(() =>
                                  update({
                                    action: "delete",
                                    columnId: c.id,
                                    expectedRevision: revision,
                                    operationId: op(),
                                  }),
                                );
                            }}
                          >
                            Delete
                          </button>
                        )}
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {form && (
        <Modal
          title={form.id ? "Edit column" : "Create column"}
          busy={act.busy}
          onClose={() => F(null)}
        >
          <Notice text={act.error} error />
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              const options =
                type === "choices"
                  ? opts
                      .split("\n")
                      .map((v) => v.trim())
                      .filter(Boolean)
                  : [];
              const body = {
                action: form.id ? "update" : "create",
                expectedRevision: revision,
                operationId: op(),
                ...(form.id
                  ? { columnId: form.id }
                  : {
                      key:
                        key || name.toLowerCase().replace(/[^a-z0-9]+/g, "_"),
                    }),
                ...(form.origin === "fixed"
                  ? { options }
                  : {
                      label: name,
                      type,
                      options,
                      ...(pos !== "" ? { position: Number(pos) } : {}),
                    }),
              };
              act.run(
                () => update(body),
                () => F(null),
              );
            }}
          >
            {form.origin !== "fixed" && (
              <>
                <Field label="Label">
                  <input
                    required
                    value={name}
                    onChange={(e) => N(e.target.value)}
                  />
                </Field>
                {!form.id && (
                  <Field label="Key (optional)">
                    <input value={key} onChange={(e) => K(e.target.value)} />
                  </Field>
                )}
                <Field label="Type">
                  <select value={type} onChange={(e) => T(e.target.value)}>
                    {["text", "date", "choices"].map((x) => (
                      <option key={x}>{x}</option>
                    ))}
                  </select>
                </Field>
                <Field label="Position (optional)">
                  <input
                    type="number"
                    min="0"
                    value={pos}
                    onChange={(e) => P(e.target.value)}
                  />
                </Field>
              </>
            )}
            {type === "choices" && (
              <Field label="Choices (one per line)">
                <textarea
                  rows={6}
                  value={opts}
                  onChange={(e) => O(e.target.value)}
                />
              </Field>
            )}
            <button className="primary" disabled={act.busy}>
              Save
            </button>
          </form>
        </Modal>
      )}
      {purge && (
        <Confirmation
          title="Permanently purge column"
          details="Stored values, history values and permissions will be irreversibly removed."
          preview={() => preview(purge)}
          commit={(token, id) =>
            update({ ...purge, previewToken: token, operationId: id })
          }
          onClose={() => PU(null)}
          onDone={() => {
            PU(null);
            refresh();
          }}
        />
      )}
    </>
  );
}
export function Permissions({ api, team, tick, refresh }) {
  const read = useRead(() => api.org.permissionSnapshot(team), [team, tick]);
  const snap = read.value;
  const [tableId, T] = useState(""),
    [agent, A] = useState(""),
    [entries, E] = useState({});
  const act = useAction(refresh);
  const table = snap?.tables.find((t) => t.id === tableId) || snap?.tables[0];
  const modeFor = (col, agentId) =>
    snap?.settings.find(
      (s) =>
        s.tableId === table?.id &&
        s.columnId === col.id &&
        s.agentId === agentId,
    )?.mode ||
    snap?.settings.find(
      (s) =>
        s.tableId === table?.id && s.columnId === col.id && s.agentId === null,
    )?.mode ||
    "read";
  useEffect(() => {
    E(
      Object.fromEntries(
        (table?.columns || []).map((c) => [c.id, modeFor(c, agent || null)]),
      ),
    );
  }, [snap, table?.id, agent]);
  function submit(action) {
    const body = {
      action,
      tableId: table.id,
      expectedRevision: snap.revision,
      operationId: op(),
      ...(agent && action !== "applyAll" ? { agentId: agent } : {}),
      ...(action !== "resetAgent" ? { entries } : {}),
      ...(action === "applyAll"
        ? {
            confirmedReplaced: snap.settings.filter(
              (s) =>
                s.tableId === table.id &&
                s.agentId &&
                Object.hasOwn(entries, s.columnId) &&
                entries[s.columnId] !== s.mode,
            ).length,
          }
        : {}),
    };
    if (
      action === "applyAll" &&
      !confirm("Apply these modes to all active regular agents?")
    )
      return;
    act.run(() => api.org.updatePermissions(team, body));
  }
  return (
    <>
      <h1>Column permissions</h1>
      <Notice text={read.error || act.error} error />
      <Notice text={act.notice} />
      {read.loading ? (
        <Loading />
      ) : table ? (
        <div className="card">
          <div className="row">
            <Field label="Table">
              <select value={table.id} onChange={(e) => T(e.target.value)}>
                {snap.tables.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Permission target">
              <select value={agent} onChange={(e) => A(e.target.value)}>
                <option value="">Team defaults</option>
                {snap.agents.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name}
                  </option>
                ))}
              </select>
            </Field>
          </div>
          <table className="simple-table">
            <thead>
              <tr>
                <th>Column</th>
                <th>Access</th>
              </tr>
            </thead>
            <tbody>
              {table.columns.map((c) => (
                <tr key={c.id}>
                  <td>{c.label}</td>
                  <td>
                    <select
                      aria-label={c.label + " permission"}
                      value={entries[c.id] || "read"}
                      onChange={(e) =>
                        E((x) => ({ ...x, [c.id]: e.target.value }))
                      }
                    >
                      {[
                        "hidden",
                        "read",
                        ...(!c.readOnly && !c.computed ? ["edit"] : []),
                      ].map((x) => (
                        <option key={x}>{x}</option>
                      ))}
                    </select>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="row">
            <button
              className="primary"
              disabled={act.busy}
              onClick={() => submit(agent ? "agent" : "default")}
            >
              Save permissions
            </button>
            {agent && (
              <button disabled={act.busy} onClick={() => submit("resetAgent")}>
                Reset individual overrides
              </button>
            )}
            <button disabled={act.busy} onClick={() => submit("applyAll")}>
              Apply to all agents
            </button>
          </div>
        </div>
      ) : (
        <div className="card">No tables.</div>
      )}
    </>
  );
}
export function ImportPanel({
  api,
  table,
  columns,
  schemaRevision,
  close,
  done,
}) {
  const [file, F] = useState(null),
    [mapping, M] = useState({}),
    [sheet, S] = useState(""),
    [body, B] = useState(null),
    [err, E] = useState(""),
    [busy, Busy] = useState(false),
    [headers, H] = useState([]),
    [sheets, Sheets] = useState([]),
    [base64, Base] = useState("");
  const editable = columns.filter(
    (c) =>
      (!c.readOnly && !c.computed && !c.ownerTableId) ||
      (!c.readOnly && !c.computed && c.ownerTableId === table.id),
  );
  async function openFile(f) {
    F(f);
    E("");
    H([]);
    M({});
    if (!f) return;
    if (!f.name.toLowerCase().endsWith(".xlsx") || f.size > 1500000) {
      E("Choose an .xlsx workbook, maximum 1.5 MB.");
      return;
    }
    Busy(true);
    try {
      const bytes = new Uint8Array(await f.arrayBuffer());
      let raw = "";
      for (let i = 0; i < bytes.length; i += 32768)
        raw += String.fromCharCode(...bytes.subarray(i, i + 32768));
      const b = btoa(raw);
      Base(b);
      const r = await api.inspectWorkbook(table.id, { workbookBase64: b });
      if (!r.ok) {
        E(displayError(r));
        return;
      }
      Sheets(r.value.sheets);
      S(r.value.sheet);
      H(r.value.headers);
      M(
        Object.fromEntries(
          editable
            .filter(
              (c) =>
                r.value.headers.includes(c.label) ||
                r.value.headers.includes(c.key),
            )
            .map((c) => [
              c.id,
              r.value.headers.includes(c.label) ? c.label : c.key,
            ]),
        ),
      );
    } finally {
      Busy(false);
    }
  }
  async function selectSheet(s) {
    S(s);
    Busy(true);
    try {
      const r = await api.inspectWorkbook(table.id, {
        workbookBase64: base64,
        sheet: s,
      });
      if (r.ok) {
        H(r.value.headers);
        M(
          Object.fromEntries(
            editable
              .filter(
                (c) =>
                  r.value.headers.includes(c.label) ||
                  r.value.headers.includes(c.key),
              )
              .map((c) => [
                c.id,
                r.value.headers.includes(c.label) ? c.label : c.key,
              ]),
          ),
        );
      } else E(displayError(r));
    } finally {
      Busy(false);
    }
  }
  if (body)
    return (
      <Confirmation
        title="Review upload"
        details="Phone text is preserved when the source contains text or a supported Excel zero mask. Duplicates are allowed, with warnings."
        preview={() => api.previewImport(table.id, body)}
        commit={(token, id) => api.importRows(table.id, body, token, id)}
        onClose={() => B(null)}
        onDone={done}
      />
    );
  return (
    <Modal title="Upload Excel dataset" onClose={close} busy={busy}>
      <Notice text={err} error />
      <Field label="Workbook (.xlsx)">
        <input
          type="file"
          accept=".xlsx"
          onChange={(e) => openFile(e.target.files?.[0])}
        />
      </Field>
      {busy && <Loading>Reading workbook headers…</Loading>}
      {headers.length > 0 && (
        <>
          <Field label="Worksheet">
            <select value={sheet} onChange={(e) => selectSheet(e.target.value)}>
              {sheets.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          </Field>
          <p>
            Map worksheet headers onto editable columns. Unmapped columns are
            left blank.
          </p>
          <div className="scroll">
            <table className="simple-table">
              <thead>
                <tr>
                  <th>System column</th>
                  <th>Excel header</th>
                </tr>
              </thead>
              <tbody>
                {editable.map((c) => (
                  <tr key={c.id}>
                    <td>{c.label}</td>
                    <td>
                      <select
                        aria-label={"Map " + c.label}
                        value={mapping[c.id] || ""}
                        onChange={(e) =>
                          M((m) => ({ ...m, [c.id]: e.target.value }))
                        }
                      >
                        <option value="">Skip</option>
                        {headers.map((h) => (
                          <option key={h} value={h}>
                            {h}
                          </option>
                        ))}
                      </select>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      <button
        className="primary"
        disabled={busy || !base64 || !Object.values(mapping).some(Boolean)}
        onClick={() =>
          B({
            filename: file.name,
            workbookBase64: base64,
            sheet,
            mapping: Object.fromEntries(
              Object.entries(mapping).filter(([k, v]) => v),
            ),
            expectedSchemaRevision: schemaRevision,
          })
        }
      >
        Preview import
      </button>
    </Modal>
  );
}
export function BatchPanel({
  api,
  table,
  schemaRevision,
  tick,
  refresh,
  close,
}) {
  const [from, F] = useState(""),
    [until, U] = useState(""),
    [offset, O] = useState(0),
    [selected, S] = useState(new Set()),
    [confirm, C] = useState(null),
    [notice, N] = useState("");
  const read = useRead(
    () =>
      api.batches(table.id, {
        limit: 50,
        offset,
        ...(from ? { uploadedFrom: new Date(from).toISOString() } : {}),
        ...(until ? { uploadedUntil: new Date(until).toISOString() } : {}),
      }),
    [table.id, tick, from, until, offset],
  );
  const rows = read.value || [];
  function action(restore) {
    const body = {
      action: restore ? "restoreBatches" : "archiveBatches",
      batchIds: [...selected],
      expectedSchemaRevision: schemaRevision,
    };
    C({
      title: restore ? "Restore upload batches" : "Archive upload batches",
      preview: () => api.previewArchive(table.id, body),
      commit: (t, id) => api.archive(table.id, body, t, id),
      details:
        "General memberships are not removed. Individual exclusions remain independent.",
    });
  }
  if (confirm)
    return (
      <Confirmation
        {...confirm}
        onClose={() => C(null)}
        onDone={() => {
          C(null);
          S(new Set());
          N("Completed.");
          refresh();
        }}
      />
    );
  return (
    <Modal title="Upload batches" onClose={close}>
      <Notice text={read.error} error />
      <Notice text={notice} />
      <div className="row">
        <Field label="Uploaded from">
          <input
            type="datetime-local"
            value={from}
            onChange={(e) => {
              F(e.target.value);
              O(0);
              S(new Set());
            }}
          />
        </Field>
        <Field label="Uploaded until">
          <input
            type="datetime-local"
            value={until}
            onChange={(e) => {
              U(e.target.value);
              O(0);
              S(new Set());
            }}
          />
        </Field>
      </div>
      {read.loading ? (
        <Loading />
      ) : (
        <div className="scroll">
          <table className="simple-table">
            <thead>
              <tr>
                <th></th>
                <th>Upload</th>
                <th>Rows</th>
                <th>State</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((b) => (
                <tr key={b.id}>
                  <td>
                    <input
                      type="checkbox"
                      aria-label={"Select batch " + b.filename}
                      checked={selected.has(b.id)}
                      onChange={(e) =>
                        S((old) => {
                          const x = new Set(old);
                          e.target.checked ? x.add(b.id) : x.delete(b.id);
                          return x;
                        })
                      }
                    />
                  </td>
                  <td>
                    {b.filename}
                    <br />
                    <small>{fmt(b.uploadedAt)}</small>
                  </td>
                  <td>{b.initialCount}</td>
                  <td>{b.archivedAt ? "Archived" : "Active"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="row">
        <button
          disabled={!offset}
          onClick={() => {
            O((x) => Math.max(0, x - 50));
            S(new Set());
          }}
        >
          Previous
        </button>
        <button
          disabled={rows.length < 50}
          onClick={() => {
            O((x) => x + 50);
            S(new Set());
          }}
        >
          Next
        </button>
        <button disabled={!selected.size} onClick={() => action(false)}>
          Archive selected
        </button>
        <button disabled={!selected.size} onClick={() => action(true)}>
          Restore selected
        </button>
      </div>
    </Modal>
  );
}
export function TeamTrash({ api, team, tables, user, tick, refresh, go }) {
  const [page, P] = useState(1),
    [size, S] = useState(50),
    [search, Q] = useState(""),
    [allDates, A] = useState(false),
    [selected, Sel] = useState(new Set()),
    [target, T] = useState(""),
    [confirm, C] = useState(null);
  const act = useAction(refresh);
  const read = useRead(
    () => api.trashQuery(team, { page, pageSize: size, search, allDates }),
    [team, tick, page, size, search, allDates],
  );
  const rows = read.value?.rows || [];
  const reset = () => Sel(new Set());
  function restore() {
    const body = {
      rowIds: [...selected],
      allDates,
      ...(target ? { targetTableId: target } : {}),
    };
    C({
      title: "Restore Trash records",
      preview: () => api.previewRestore(team, body),
      commit: (t, id) => api.restoreTrash(team, body, t, id),
      details: "Restore to previous general table or the selected target.",
    });
  }
  return (
    <>
      <div className="row between">
        <h1>Team Trash</h1>
        <button onClick={() => go("/tables")}>Table list</button>
      </div>
      <Notice text={act.error || read.error} error />
      <div className="card">
        <div className="row">
          <input
            aria-label="Search Trash"
            value={search}
            placeholder="Search Trash"
            onChange={(e) => {
              Q(e.target.value);
              P(1);
              reset();
            }}
          />
          {user.historicalAccess?.view && (
            <label>
              <input
                type="checkbox"
                checked={allDates}
                onChange={(e) => {
                  A(e.target.checked);
                  P(1);
                  reset();
                }}
              />{" "}
              All retained dates
            </label>
          )}
          <select
            value={target}
            onChange={(e) => T(e.target.value)}
            aria-label="Restore destination"
          >
            <option value="">Previous general table</option>
            {tables
              .filter((t) => t.kind === "general")
              .map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
          </select>
          <button disabled={!selected.size || read.loading} onClick={restore}>
            Restore selected
          </button>
          <button
            disabled={(allDates && !user.historicalAccess?.export) || act.busy}
            onClick={() =>
              act.run(
                () =>
                  api.exportTrash(team, {
                    allDates,
                    search,
                    ...(selected.size ? { rowIds: [...selected] } : {}),
                  }),
                workbookDownload,
              )
            }
          >
            Export Trash
          </button>
        </div>
        {read.loading ? (
          <Loading />
        ) : (
          <div className="scroll">
            <table className="simple-table">
              <thead>
                <tr>
                  <th></th>
                  <th>Row #</th>
                  <th>Previous destination</th>
                  <th>Trashed at</th>
                  <th>Trashed by</th>
                  <th>Customer</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id}>
                    <td>
                      <input
                        type="checkbox"
                        aria-label={"Select row " + r.rowNumber}
                        checked={selected.has(r.id)}
                        onChange={(e) =>
                          Sel((old) => {
                            const x = new Set(old);
                            e.target.checked ? x.add(r.id) : x.delete(r.id);
                            return x;
                          })
                        }
                      />
                    </td>
                    <td>{r.rowNumber}</td>
                    <td>{r.previousTableName}</td>
                    <td>{fmt(r.trashAt)}</td>
                    <td>{r.trashBy}</td>
                    <td>
                      {r.columns
                        .filter((c) => r.values[c.id])
                        .map((c) => (
                          <div key={c.id}>
                            <small>{c.label}</small> {r.values[c.id]}
                          </div>
                        ))}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <Pager
          page={page}
          size={size}
          total={read.value?.filteredTotal || 0}
          disabled={read.loading}
          onPage={(p) => {
            P(p);
            reset();
          }}
          onSize={(s) => {
            S(s);
            P(1);
            reset();
          }}
        />
      </div>
      {confirm && (
        <Confirmation
          {...confirm}
          onClose={() => C(null)}
          onDone={() => {
            C(null);
            reset();
            refresh();
          }}
        />
      )}
    </>
  );
}
export function Exports({ api, user, tables, team }) {
  const [t, T] = useState(tables[0]?.id || ""),
    [search, S] = useState(""),
    [all, A] = useState(false),
    [archive, R] = useState(""),
    [inc, I] = useState(false);
  const act = useAction();
  const trash = t === "trash",
    selected = tables.find((x) => x.id === t);
  async function download() {
    await act.run(
      () =>
        trash
          ? api.exportTrash(team, { search, allDates: all })
          : api.exportRows(t, {
              search,
              view: "personal",
              allDates: all,
              ...(archive ? { archiveScope: archive } : {}),
              includeDeletedColumns: inc,
            }),
      workbookDownload,
    );
  }
  return (
    <>
      <h1>Export Data</h1>
      <div className="card">
        <Notice text={act.error} error />
        <Notice text={act.notice} />
        <Field label="Source">
          <select
            value={t}
            onChange={(e) => {
              T(e.target.value);
              R("");
              I(false);
            }}
          >
            <option value="">Select table</option>
            {tables.map((x) => (
              <option key={x.id} value={x.id}>
                {x.name}
              </option>
            ))}
            <option value="trash">Team Trash</option>
          </select>
        </Field>
        <Field label="Search (optional)">
          <input value={search} onChange={(e) => S(e.target.value)} />
        </Field>
        <label>
          <input
            type="checkbox"
            checked={all}
            disabled={!user.historicalAccess?.export}
            onChange={(e) => A(e.target.checked)}
          />{" "}
          All retained dates (historical export permission)
        </label>
        <small>
          Default: current and previous calendar months. Export access is
          checked by Django.
        </small>
        {selected?.kind === "dataset" && (
          <Field label="Dataset scope">
            <select value={archive} onChange={(e) => R(e.target.value)}>
              <option value="">Active</option>
              <option value="archived">Archived</option>
              <option value="all">All dataset membership</option>
            </select>
          </Field>
        )}
        {!trash && (
          <label>
            <input
              type="checkbox"
              checked={inc}
              onChange={(e) => I(e.target.checked)}
            />{" "}
            Include recoverable deleted columns
          </label>
        )}
        <button
          className="primary"
          disabled={!t || act.busy}
          onClick={download}
        >
          Export Excel
        </button>
      </div>
    </>
  );
}
export function RowHistory({ api, table, rowId, tick, go }) {
  const [historical, H] = useState(false);
  useEffect(
    () => H(new URLSearchParams(location.search).get("historical") === "true"),
    [],
  );
  const read = useRead(
    () => api.history(table.id, rowId, { historical }),
    [table.id, rowId, tick, historical],
  );
  return (
    <>
      <div className="row between">
        <h1>Row {read.value?.rowNumber || ""} history</h1>
        <button onClick={() => go("/tables/" + table.id)}>Back to table</button>
      </div>
      <Notice text={read.error} error />
      {read.loading ? (
        <Loading />
      ) : (
        <div className="card scroll">
          <table className="simple-table">
            <thead>
              <tr>
                {[
                  "Time",
                  "Actor",
                  "Action",
                  "Column",
                  "Before",
                  "After",
                  "From",
                  "To",
                ].map((x) => (
                  <th key={x}>{x}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {(read.value?.events || []).map((e) => (
                <tr key={e.id}>
                  <td>{fmt(e.at)}</td>
                  <td>{e.actorName}</td>
                  <td>{e.type}</td>
                  <td>{e.columnLabel}</td>
                  <td>{e.before ?? "—"}</td>
                  <td>{e.after ?? "—"}</td>
                  <td>{e.fromTable}</td>
                  <td>{e.toTable}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
