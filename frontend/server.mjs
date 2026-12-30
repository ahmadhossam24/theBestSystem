// Stage 27 local Next.js same-origin gateway, not a public production proxy.
// Run from the separate frontend folder: npm run dev (or build + npm start).
import http from "node:http";
import next from "next";
const port = Number(process.env.PORT || 3000);
const backendPort = Number(process.env.OPS_BACKEND_PORT || 8000);
for (const n of [port, backendPort])
  if (!Number.isInteger(n) || n < 1 || n > 65535)
    throw new Error("Invalid port.");
const app = next({
  dev: !process.argv.includes("--production"),
  hostname: "127.0.0.1",
  port,
});
await app.prepare();
const handle = app.getRequestHandler(),
  handleUpgrade = app.getUpgradeHandler();
const server = http.createServer(async (req, res) => {
  const host = req.headers.host;
  if (![`localhost:${port}`, `127.0.0.1:${port}`].includes(host)) {
    res.writeHead(400);
    return res.end("Use the local test URL.");
  }
  if (
    req.url.startsWith("/api/v1/") &&
    !req.url.includes("..") &&
    !req.url.includes("\\")
  ) {
    // Preserve the browser Host and Origin so Django can perform same-origin CSRF.
    const headers = { host, accept: "application/json" };
    for (const k of [
      "cookie",
      "origin",
      "referer",
      "content-type",
      "content-length",
      "x-csrftoken",
    ])
      if (req.headers[k]) headers[k] = req.headers[k];
    const upstream = http.request(
      {
        hostname: "127.0.0.1",
        port: backendPort,
        path: req.url,
        method: req.method,
        headers,
      },
      (r) => {
        const out = { ...r.headers };
        delete out.connection;
        delete out["transfer-encoding"];
        delete out["keep-alive"];
        res.writeHead(r.statusCode, out);
        r.pipe(res);
      },
    );
    upstream.on("error", () => {
      if (!res.headersSent)
        res.writeHead(502, {
          "Content-Type": "application/json",
          "Cache-Control": "no-store",
        });
      res.end(
        JSON.stringify({
          ok: false,
          code: "unavailable",
          message: "Backend is unavailable.",
        }),
      );
    });
    upstream.setTimeout(60000, () => upstream.destroy());
    req.pipe(upstream);
    return;
  }
  await handle(req, res);
});
server.on("upgrade", (req, socket, head) => {
  if (!req.url.startsWith("/ws/v1/")) {
    handleUpgrade(req, socket, head);
    return;
  }
  const host = req.headers.host;
  if (
    ![`localhost:${port}`, `127.0.0.1:${port}`].includes(host) ||
    req.headers.origin !== `http://${host}` ||
    !/^\/ws\/v1\/teams\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\/$/i.test(
      req.url,
    )
  ) {
    socket.end("HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n");
    return;
  }
  const headers = {
    host,
    origin: req.headers.origin,
    connection: "Upgrade",
    upgrade: "websocket",
  };
  for (const k of [
    "cookie",
    "sec-websocket-key",
    "sec-websocket-version",
    "sec-websocket-protocol",
    "sec-websocket-extensions",
  ])
    if (req.headers[k]) headers[k] = req.headers[k];
  const up = http.request({
    hostname: "127.0.0.1",
    port: backendPort,
    path: req.url,
    method: "GET",
    headers,
  });
  up.on("upgrade", (r, backend, backendHead) => {
    backend.setTimeout(0);
    socket.setTimeout(0);
    const lines = [`HTTP/1.1 ${r.statusCode} ${r.statusMessage}`];
    for (let i = 0; i < r.rawHeaders.length; i += 2)
      lines.push(`${r.rawHeaders[i]}: ${r.rawHeaders[i + 1]}`);
    socket.write(lines.join("\r\n") + "\r\n\r\n");
    if (backendHead.length) socket.write(backendHead);
    if (head.length) backend.write(head);
    socket.on("error", () => backend.destroy());
    backend.on("error", () => socket.destroy());
    socket.on("close", () => backend.destroy());
    backend.on("close", () => socket.destroy());
    socket.pipe(backend).pipe(socket);
  });
  up.on("response", (r) => {
    socket.end(
      `HTTP/1.1 ${r.statusCode} ${r.statusMessage}\r\nConnection: close\r\n\r\n`,
    );
    r.resume();
  });
  up.on("error", () => socket.destroy());
  socket.on("error", () => up.destroy());
  socket.on("close", () => up.destroy());
  up.setTimeout(5000, () => up.destroy());
  up.end();
});
server.listen(port, "127.0.0.1", () =>
  console.log(
    `Operations frontend: http://127.0.0.1:${port}/ (Django port ${backendPort})`,
  ),
);
