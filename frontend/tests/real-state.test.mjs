import test from "node:test";
import assert from "node:assert/strict";
import {phoneFor,copyMatrix,visibleRange,queryForMode,projectedRows,safeScope,leaseMatches,emptyQuery} from "../app/lib/org/realState.mjs";
test("phone lookup preserves leading zeros and never reads an unprojected column",()=>{
 const r={values:{p:"00123",hidden:"999"}};
 assert.equal(phoneFor(r,[{key:"contactPhone",id:"p"}]),"00123");
 assert.equal(phoneFor(r,[]),"");
});
test("range copy uses only projected visible columns",()=>{
 const rows=[{id:"a",values:{x:"001",y:"A",hidden:"Secret"}},{id:"b",values:{x:"002",y:"B"}}],cols=[{id:"x"},{id:"y"}];
 assert.deepEqual(visibleRange(rows,cols,{rowId:"b",cellId:"y"},{rowId:"a",cellId:"x"}),{r0:0,r1:1,c0:0,c1:1});
 assert.equal(copyMatrix(rows,cols),"001\tA\n002\tB");
 assert.equal(copyMatrix([{values:{x:"one\ntwo",y:'A"B'}}],cols),'"one\ntwo"\t"A""B"');
});
test("team view does not publish or apply personal search",()=>{
 const q={...emptyQuery(),search:"private",filters:[{cellId:"x",op:"exact",values:["A"]}]};
 assert.equal(queryForMode(q,"team").search,"");assert.equal(q.search,"private");
});
test("anchoring drops no-longer-authorized rows and replaces values",()=>{
 assert.deepEqual(projectedRows({rows:[{id:"b",values:{x:"new"}},{id:"c"}]},["a","b"]),[{id:"b",values:{x:"new"}}]);
});
test("scope and generation fencing",()=>{
 const teams=[{id:"a"},{id:"b"}];
 assert.equal(safeScope({teamId:"a"},teams,"b"),"a");
 assert.equal(safeScope({},teams,"b"),"b");
 assert.equal(leaseMatches({generation:"3"},{sameSession:true,generation:"4"}),false);
});
