// Stage 24 real auth/org API. Same-origin only; never accept a claimed actor ID,
// restore identity from localStorage, or fall back to the simulation.
export function createDjangoOrgClient({ fetchImpl = globalThis.fetch } = {}) {
  const fail = (code, message, status = 0) => ({ ok: false, code, message, status });
  async function wire(method, path, body, csrfToken) {
    if (!/^[a-zA-Z0-9][a-zA-Z0-9/_-]*(?:\?[^#]*)?$/.test(path) || path.includes("..") || path.includes("//"))
      return fail("invalid", "Invalid API route.");
    const headers = { Accept: "application/json" };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (csrfToken) headers["X-CSRFToken"] = csrfToken;
    let response;
    try {
      response = await fetchImpl("/api/v1/" + path, {
        method, credentials: "same-origin", cache: "no-store", redirect: "error", headers,
        ...(body === undefined ? {} : { body: JSON.stringify(body) })
      });
    } catch {
      return fail("disconnected", "Cannot reach the backend. Refresh before retrying a write.");
    }
    let data;
    try { data = await response.json(); }
    catch { return fail("unavailable", "Backend returned an unexpected response.", response.status); }
    if (response.ok && data?.ok === true) return data;
    if (!response.ok && data?.ok === false) return {
      ...data, status: response.status,
      ...(response.headers.get("Retry-After") ? {retryAfter: response.headers.get("Retry-After")} : {})
    };
    return fail("unavailable", "Backend returned an unexpected response.", response.status);
  }
  async function request(method, path, body) {
    if (method === "GET") return wire(method, path);
    if (!["POST","PATCH","PUT"].includes(method)) return fail("invalid","Unsupported method.");
    const csrf=await wire("GET","auth/csrf/");
    if (!csrf.ok) return csrf;
    return wire(method,path,body ?? {},csrf.value.csrfToken);
  }
  const list = (name, filters={}) => {
    const query = new URLSearchParams(Object.entries(filters).filter(([,v])=>v!==undefined && v!==null));
    return request("GET",name+"/"+(query.size?"?"+query:""));
  };
  const id = encodeURIComponent;
  return Object.freeze({
    request,
    needsFirstRun: () => request("GET","auth/bootstrap/status/"),
    authenticate: (username,password) => request("POST","auth/login/",{username,password}),
    currentUser: () => request("GET","auth/me/"),
    logout: () => request("POST","auth/logout/",{}),
    listBranches: filters => list("branches",filters),
    listTeams: filters => list("teams",filters),
    listUsers: filters => list("users",filters),
    listAgents: teamId => request("GET",`teams/${id(teamId)}/agents/`),
    listLog: filters => list("audit",filters),
    createBranch: input => request("POST","branches/",input),
    updateBranch: (pk,input) => request("PATCH",`branches/${id(pk)}/`,input),
    deleteBranch: pk => request("POST",`branches/${id(pk)}/delete/`,{}),
    restoreBranch: pk => request("POST",`branches/${id(pk)}/restore/`,{}),
    createTeam: input => request("POST","teams/",input),
    updateTeam: (pk,input) => request("PATCH",`teams/${id(pk)}/`,input),
    deleteTeam: pk => request("POST",`teams/${id(pk)}/delete/`,{}),
    restoreTeam: pk => request("POST",`teams/${id(pk)}/restore/`,{}),
    createUser: input => request("POST","users/",input),
    updateUser: (pk,input) => request("PATCH",`users/${id(pk)}/`,input),
    deleteUser: pk => request("POST",`users/${id(pk)}/delete/`,{}),
    restoreUser: pk => request("POST",`users/${id(pk)}/restore/`,{}),
    resetPassword: (pk,password,currentPassword)=>request("POST",`users/${id(pk)}/password/`,{password,currentPassword}),
    historicalAccess: (pk,input)=>request("PATCH",`users/${id(pk)}/historical-access/`,input),
    listTables: teamId=>request("GET",`teams/${id(teamId)}/tables/`),
    permissionSnapshot: teamId=>request("GET",`teams/${id(teamId)}/column-permissions/`),
    updatePermissions: (teamId,input)=>request("PUT",`teams/${id(teamId)}/column-permissions/`,input),
  });
}
