"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import {
  FaHeadset,
  FaHome,
  FaTable,
  FaDatabase,
  FaLayerGroup,
  FaCodeBranch,
  FaUsers,
  FaUser,
  FaList,
  FaPlusCircle,
  FaTrashAlt,
  FaLock,
  FaFileExcel,
  FaPalette,
  FaSlidersH,
  FaChevronDown,
  FaSignOutAlt,
} from "react-icons/fa";
import {
  createDjangoCollabClient,
  subscribeTeam,
} from "../lib/org/djangoCollabClient.mjs";
import {
  THEMES,
  themePalette,
  themeStyle,
  themeKey,
  normalizeTheme,
} from "../lib/org/themePrefs.js";
import {
  buildSidebarGroups,
  itemActive,
  pathMatches,
  activeGroupIds,
} from "../lib/org/sidebarNav.js";
import { ROLE_LABELS } from "../lib/org/roles.js";
import {
  isAdmin,
  safeScope,
  displayError,
  leaseMatches,
} from "../lib/org/realState.mjs";
import { Loading, Notice, Field } from "./Common.jsx";
import Workspace from "./Workspace.jsx";
import {
  Organization,
  Setup,
  Permissions,
  Exports,
  TeamTrash,
  RowHistory,
} from "./Management.jsx";
const api = createDjangoCollabClient();
const icons = {
  home: FaHome,
  tables: FaTable,
  dataset: FaDatabase,
  general: FaLayerGroup,
  table: FaTable,
  branch: FaCodeBranch,
  team: FaUsers,
  user: FaUser,
  list: FaList,
  add: FaPlusCircle,
  trash: FaTrashAlt,
  lock: FaLock,
  setup: FaSlidersH,
  export: FaFileExcel,
  palette: FaPalette,
};
function Sidebar({
  user,
  branches,
  teams,
  team,
  tables,
  loading,
  path,
  go,
  pick,
  logout,
}) {
  const [expanded, E] = useState({ datasets: true, generals: true });
  const [branch, B] = useState("");
  useEffect(
    () =>
      B(
        (old) =>
          teams.find((t) => t.id === team)?.branchId ||
          user.branchId ||
          old ||
          branches[0]?.id ||
          "",
      ),
    [team, teams, branches, user.branchId],
  );
  const groups = buildSidebarGroups({
    user,
    teamId: team,
    tables: tables.map((t) => ({ ...t, tableType: t.kind })),
    ready: !loading,
  });
  useEffect(
    () =>
      E((v) => ({
        ...v,
        ...Object.fromEntries(
          activeGroupIds(groups, path).map((x) => [x, true]),
        ),
      })),
    [path],
  );
  const nav = (item, nested = false) => {
    const Icon = icons[item.icon] || FaTable;
    return (
      <li key={item.id}>
        {item.items ? (
          <>
            <button
              className={
                "ops-nav-link ops-nav-toggle " +
                (itemActive(path, item) ? "has-current" : "")
              }
              aria-expanded={!!expanded[item.id]}
              onClick={() => E((p) => ({ ...p, [item.id]: !p[item.id] }))}
            >
              <Icon className="ops-nav-icon" />
              <span className="ops-nav-label">{item.label}</span>
              <FaChevronDown className="ops-nav-chevron" />
            </button>
            {expanded[item.id] && (
              <ul className="ops-nav-children">
                {item.items.length ? (
                  item.items.map((x) => nav(x, true))
                ) : (
                  <li className="ops-nav-empty">{item.empty}</li>
                )}
              </ul>
            )}
          </>
        ) : (
          <a
            href={item.path}
            onClick={(e) => {
              e.preventDefault();
              go(item.path);
            }}
            className={
              "ops-nav-link " +
              (nested ? "ops-nav-child " : "") +
              (itemActive(path, item) ? "is-current" : "")
            }
            aria-current={pathMatches(path, item.path) ? "page" : undefined}
          >
            <Icon className="ops-nav-icon" />
            <span className="ops-nav-label">{item.label}</span>
          </a>
        )}
      </li>
    );
  };
  return (
    <aside className="sidebar" id="ops-sidebar">
      <div className="sidebar-brand">
        <span className="ops-brand-mark">
          <FaHeadset />
        </span>
        <h1>The Best</h1>
      </div>
      <div className="ops-sidebar-scope">
        <div className="ops-scope-card">
          <span className="ops-scope-kicker">Working scope</span>
          {user.teamId ? (
            <>
              <div className="ops-scope-team">
                {teams.find((x) => x.id === team)?.name || "Team"}
              </div>
              <small>{teams.find((x) => x.id === team)?.branchName}</small>
            </>
          ) : (
            <div className="ops-scope-selects">
              {user.role === "director" && (
                <label className="ops-scope-field">
                  <span>Branch</span>
                  <select
                    className="ops-scope-select"
                    aria-label="Branch scope"
                    value={branch}
                    onChange={(e) => {
                      B(e.target.value);
                      pick(
                        teams.find((t) => t.branchId === e.target.value)?.id ||
                          "",
                      );
                    }}
                  >
                    {branches.map((b) => (
                      <option key={b.id} value={b.id}>
                        {b.name}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <label className="ops-scope-field">
                <span>Team</span>
                <select
                  aria-label="Team scope"
                  className="ops-scope-select"
                  value={team}
                  onChange={(e) => pick(e.target.value)}
                >
                  <option value="">Select a team</option>
                  {teams
                    .filter((t) => !branch || t.branchId === branch)
                    .map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.name}
                      </option>
                    ))}
                </select>
              </label>
            </div>
          )}
        </div>
      </div>
      <nav className="sidebar-nav">
        {groups.map((g) => (
          <section
            key={g.id}
            className={"ops-nav-section ops-nav-section-" + g.id}
          >
            {g.label && <h2 className="ops-nav-heading">{g.label}</h2>}
            <ul className="ops-nav-list">{g.items.map((x) => nav(x))}</ul>
          </section>
        ))}
      </nav>
      <footer className="ops-sidebar-account">
        <div className="ops-account-profile">
          <span className="ops-account-avatar">
            {user.displayName.slice(0, 2).toUpperCase()}
          </span>
          <div className="ops-account-details">
            <strong data-testid="actor-name">{user.displayName}</strong>
            <small>{ROLE_LABELS[user.role]}</small>
          </div>
        </div>
        <button className="ops-sign-out" onClick={logout}>
          <FaSignOutAlt /> Sign out
        </button>
      </footer>
    </aside>
  );
}
function Login({ onLogin, initialError }) {
  const [username, U] = useState(""),
    [password, P] = useState(""),
    [error, E] = useState(initialError || ""),
    [busy, B] = useState(false);
  async function submit(e) {
    e.preventDefault();
    B(true);
    E("");
    let r = await api.org.authenticate(username, password);
    P("");
    B(false);
    if (r.ok) onLogin(r.value);
    else E(displayError(r));
  }
  return (
    <main className="login">
      <form className="card" onSubmit={submit}>
        <div className="row">
          <FaHeadset size={28} color="#1d4ed8" />
          <h1>The Best</h1>
        </div>
        <h2>Sign in</h2>
        <p className="muted">Use your organization account.</p>
        <Notice text={error} error />
        <Field label="Username">
          <input
            autoComplete="username"
            value={username}
            onChange={(e) => U(e.target.value)}
            required
          />
        </Field>
        <Field label="Password">
          <input
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => P(e.target.value)}
            required
          />
        </Field>
        <button className="primary" type="submit" disabled={busy}>
          {busy ? "Signing in…" : "Sign in"}
        </button>
        <small>
          First-time setup is performed with the Django bootstrap command.
        </small>
      </form>
    </main>
  );
}
export default function Operations() {
  const router = useRouter(),
    path = usePathname();
  const [auth, A] = useState({ loading: true, user: null, error: "" }),
    [org, O] = useState({ branches: [], teams: [], loading: true }),
    [team, T] = useState(null),
    [catalog, C] = useState({ team: "", tables: [], loading: true, error: "" }),
    [tick, K] = useState(0),
    [live, L] = useState("connecting"),
    [theme, H] = useState("ocean"),
    [work, W] = useState([]),
    [globalError, G] = useState(""),
    [draft, D] = useState(false),
    [workingBusy, WB] = useState(false);
  const tokens = useRef(new Map()),
    scopeRef = useRef(""),
    authRef = useRef(null),
    checkRef = useRef(0),
    current = useRef({}),
    draftRef = useRef(false);
  const user = auth.user;
  current.current = { team, user };
  scopeRef.current = team;
  authRef.current = user;
  draftRef.current = draft;
  const refresh = useCallback(() => K((n) => n + 1), []);
  const clear = useCallback((error = "") => {
    checkRef.current++;
    tokens.current.clear();
    A({ loading: false, user: null, error });
    T(null);
    C({ team: "", tables: [], loading: true, error: "" });
    O({ branches: [], teams: [], loading: true });
    W([]);
    D(false);
    G("");
  }, []);
  const checkAuth = useCallback(
    async (initial = false) => {
      const seq = ++checkRef.current;
      const r = await api.org.currentUser();
      if (seq !== checkRef.current) return;
      if (r.ok) {
        if (authRef.current && authRef.current.id !== r.value.id) {
          tokens.current.clear();
          W([]);
          D(false);
          T(null);
          C({ team: "", tables: [], loading: true, error: "" });
        }
        A({ loading: false, user: r.value, error: "" });
      } else if (r.status === 401 || r.status === 403) clear();
      else if (initial)
        A({ loading: false, user: null, error: displayError(r) });
      else
        G(
          "Connection interrupted; writes paused until the server is available.",
        );
    },
    [clear],
  );
  useEffect(() => {
    void checkAuth(true);
    const id = setInterval(() => void checkAuth(), 15000);
    return () => {
      clearInterval(id);
      checkRef.current++;
    };
  }, [checkAuth]);
  const onLogin = (u) => {
    checkRef.current++;
    tokens.current.clear();
    A({ loading: false, user: u, error: "" });
    G("");
    router.replace("/tables");
    refresh();
  };
  useEffect(() => {
    if (!user) return;
    try {
      H(normalizeTheme(localStorage.getItem(themeKey(user.id))));
    } catch {
      H("ocean");
    }
  }, [user?.id]);
  useEffect(() => {
    if (!user) return;
    const f = (e) => {
      if (e.key === themeKey(user.id)) H(normalizeTheme(e.newValue));
    };
    window.addEventListener("storage", f);
    return () => window.removeEventListener("storage", f);
  }, [user?.id]);
  const setTheme = (id) => {
    H(id);
    try {
      localStorage.setItem(themeKey(user.id), id);
    } catch {}
  };
  useEffect(() => {
    if (!user) return;
    let valid = true;
    Promise.all([api.org.listBranches(), api.org.listTeams()]).then(
      ([b, t]) => {
        if (!valid) return;
        if (!t.ok) {
          if ([401, 403].includes(t.status)) void checkAuth();
          else G(displayError(t));
          O({ branches: [], teams: [], loading: false });
          T(null);
          return;
        }
        O({ branches: b.ok ? b.value : [], teams: t.value, loading: false });
        T((old) => {
          let requested = old;
          if (requested === null && !user.teamId) {
            try {
              requested = localStorage.getItem(
                "ops-real-scope-ui-v1:" + user.id,
              );
            } catch {}
          }
          return safeScope(user, t.value, requested);
        });
      },
    );
    return () => {
      valid = false;
    };
  }, [user?.id, user?.authRevision, tick]);
  useEffect(() => {
    if (!user || !team) {
      C({ team: "", tables: [], loading: false, error: "" });
      return;
    }
    let valid = true;
    C((s) =>
      s.team === team ? s : { team, tables: [], loading: true, error: "" },
    );
    api.listTables(team).then((r) => {
      if (!valid) return;
      if (r.ok) {
        C({ team, tables: r.value, loading: false, error: "" });
        G("");
      } else {
        C({ team, tables: [], loading: false, error: displayError(r) });
        if ([401, 403].includes(r.status)) void checkAuth();
      }
    });
    return () => {
      valid = false;
    };
  }, [user?.id, user?.authRevision, team, tick]);
  useEffect(() => {
    if (!user || !team) return;
    L("connecting");
    const sub = subscribeTeam(api, team, {
      onChange: () => {
        refresh();
        void checkAuth();
      },
      onStatus: L,
      onRevoked: () => {
        C({
          team,
          tables: [],
          loading: false,
          error: "Access changed. Select an authorized team.",
        });
        tokens.current.clear();
        W([]);
        void checkAuth();
        refresh();
      },
    });
    return () => sub.stop();
  }, [user?.id, team, refresh, checkAuth]);
  const refreshWork = useCallback(async () => {
    const actor = authRef.current?.id,
      captured = new Map(tokens.current);
    const r = await api.mine();
    if (authRef.current?.id !== actor) return;
    if (r.ok) {
      W(r.value.leases);
      for (const [k, v] of captured) {
        if (tokens.current.get(k) !== v) continue;
        const m = r.value.leases.find(
          (l) => l.rowId === v.rowId && l.kind === v.kind,
        );
        if (!leaseMatches(v, m)) tokens.current.delete(k);
      }
    } else if ([401, 403].includes(r.status)) {
      tokens.current.clear();
      W([]);
      void checkAuth();
    }
  }, [checkAuth]);
  useEffect(() => {
    if (!user) return;
    void refreshWork();
  }, [user?.id, tick, refreshWork]);
  const remember = (lease, tableId) => {
    tokens.current.set(lease.kind + ":" + lease.rowId, { ...lease, tableId });
    void refreshWork();
  };
  const getToken = (kind, id) => tokens.current.get(kind + ":" + id);
  const forget = (kind, id) => {
    tokens.current.delete(kind + ":" + id);
    void refreshWork();
  };
  useEffect(() => {
    if (!user) return;
    let running = false;
    const id = setInterval(async () => {
      if (running) return;
      running = true;
      try {
        for (const [k, l] of [...tokens.current]) {
          const r = await api.renew(l.tableId, l.rowId, {
            kind: l.kind,
            token: l.token,
            ...(l.kind === "edit" && getToken("reservation", l.rowId)
              ? { reservationToken: getToken("reservation", l.rowId).token }
              : {}),
          });
          if (tokens.current.get(k) !== l) continue;
          if (r.ok) tokens.current.set(k, { ...l, ...r.value, token: l.token });
          else if (!["disconnected", "unavailable"].includes(r.code)) {
            tokens.current.delete(k);
            G(
              "Work ownership changed or expired. Review the current row before retrying.",
            );
            refresh();
          }
        }
        await refreshWork();
      } finally {
        running = false;
      }
    }, 15000);
    return () => clearInterval(id);
  }, [user?.id, refresh, refreshWork]);
  async function releaseLease(lease) {
    if (!lease)
      return {
        ok: false,
        message: "Recover the reservation before releasing it.",
      };
    const r = await api.release({
      rowId: lease.rowId,
      kind: lease.kind,
      token: lease.token,
    });
    if (r.ok) {
      forget(lease.kind, lease.rowId);
      refresh();
    }
    return r;
  }
  async function recoverLease(meta) {
    if (!meta.sameSession)
      return G(
        "This reservation belongs to another login. Release there or wait for expiry.",
      );
    const tableId = meta.tables?.[0]?.id || meta.tableIds?.[0];
    if (!tableId) return G("No active table is available for recovery.");
    WB(true);
    try {
      const r = await api.recover(tableId, meta.rowId, {
        kind: meta.kind,
        ...(meta.kind === "edit" && getToken("reservation", meta.rowId)
          ? { reservationToken: getToken("reservation", meta.rowId).token }
          : {}),
      });
      if (r.ok) {
        remember(r.value, tableId);
        refresh();
        G("");
      } else G(displayError(r));
    } finally {
      WB(false);
    }
  }
  function go(url) {
    if (
      draftRef.current &&
      !window.confirm("Discard the unsaved draft before leaving this table?")
    )
      return;
    D(false);
    router.push(url);
  }
  function saveScopePreference(id) {
    if (!user?.teamId) {
      try {
        localStorage.setItem("ops-real-scope-ui-v1:" + user.id, id);
      } catch {}
    }
  }
  function openLease(meta) {
    const id = meta.tables?.[0]?.id;
    if (!id) return;
    if (
      draftRef.current &&
      !window.confirm("Discard the unsaved draft before opening this row?")
    )
      return;
    D(false);
    if (meta.teamId !== team) {
      T(meta.teamId);
      saveScopePreference(meta.teamId);
      C({ team: meta.teamId, tables: [], loading: true, error: "" });
    }
    router.push("/tables/" + id);
  }
  function pick(id) {
    if (
      draftRef.current &&
      !window.confirm("Discard the unsaved draft before changing teams?")
    )
      return;
    D(false);
    T(id);
    saveScopePreference(id);
    C({ team: id, tables: [], loading: true, error: "" });
    router.push("/tables");
  }
  async function logout() {
    if (
      draftRef.current &&
      !window.confirm("Discard unsaved draft and sign out?")
    )
      return;
    const r = await api.org.logout();
    if (r.ok || r.status === 401) {
      clear();
      router.replace("/login");
    } else G(displayError(r));
  }
  useEffect(() => {
    const f = (e) => {
      if (draftRef.current) {
        e.preventDefault();
        e.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", f);
    return () => window.removeEventListener("beforeunload", f);
  }, []);
  if (auth.loading)
    return (
      <main className="login">
        <Loading>Checking server session…</Loading>
      </main>
    );
  if (!user) return <Login onLogin={onLogin} initialError={auth.error} />;
  const tables = catalog.team === team ? catalog.tables : [],
    loading = org.loading || catalog.team !== team || catalog.loading,
    admin = isAdmin(user.role);
  const parts = path.split("/").filter(Boolean),
    table =
      parts[0] === "tables" && parts[1]
        ? tables.find((t) => t.id === parts[1])
        : null;
  const common = {
    api,
    user,
    team,
    tables,
    branches: org.branches,
    teams: org.teams,
    tick,
    refresh,
    go,
    live,
    work,
    getToken,
    remember,
    forget,
    releaseLease,
    recoverLease,
    refreshWork,
    setDraft: D,
    admin,
  };
  const reservation = work.find((l) => l.kind === "reservation");
  const strandedEdit = work.find((l) => l.kind === "edit" && !draft);
  return (
    <div
      className="shell"
      data-theme={theme}
      style={themeStyle(themePalette(theme))}
    >
      <Sidebar
        user={user}
        branches={org.branches}
        teams={org.teams}
        team={team}
        tables={tables}
        loading={loading}
        path={path}
        go={go}
        pick={pick}
        logout={logout}
      />
      <main className="main">
        <div className="workspace">
          <Notice text={globalError} error />
          <Notice text={catalog.error} error />
          {strandedEdit && (
            <div className="view-banner">
              <strong>Editing lock on row #{strandedEdit.rowNumber}</strong>
              <div className="row">
                {strandedEdit.sameSession &&
                  !getToken("edit", strandedEdit.rowId) && (
                    <button
                      disabled={workingBusy}
                      onClick={() => recoverLease(strandedEdit)}
                    >
                      Recover edit lock
                    </button>
                  )}
                {getToken("edit", strandedEdit.rowId) && (
                  <button
                    onClick={async () => {
                      const r = await releaseLease(
                        getToken("edit", strandedEdit.rowId),
                      );
                      if (!r.ok) G(displayError(r));
                    }}
                  >
                    Release edit lock
                  </button>
                )}
              </div>
            </div>
          )}
          {reservation && (
            <div className="view-banner">
              <div>
                <strong>Working on row #{reservation.rowNumber}</strong>{" "}
                <small>
                  {reservation.sameSession
                    ? getToken("reservation", reservation.rowId)
                      ? "Reservation active"
                      : "Recovery required"
                    : "Reserved in another login"}
                </small>
              </div>
              <div className="row">
                {!getToken("reservation", reservation.rowId) &&
                  reservation.sameSession && (
                    <button
                      disabled={workingBusy}
                      onClick={() => recoverLease(reservation)}
                    >
                      Recover reservation
                    </button>
                  )}
                {getToken("reservation", reservation.rowId) && (
                  <button
                    onClick={async () => {
                      const r = await releaseLease(
                        getToken("reservation", reservation.rowId),
                      );
                      if (!r.ok) G(displayError(r));
                    }}
                  >
                    Release reservation
                  </button>
                )}
                {reservation.tables?.[0]?.id && (
                  <button onClick={() => openLease(reservation)}>
                    Open table
                  </button>
                )}
              </div>
            </div>
          )}
          {parts[0] === "settings" && parts[1] === "appearance" ? (
            <>
              <h1>Appearance</h1>
              <div className="card">
                <h2>Choose your theme</h2>
                <div className="theme-list">
                  {THEMES.map((t) => (
                    <button
                      key={t.id}
                      className="theme-choice"
                      onClick={() => setTheme(t.id)}
                      aria-pressed={theme === t.id}
                    >
                      <span className="swatch">
                        {[t.accent, t.sidebar, t.canvas].map((c) => (
                          <span key={c} style={{ background: c }} />
                        ))}
                      </span>
                      <strong>
                        {t.name}
                        {theme === t.id ? " ✓" : ""}
                      </strong>
                    </button>
                  ))}
                </div>
              </div>
            </>
          ) : ["branches", "teams", "users"].includes(parts[0]) &&
            parts[1] !== "permissions" ? (
            <Organization
              key={user.id + path}
              {...common}
              section={parts[0]}
              sub={parts[1]}
            />
          ) : loading ? (
            <Loading>Loading team workspace…</Loading>
          ) : parts[0] === "setup-table" && admin ? (
            <Setup key={team} {...common} />
          ) : parts[0] === "users" && parts[1] === "permissions" && admin ? (
            <Permissions key={team} {...common} />
          ) : parts[0] === "export" && admin ? (
            <Exports key={team} {...common} />
          ) : parts[0] === "trash" && admin ? (
            <TeamTrash key={team} {...common} />
          ) : parts[0] === "tables" && parts[1] ? (
            table ? (
              parts[2] === "history" ? (
                <RowHistory
                  key={table.id + parts[3]}
                  {...common}
                  table={table}
                  rowId={parts[3]}
                />
              ) : (
                <Workspace
                  key={user.id + ":" + team + ":" + table.id}
                  {...common}
                  table={table}
                />
              )
            ) : (
              <div className="card">
                <Notice
                  text="This table is unavailable in the selected team."
                  warning
                />
                <button onClick={() => go("/tables")}>
                  Return to table list
                </button>
              </div>
            )
          ) : (
            <>
              <div className="row between">
                <h1>{parts[0] === "tables" ? "All tables" : "Workspace"}</h1>
                {admin && team && (
                  <div className="row">
                    <button onClick={() => go("/setup-table")}>
                      Setup Table
                    </button>
                    <button onClick={() => go("/trash")}>Team Trash</button>
                  </div>
                )}
              </div>
              <small>
                {org.teams.find((t) => t.id === team)?.name ||
                  "Select an authorized team"}
              </small>
              <div className="table-list">
                {tables.map((t) => (
                  <a
                    key={t.id}
                    href={"/tables/" + t.id}
                    className="table-link"
                    onClick={(e) => {
                      e.preventDefault();
                      go("/tables/" + t.id);
                    }}
                  >
                    <span className="tag">
                      {t.kind === "dataset" ? "Dataset" : "General"}
                    </span>
                    <strong>{t.name}</strong>
                    <small>Open spreadsheet →</small>
                  </a>
                ))}
              </div>
              {!tables.length && (
                <div className="card">No accessible tables in this scope.</div>
              )}
            </>
          )}
        </div>
      </main>
    </div>
  );
}
