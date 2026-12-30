// Pure helpers for normal, server-backed mode. No customer persistence.
export const isAdmin = (role) =>
  ["director", "branchAdmin", "teamAdmin"].includes(role);
export const op = () => globalThis.crypto.randomUUID();
export const emptyQuery = () => ({
  page: 1,
  pageSize: 50,
  view: "personal",
  search: "",
  filters: [],
  sort: [{ cellId: "@rowNumber", direction: "asc" }],
});
export const displayError = (r) =>
  r?.message || "Request failed. Refresh and review before retrying.";
export const authorizedColumns = (columns, filters, sort) => ({
  filters: filters.filter((f) => columns.some((c) => c.id === f.cellId)),
  sort: sort.filter(
    (s) => s.cellId === "@rowNumber" || columns.some((c) => c.id === s.cellId),
  ),
});
export const staleScope = (loaded, selected) => loaded !== selected;
export function phoneFor(row, columns) {
  for (const key of ["contactPhone", "landline"]) {
    const c = columns.find((c) => c.key === key);
    if (c && typeof row.values[c.id] === "string" && row.values[c.id])
      return row.values[c.id];
  }
  return "";
}
export function rowsForIds(rows, ids) {
  const set = new Set(ids);
  return rows.filter((r) => set.has(r.id));
}
const quoteTSV = (v) => {
  const s = String(v ?? "");
  return /[\r\n\t"]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
};
export function copyMatrix(rows, columns) {
  return rows
    .map((r) => columns.map((c) => quoteTSV(r.values[c.id])).join("\t"))
    .join("\n");
}
export function visibleRange(rows, cols, anchor, active) {
  if (!anchor || !active) return null;
  let a = rows.findIndex((r) => r.id === anchor.rowId),
    b = rows.findIndex((r) => r.id === active.rowId),
    c = cols.findIndex((x) => x.id === anchor.cellId),
    d = cols.findIndex((x) => x.id === active.cellId);
  if ([a, b, c, d].includes(-1)) return null;
  return {
    r0: Math.min(a, b),
    r1: Math.max(a, b),
    c0: Math.min(c, d),
    c1: Math.max(c, d),
  };
}
export const leaseMatches = (token, meta) =>
  !!token && !!meta && meta.sameSession && token.generation === meta.generation;
export const projectedRows = (snapshot, ids) => {
  const map = new Map(snapshot.rows.map((r) => [r.id, r]));
  return ids.map((id) => map.get(id)).filter(Boolean);
};
export function queryForMode(q, mode) {
  return {
    ...q,
    ...(mode === "team"
      ? { view: "team", search: "", filters: [], sort: [] }
      : {}),
    page: 1,
  };
}
export const safeScope = (user, teams, requested) =>
  user.teamId
    ? teams.find((t) => t.id === user.teamId)?.id || ""
    : requested === ""
      ? ""
      : teams.some((t) => t.id === requested)
        ? requested
        : teams[0]?.id || "";
