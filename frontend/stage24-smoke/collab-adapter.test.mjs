import test from "node:test";import assert from "node:assert/strict";
import {createDjangoCollabClient,copyAndWork,finishAndNext,anchoredRows,subscribeTeam} from "../app/lib/org/djangoCollabClient.mjs";
test("work endpoints use authenticated API only, no client actor claim",async()=>{
 const calls=[],org={request:async(...args)=>{calls.push(args);return {ok:true,value:{}}}};
 const api=createDjangoCollabClient({org});
 await api.acquire("t","r",{kind:"reservation"});await api.recover("t","r",{kind:"reservation"});
 await api.release({rowId:"r",kind:"reservation",token:"opaque"});await api.mine();
 assert.deepEqual(calls.map(x=>x.slice(0,2)),[["POST","tables/t/rows/r/work/acquire/"],["POST","tables/t/rows/r/work/recover/"],["POST","work/release/"],["GET","work/me/"]]);
});
test("Copy & Work acquires first with row version; no copy on denial",async()=>{
 const seen=[],clip={writeText:async(v)=>seen.push(v)},api={acquire:async(t,r,b)=>{seen.push(b);return {ok:true,value:{token:"t"}}}};
 assert.equal((await copyAndWork(api,"t","r","00123","5",clip)).copied,true);
 assert.deepEqual(seen,[{kind:"reservation",expectedVersion:"5"},"00123"]);
 assert.equal((await copyAndWork({acquire:async()=>({ok:false})},"t","r","1","5",clip)).ok,false);assert.equal(seen.length,2);
 assert.equal((await copyAndWork(api,"t","r","1","5",{writeText:async()=>{throw Error()}})).copied,false);
});
test("Finish & Next releases before asking for next; never automatically acquires",async()=>{
 const calls=[],api={release:async b=>{calls.push(b);return {ok:true}},nextAvailable:async(t,b)=>{calls.push(b);return {ok:true,value:{next:{id:"2"}}}}};
 const r=await finishAndNext(api,"t",{rowId:"1",token:"secret"},{view:"personal"});
 assert.equal(r.released,true);assert.deepEqual(calls,[{rowId:"1",kind:"reservation",token:"secret"},{view:"personal",afterRowId:"1"}]);
});
test("anchored order merges server values and removes unauthorized rows",()=>{
 assert.deepEqual(anchoredRows(["1","2","3"],[{id:"3",v:"fresh"},{id:"1",v:"fresh"},{id:"4"}]),[{id:"1",v:"fresh"},{id:"3",v:"fresh"}]);
});
test("subscription handles duplicate hints, HTTP gap and revocation",async()=>{
 let marker="a",changes=0,revoked=0;const sockets=[];
 class WS{constructor(url){this.url=url;this.readyState=1;sockets.push(this)}close(){this.readyState=3;this.onclose?.()}send(){}}
 const api={liveState:async()=>marker==="revoked"?{ok:false,status:403}:{ok:true,value:{revision:marker}}};
 const sub=subscribeTeam(api,"team",{WebSocketImpl:WS,location:{protocol:"http:",host:"127.0.0.1:3001"},onChange:()=>changes++,onRevoked:()=>revoked++,pollMs:100000,pingMs:100000});
 await new Promise(r=>setImmediate(r));const ws=sockets[0];assert.equal(ws.url,"ws://127.0.0.1:3001/ws/v1/teams/team/");
 ws.onmessage({data:JSON.stringify({type:"ready",revision:"a"})});const before=changes;
 ws.onmessage({data:JSON.stringify({type:"invalidate",revision:"a"})});assert.equal(changes,before);
 marker="b";await sub.refresh();assert.equal(changes,before+1);
 marker="revoked";await sub.refresh();assert.equal(revoked,1);sub.stop();
});
