import test from "node:test";
import assert from "node:assert/strict";
import {createDjangoDataClient} from "../app/lib/org/djangoDataClient.mjs";
test("real query routes never accept local actor or client rows",async()=>{
 const calls=[];const api=createDjangoDataClient({request:async(...args)=>{calls.push(args);return {ok:true,value:{}}}});
 await api.query("table-1",{page:2,pageSize:100,view:"team",search:"00123"});
 assert.deepEqual(calls[0],["POST","tables/table-1/query/",{page:2,pageSize:100,view:"team",search:"00123"}]);
 await api.rowByNumber("team-1","9007199254740993","table-1");
 assert.equal(calls[1][1],"teams/team-1/rows/by-number/9007199254740993/?tableId=table-1");
});
test("preview and commit bind caller's exact stable operation ID",async()=>{
 const calls=[];const api=createDjangoDataClient({request:async(...args)=>{calls.push(args);return {ok:true,value:{}}}});
 const body={rowIds:["r1"],action:"transfer",targetTableId:"t2",expectedSchemaRevision:"5"};
 await api.previewTransfer("t1",body);
 await api.transfer("t1",body,"signed-token","operation-id");
 assert.equal(calls[0][1],"tables/t1/transfers/preview/");
 assert.deepEqual(calls[1],["POST","tables/t1/transfers/",{...body,previewToken:"signed-token",operationId:"operation-id"}]);
});
test("historical and Trash export are independent explicit requests",async()=>{
 const calls=[];const api=createDjangoDataClient({request:async(...args)=>{calls.push(args);return {ok:true,value:{}}}});
 await api.historical("t",{pageSize:50});
 await api.exportRows("t",{allDates:true});
 await api.exportTrash("team",{allDates:false});
 assert.deepEqual(calls.map(x=>x[1]),["tables/t/historical/query/","tables/t/exports/","teams/team/trash/exports/"]);
});
