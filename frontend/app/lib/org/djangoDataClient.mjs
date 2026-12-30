// Stage 25 data adapter. Uses real same-origin session + CSRF from Stage 24.
// Stage 27 normal workspace uses this client with the collaboration adapter.
import {createDjangoOrgClient} from "./djangoOrgClient.mjs";
export function createDjangoDataClient(org = createDjangoOrgClient()) {
  const req=org.request;
  const id=encodeURIComponent;
  const table=(t,p="")=>`tables/${id(t)}/${p}`;
  const team=(t,p)=>`teams/${id(t)}/${p}`;
  const queryParams=(options={})=>{const q=new URLSearchParams(Object.entries(options).filter(([,v])=>v!=null));return q.size?"?"+q:"";};
  // Caller generates one operationId for deliberate commit, reuses it after an
  // ambiguous response. No silent retries. Preview body and commit must match.
  const command=(method,p,body)=>req(method,p,body);
  const preview=(t,route,body)=>req("POST",table(t,route+"/preview/"),body);
  const commit=(t,route,body,previewToken,operationId)=>req("POST",table(t,route+"/"),{...body,previewToken,operationId});
  return Object.freeze({
    org,
    listTables:(teamId,options)=>req("GET",team(teamId,"tables/")+queryParams(options)),
    createTable:(teamId,body)=>command("POST",team(teamId,"tables/"),body),
    updateTable:(tableId,body)=>command("PATCH",table(tableId),body),
    tableLifecycle:(tableId,action,body)=>command("POST",table(tableId,action+"/"),body),
    schema:(tableId,options)=>req("GET",table(tableId,"schema/")+queryParams(options)),
    sharedColumns:teamId=>req("GET",team(teamId,"shared-columns/")),
    updateSharedColumns:(teamId,body)=>command("PATCH",team(teamId,"shared-columns/"),body),
    previewSharedPurge:(teamId,body)=>command("POST",team(teamId,"shared-columns/preview/"),body),
    customColumns:tableId=>req("GET",table(tableId,"columns/")),
    updateCustomColumns:(tableId,body)=>command("PATCH",table(tableId,"columns/"),body),
    previewCustomPurge:(tableId,body)=>command("POST",table(tableId,"columns/preview/"),body),
    query:(tableId,body={})=>command("POST",table(tableId,"query/"),body),
    historical:(tableId,body={})=>command("POST",table(tableId,"historical/query/"),body),
    archiveQuery:(tableId,body={})=>command("POST",table(tableId,"archive/query/"),body),
    rowByNumber:(teamId,number,tableId,pageSize)=>req("GET",team(teamId,`rows/by-number/${id(number)}/`)+queryParams({tableId,pageSize})),
    history:(tableId,rowId,options)=>req("GET",table(tableId,`rows/${id(rowId)}/history/`)+queryParams(options)),
    patchCell:(tableId,rowId,body)=>command("PATCH",table(tableId,`rows/${id(rowId)}/cell/`),body),
    inspectWorkbook:(t,b)=>command("POST",table(t,"imports/headers/"),b),
    previewImport:(t,b)=>preview(t,"imports",b),
    importRows:(t,b,token,op)=>commit(t,"imports",b,token,op),
    previewTransfer:(t,b)=>preview(t,"transfers",b),
    transfer:(t,b,token,op)=>commit(t,"transfers",b,token,op),
    previewBulk:(t,b)=>preview(t,"bulk",b),
    bulk:(t,b,token,op)=>commit(t,"bulk",b,token,op),
    batches:(t,options)=>req("GET",table(t,"batches/")+queryParams(options)),
    previewArchive:(t,b)=>preview(t,"archive",b),
    archive:(t,b,token,op)=>commit(t,"archive",b,token,op),
    exportRows:(t,b={})=>command("POST",table(t,"exports/"),b),
    trashQuery:(teamId,b={})=>command("POST",team(teamId,"trash/query/"),b),
    previewRestore:(teamId,b)=>command("POST",team(teamId,"trash/restore/preview/"),b),
    restoreTrash:(teamId,b,token,operationId)=>command("POST",team(teamId,"trash/restore/"),{...b,previewToken:token,operationId}),
    exportTrash:(teamId,b={})=>command("POST",team(teamId,"trash/exports/"),b),
    teamView:t=>req("GET",table(t,"team-view/")),
    publishView:(t,b)=>command("PUT",table(t,"team-view/"),b),
    viewAudit:t=>req("GET",table(t,"team-view/audit/")),
  });
}
export function workbookDownload(result) {
  if (!result?.ok || typeof result.value?.base64!=="string") return false;
  const {base64,filename,contentType}=result.value;
  const bytes=Uint8Array.from(atob(base64),c=>c.charCodeAt(0));
  const url=URL.createObjectURL(new Blob([bytes],{type:contentType}));
  const a=document.createElement("a");a.href=url;a.download=filename;document.body.append(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(url),1000);return true;
}
