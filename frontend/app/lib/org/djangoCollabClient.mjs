// Stage 26: actual Django session + row-scoped leases. No simulation fallback.
import {createDjangoDataClient} from "./djangoDataClient.mjs";
export function createDjangoCollabClient(data=createDjangoDataClient()){
  const req=data.org.request, id=encodeURIComponent, row=(t,r,p)=>`tables/${id(t)}/rows/${id(r)}/${p}/`;
  return Object.freeze({...data,
    acquire:(t,r,body)=>req("POST",row(t,r,"work/acquire"),body),
    recover:(t,r,body)=>req("POST",row(t,r,"work/recover"),body),
    renew:(t,r,body)=>req("POST",row(t,r,"work/renew"),body),
    release:(body)=>req("POST","work/release/",body),
    mine:()=>req("GET","work/me/"),
    undo:(t,r,body)=>req("POST",row(t,r,"undo"),body),
    nextAvailable:(t,body)=>req("POST",`tables/${id(t)}/next-available/`,body),
    visibleSnapshot:(t,body)=>req("POST",`tables/${id(t)}/rows/snapshot/`,body),
    liveState:t=>req("GET",`teams/${id(t)}/live-state/`),
  });
}

// WebSocket conveys hints, not customer data. Every hint results in an
// authorized HTTP snapshot, and a periodic HTTP revision check covers gaps.
// Opaque revisions are equality markers; never parse or order them.
export function subscribeTeam(api,team,{onChange=()=>{},onStatus=()=>{},onRevoked=()=>{},location=globalThis.location,
  WebSocketImpl=globalThis.WebSocket,pollMs=8000,pingMs=12000,timeoutMs=35000}={}){
  let stopped=false, socket=null, retry=null,pollTimer=null,pingTimer=null,attempt=0,marker=null,lastSignal=0,polling=false;
  const status=(s)=>{if(!stopped)onStatus(s)};
  const changed=(rev,force=false)=>{
    if(stopped||typeof rev!=="string"||!rev)return;
    if(force||rev!==marker){marker=rev;onChange()}
  };
  function stop(){if(stopped)return;stopped=true;clearTimeout(retry);clearInterval(pollTimer);clearInterval(pingTimer);
    const old=socket;socket=null;try{old?.close()}catch{}}
  function revoke(){if(stopped)return;stop();onRevoked()}
  async function poll(){
    if(stopped||polling)return;polling=true;
    try{
      const r=await api.liveState(team);if(stopped)return;
      if(!r.ok){if([401,403,404].includes(r.status))revoke();else status("disconnected");return;}
      changed(r.value.revision);
      status(socket?.readyState===1&&Date.now()-lastSignal<timeoutMs?"live":"polling");
    }catch{status("disconnected")}finally{polling=false}
  }
  function reconnect(){
    if(stopped||retry!==null)return;
    status("polling");
    retry=setTimeout(()=>{retry=null;connect()},Math.min(10000,500*2**Math.min(attempt++,5)));
  }
  function connect(){
    if(stopped)return;
    if(!WebSocketImpl||!location){status("polling");return;}
    let ws;
    try{ws=new WebSocketImpl(`${location.protocol==="https:"?"wss:":"ws:"}//${location.host}/ws/v1/teams/${encodeURIComponent(team)}/`)}catch{reconnect();return;}
    socket=ws;lastSignal=Date.now();status("connecting");
    ws.onopen=()=>{if(socket!==ws||stopped)return;lastSignal=Date.now()};
    ws.onmessage=e=>{
      if(socket!==ws||stopped)return;
      let d;try{d=JSON.parse(e.data)}catch{return}
      if(!["ready","invalidate","pong"].includes(d.type)||typeof d.revision!=="string")return;
      lastSignal=Date.now();attempt=0;status("live");
      changed(d.revision,d.type==="ready");
    };
    ws.onerror=()=>{if(socket===ws&&!stopped)status("polling")};
    ws.onclose=()=>{if(socket!==ws||stopped)return;socket=null;void poll();reconnect()};
  }
  pollTimer=setInterval(()=>void poll(),pollMs);
  pingTimer=setInterval(()=>{
    if(stopped||!socket)return;
    if(Date.now()-lastSignal>timeoutMs){try{socket.close()}catch{};return}
    if(socket.readyState===1)try{socket.send(JSON.stringify({type:"ping"}))}catch{}
  },pingMs);
  void poll();connect();
  return {stop,refresh:poll};
}

// Pure reconciliation keeps the old displayed identity order but only rows
// that the current server snapshot still authorizes, replacing values and work
// status with fresh data. Do not retain unauthorized rows or columns.
export function anchoredRows(previousIds,authorizedRows){
  const byId=new Map(authorizedRows.map(r=>[r.id,r]));
  return previousIds.map(id=>byId.get(id)).filter(Boolean);
}

export async function copyAndWork(api,table,row,phone,expectedVersion,clipboard=globalThis.navigator?.clipboard){
  const result=await api.acquire(table,row,{kind:"reservation",expectedVersion});
  if(!result.ok)return result;
  // Copy only after the reservation succeeds. Clipboard failure does NOT undo
  // the reservation; user can copy manually or explicitly release.
  if(typeof phone!=="string"||!phone)return {...result,copied:false};
  try{await clipboard.writeText(phone);return {...result,copied:true}}
  catch{return {...result,copied:false}}
}

export async function finishAndNext(api,table,lease,query){
  const result=await api.release({rowId:lease.rowId,kind:"reservation",token:lease.token});
  if(!result.ok)return result;
  const next=await api.nextAvailable(table,{...query,afterRowId:lease.rowId});
  return next.ok?{...next,released:true}:{...next,released:true};
}
