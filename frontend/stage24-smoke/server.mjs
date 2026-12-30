// Disposable local same-origin proxy for the Stage 24 API adapter; not production.
// Run from the real frontend folder, not inside Docker: node stage24-smoke/server.mjs
import http from "node:http";
import { readFile } from "node:fs/promises";
const port = Number(process.env.STAGE24_TEST_PORT || 3001);
const backendPort = Number(process.env.STAGE24_BACKEND_PORT || 8000);
for (const n of [port,backendPort]) if (!Number.isInteger(n)||n<1||n>65535) throw new Error("Invalid port.");
const root=new URL("./",import.meta.url);
const pages=new Map([
  ["/",["index.html","text/html; charset=utf-8"]],
  ["/django-org-client.mjs",["../app/lib/org/djangoOrgClient.mjs","text/javascript; charset=utf-8"]],
  ["/djangoOrgClient.mjs",["../app/lib/org/djangoOrgClient.mjs","text/javascript; charset=utf-8"]],
  ["/djangoDataClient.mjs",["../app/lib/org/djangoDataClient.mjs","text/javascript; charset=utf-8"]],
  ["/stage25/",["stage25.html","text/html; charset=utf-8"]],
  ["/stage26/",["stage26.html","text/html; charset=utf-8"]],
  ["/djangoCollabClient.mjs",["../app/lib/org/djangoCollabClient.mjs","text/javascript; charset=utf-8"]]
]);
const server=http.createServer(async(req,res)=>{
  const host=req.headers.host;
  if (![ `localhost:${port}`, `127.0.0.1:${port}` ].includes(host)) {
    res.writeHead(400);return res.end("Use the local test URL.");
  }
  if (req.url.startsWith("/api/v1/")&&!req.url.includes("..")&&!req.url.includes("\\")) {
    // Preserve the browser Host and Origin so Django can perform same-origin CSRF.
    const headers={host,accept:"application/json"};
    for(const k of ["cookie","origin","referer","content-type","content-length","x-csrftoken"]) if(req.headers[k])headers[k]=req.headers[k];
    const upstream=http.request({hostname:"127.0.0.1",port:backendPort,path:req.url,method:req.method,headers},r=>{
      const out={...r.headers};delete out.connection;delete out["transfer-encoding"];delete out["keep-alive"];
      res.writeHead(r.statusCode,out);r.pipe(res);
    });
    upstream.on("error",()=>{
      if(!res.headersSent)res.writeHead(502,{"Content-Type":"application/json","Cache-Control":"no-store"});
      res.end(JSON.stringify({ok:false,code:"unavailable",message:"Backend is unavailable."}));
    });
    upstream.setTimeout(15000,()=>upstream.destroy());
    req.pipe(upstream);return;
  }
  const page=pages.get(req.url);
  if(!page||req.method!=="GET"){res.writeHead(404);return res.end("Not found");}
  try{
    res.writeHead(200,{"Content-Type":page[1],"Cache-Control":"no-store","X-Content-Type-Options":"nosniff",
      "Content-Security-Policy":`default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self' ws://127.0.0.1:${port} ws://localhost:${port}; frame-ancestors 'none'; base-uri 'none'; form-action 'none'`});
    res.end(await readFile(new URL(page[0],root)));
  }catch{res.end("Client file missing.");}
});
server.on("upgrade",(req,socket,head)=>{
  const host=req.headers.host;
  if(![`localhost:${port}`,`127.0.0.1:${port}`].includes(host)||req.headers.origin!==`http://${host}`||
     !/^\/ws\/v1\/teams\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\/$/i.test(req.url)){
    socket.end("HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n");return;
  }
  const headers={host,origin:req.headers.origin,connection:"Upgrade",upgrade:"websocket"};
  for(const k of ["cookie","sec-websocket-key","sec-websocket-version","sec-websocket-protocol","sec-websocket-extensions"]) if(req.headers[k])headers[k]=req.headers[k];
  const up=http.request({hostname:"127.0.0.1",port:backendPort,path:req.url,method:"GET",headers});
  up.on("upgrade",(r,backend,backendHead)=>{
    backend.setTimeout(0);socket.setTimeout(0);
    const lines=[`HTTP/1.1 ${r.statusCode} ${r.statusMessage}`];
    for(let i=0;i<r.rawHeaders.length;i+=2)lines.push(`${r.rawHeaders[i]}: ${r.rawHeaders[i+1]}`);
    socket.write(lines.join("\r\n")+"\r\n\r\n");
    if(backendHead.length)socket.write(backendHead);if(head.length)backend.write(head);
    socket.on("error",()=>backend.destroy());backend.on("error",()=>socket.destroy());
    socket.on("close",()=>backend.destroy());backend.on("close",()=>socket.destroy());
    socket.pipe(backend).pipe(socket);
  });
  up.on("response",r=>{socket.end(`HTTP/1.1 ${r.statusCode} ${r.statusMessage}\r\nConnection: close\r\n\r\n`);r.resume()});
  up.on("error",()=>socket.destroy());socket.on("error",()=>up.destroy());socket.on("close",()=>up.destroy());
  up.setTimeout(5000,()=>up.destroy());up.end();
});
server.listen(port,"127.0.0.1",()=>console.log(`Stage 24 isolated test client: http://127.0.0.1:${port}/ (Django port ${backendPort})`));
