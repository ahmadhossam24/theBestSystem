import test from "node:test";
import assert from "node:assert/strict";
import {createDjangoOrgClient} from "../app/lib/org/djangoOrgClient.mjs";
const response=(data,status=200,headers={})=>new Response(JSON.stringify(data),{status,headers});
test("login fetches CSRF and sends no actor claim or local token",async()=>{
  const calls=[];
  const api=createDjangoOrgClient({fetchImpl:async(path,init)=>{
    calls.push([path,init]);
    return response({ok:true,value:path.endsWith("csrf/")?{csrfToken:"test-token"}:{role:"director"}});
  }});
  assert.equal((await api.authenticate("test","synthetic-pass")).ok,true);
  assert.equal(calls[0][0],"/api/v1/auth/csrf/");
  assert.equal(calls[1][0],"/api/v1/auth/login/");
  assert.deepEqual(JSON.parse(calls[1][1].body),{username:"test",password:"synthetic-pass"});
  assert.equal(calls[1][1].headers["X-CSRFToken"],"test-token");
  assert.equal(calls[1][1].credentials,"same-origin");
});
test("401 and 429 are server failures, no simulation fallback",async()=>{
  const api=createDjangoOrgClient({fetchImpl:async()=>response({ok:false,code:"unauthenticated",message:"Sign in"},401)});
  assert.equal((await api.currentUser()).status,401);
  const limited=createDjangoOrgClient({fetchImpl:async()=>response({ok:false,code:"rate_limited",message:"Wait"},429,{"Retry-After":"900"})});
  assert.equal((await limited.currentUser()).retryAfter,"900");
});
test("unavailable, malformed and untrusted routes fail closed",async()=>{
  const offline=createDjangoOrgClient({fetchImpl:async()=>{throw new Error("offline")}});
  assert.equal((await offline.currentUser()).code,"disconnected");
  const invalid=createDjangoOrgClient({fetchImpl:async()=>new Response("HTML")});
  assert.equal((await invalid.currentUser()).code,"unavailable");
  assert.equal((await invalid.request("GET","https://evil.invalid")).code,"invalid");
  assert.equal((await invalid.request("GET","../outside")).code,"invalid");
});
test("non-GET command is not retried after network failure",async()=>{
  let n=0;
  const api=createDjangoOrgClient({fetchImpl:async(path)=>{
    n++; if(path.endsWith("csrf/"))return response({ok:true,value:{csrfToken:"c"}});
    throw new Error("lost response");
  }});
  assert.equal((await api.createBranch({name:"Demo"})).code,"disconnected");
  assert.equal(n,2);
});
