"""Authoritative, expiring row work. Raw tokens are returned once, never stored.

Same login recovery explicitly rotates the selected token; a different login
cannot steal live ownership. PostgreSQL constraints back per-row/per-actor
uniqueness. The team transaction guard covers all membership/cell commands;
a row SELECT FOR UPDATE provides a second fencing boundary at allocation.
"""
import secrets
from datetime import timedelta
from django.db.models import Exists,OuterRef
from django.utils.crypto import constant_time_compare
from .stage25_common import *
from .stage24_http import endpoint,object_body
from .foundation import EDIT_TTL_SECONDS,RESERVATION_TTL_SECONDS
from .stage25_query import QUERY_FIELDS,query_setup,page_args

TTL={LeaseKind.EDIT:EDIT_TTL_SECONDS,LeaseKind.RESERVATION:RESERVATION_TTL_SECONDS}

def lock_error(message="This row has active work belonging to another session."):
    raise Problem("locked",message,423)

def session_for(request,now):
    session=WorkSession.objects.filter(actor=request.actor,session_digest=digest("session",request.session.session_key),
                         revoked_at=None,expires_at__gt=now).first()
    if session is None:raise Problem("unauthenticated","Sign in to continue.",401)
    return session


def live_q(now):
    return WorkLease.objects.filter(expires_at__gt=now,work__session__revoked_at=None,work__session__expires_at__gt=now)

def invalidate(team,op=None):
    record_invalidation(stream=Stream.LEASES,team_id=team,operation_id=op)

def remove_leases(q,*,emit=True):
    # Called under relevant transaction guard; row anchors are immutable.
    entries=list(q.values_list("work_id","work__row__team_id"))
    if not entries:return set()
    ids={r for r,_ in entries};teams={t for _,t in entries}
    q.delete()
    RowWork.objects.filter(row_id__in=ids,leases__isnull=True).delete()
    if emit:
        for team in sorted(teams,key=str):invalidate(team)
    return teams

def clean_expired(now,*,team_ids=None,actor_id=None):
    q=WorkLease.objects.filter(Q(expires_at__lte=now)|Q(work__session__revoked_at__isnull=False)|Q(work__session__expires_at__lte=now))
    if team_ids is not None:q=q.filter(work__row__team_id__in=team_ids)
    if actor_id is not None:q=q.filter(actor_id=actor_id)
    return remove_leases(q)

def release_session_work(session_digest=None,actor_id=None):
    q=WorkLease.objects.all()
    if session_digest is not None:q=q.filter(work__session__session_digest=session_digest)
    elif actor_id is not None:q=q.filter(actor_id=actor_id)
    else:raise ValueError("A specific session or actor is required.")
    return remove_leases(q)

def memberships(actor,row,now,*,editable=False):
    """Only active, authorized memberships. No reveal via own-work status."""
    if not teams_for(actor).filter(pk=row.team_id).exists():return []
    vis=visible_tables(actor,row.team)
    result=[]
    for tid in set([row.origin_table_id,row.general_table_id])-{None}:
        t=vis.get(tid)
        if not t or not active_membership_queryset(t,now).filter(pk=row.pk).exists():continue
        if editable:
            cols,modes=columns_for(actor,t)
            if not any(mode==PermissionMode.EDIT for mode in modes.values()):continue
        result.append(t)
    return sorted(result,key=lambda t: str(t.pk))

def reconcile_team_work(team_id,now,actor_id=None):
    """Permission changes never leave an orphan active lease authorizing writes."""
    q=live_q(now).filter(work__row__team_id=team_id)
    if actor_id:q=q.filter(actor_id=actor_id)
    leases=list(q.select_related("work__row","actor"))
    invalid=[x.pk for x in leases if not memberships(x.actor,x.work.row,now,editable=x.kind==LeaseKind.EDIT)]
    if invalid:remove_leases(WorkLease.objects.filter(pk__in=invalid))

def matching(lease,session,raw):
    return bool(lease and lease.work.session_id==session.pk and isinstance(raw,str) and
        len(raw)<=250 and constant_time_compare(lease.token_digest,digest("lease",raw)))

def lease_dto(lease,session=None):
    return {"kind":lease.kind,"ownerId":str(lease.actor_id),"ownerName":lease.actor.display_name,
           "mine":bool(session and lease.actor_id==session.actor_id),"sameSession":bool(session and lease.work.session_id==session.pk),
           "generation":str(lease.generation),"expiresAt":lease.expires_at}

def work_projection(rows,request,now):
    """Projected only for already authorized, active row IDs; no tokens."""
    session=session_for(request,now)
    q=live_q(now).filter(work_id__in=[r.pk for r in rows]).select_related("actor","work")
    result={}
    for x in q:
        result.setdefault(x.work_id,{})[x.kind]=lease_dto(x,session)
    return result

def allocate(row,session,kind,now):
    row=CustomerRow.objects.select_for_update().get(pk=row.pk)
    if row.lease_generation>=MAX_BIGINT:blocked("Row fencing capacity exhausted.")
    row.lease_generation+=1;row.save(update_fields=["lease_generation"])
    RowWork.objects.filter(row=row,leases__isnull=True).delete()
    anchor,_=RowWork.objects.get_or_create(row=row,defaults={"actor":session.actor,"session":session})
    if anchor.session_id!=session.pk:lock_error()
    raw=secrets.token_urlsafe(32)
    expiry=min(now+timedelta(seconds=TTL[kind]),session.expires_at)
    if expiry<=now:raise Problem("expired","Session expired.",409)
    lease=WorkLease.objects.create(work=anchor,actor=session.actor,kind=kind,token_digest=digest("lease",raw),
             generation=row.lease_generation,acquired_at=now,expires_at=expiry)
    invalidate(row.team_id)
    return {**lease_dto(lease,session),"token":raw,"rowId":str(row.pk),"rowNumber":str(row.row_number),"version":str(row.version)}

def kind_value(v):
    if not isinstance(v,str) or v not in TTL:bad("Choose reservation or edit.")
    return v

def current_slots(row,now):
    return {x.kind:x for x in live_q(now).filter(work_id=row.pk).select_related("work","actor")}

@endpoint(["POST"],actor_scoped=True,work_rate=True)
def action(request,pk,row_id,action):
    a=request.actor;t=table_for(a,pk);now=timezone.now();session=session_for(request,now)
    d=object_body(request,["kind","token","reservationToken","editToken","expectedVersion"],["kind"])
    kind=kind_value(d["kind"]);row=permitted_row(a,t,row_id,now)
    if kind==LeaseKind.EDIT:
        cols,modes=columns_for(a,t)
        if not any(x==PermissionMode.EDIT for x in modes.values()):forbidden()
    if "expectedVersion" in d:version_check(row,d["expectedVersion"])
    # Actor guard plus sorted current/held team guards acquired in endpoint.
    clean_expired(now,actor_id=a.pk);clean_expired(now,team_ids=[t.team_id])
    for team in set(RowWork.objects.filter(actor=a).values_list("row__team_id",flat=True)):
        reconcile_team_work(team,now,actor_id=a.pk)
    slots=current_slots(row,now);slot=slots.get(kind)
    if any(s.work.session_id!=session.pk for s in slots.values()):lock_error()
    if action=="acquire":
        if slot:lock_error("Already active in this login. Recover explicitly or use your existing token.")
        if kind==LeaseKind.RESERVATION:
            if live_q(now).filter(actor=a,kind=kind).exists():lock_error("Finish or explicitly release your current reservation first.")
            if slots.get(LeaseKind.EDIT) and not matching(slots[LeaseKind.EDIT],session,d.get("editToken")):
                lock_error("Finish editing first.")
        elif slots.get(LeaseKind.RESERVATION) and not matching(slots[LeaseKind.RESERVATION],session,d.get("reservationToken")):
            lock_error("Recover your reservation first.")
        return allocate(row,session,kind,now),201
    if not slot:raise Problem("expired","The work lease has expired or been released. Refresh.",409)
    if kind==LeaseKind.EDIT and slots.get(LeaseKind.RESERVATION) and not matching(slots[LeaseKind.RESERVATION],session,d.get("reservationToken")):
        lock_error("A current reservation token is required.")
    if action=="recover":
        # Explicit same-login recovery deletes old immutable fencing slot.
        # Never return/recreate the old token and never recover another login.
        remove_leases(WorkLease.objects.filter(pk=slot.pk),emit=False)
        return allocate(row,session,kind,now)
    if action=="renew":
        if not matching(slot,session,d.get("token")):lock_error("Your work token is no longer valid.")
        slot.expires_at=min(now+timedelta(seconds=TTL[kind]),session.expires_at)
        slot.save(update_fields=["expires_at"])
        # Renewal doesn't change ownership/order; no noisy invalidation on every heartbeat.
        return {**lease_dto(slot,session),"rowId":str(row.pk)}
    bad("Unknown work action.")

@endpoint(["GET"],actor_scoped=True)
def mine(request):
    now=timezone.now();session=session_for(request,now);a=request.actor
    clean_expired(now,actor_id=a.pk)
    for team in set(RowWork.objects.filter(actor=a).values_list("row__team_id",flat=True)):
        reconcile_team_work(team,now,actor_id=a.pk)
    result=[]
    for l in live_q(now).filter(actor=a).select_related("work__row","actor"):
        row=l.work.row;ts=memberships(a,row,now,editable=l.kind==LeaseKind.EDIT)
        if not ts:continue
        result.append({**lease_dto(l,session),"rowId":str(row.pk),"rowNumber":str(row.row_number),
                      "teamId":str(row.team_id),"tables":[{"id":str(t.pk),"name":t.name} for t in ts]})
    return {"leases":result,"serverNow":now}

@endpoint(["POST"],actor_scoped=True,work_rate=True)
def release(request):
    """Release even if original table is filtered, transferred or past cutoff.
    Token ownership, not current view, authorizes releasing one's own work.
    """
    now=timezone.now();a=request.actor;session=session_for(request,now)
    d=object_body(request,["rowId","kind","token"],["rowId","kind","token"])
    row_id=uuid_value(d["rowId"]);kind=kind_value(d["kind"])
    slot=live_q(now).filter(work_id=row_id,actor=a,kind=kind).select_related("work").first()
    if not slot:
        # Idempotent no-op without revealing another owner's existence.
        clean_expired(now,actor_id=a.pk)
        return {"released":False}
    if not matching(slot,session,d["token"]):lock_error("Your work token is no longer valid.")
    if kind==LeaseKind.RESERVATION and live_q(now).filter(work_id=row_id,kind=LeaseKind.EDIT).exists():
        lock_error("Save or discard the edit and release its editing lock first.")
    remove_leases(WorkLease.objects.filter(pk=slot.pk))
    return {"released":True}

@endpoint(["POST"],team_scoped=True,read=True)
def next_available(request,pk):
    a=request.actor;t=table_for(a,pk);now=timezone.now()
    d=object_body(request,[*QUERY_FIELDS,"afterRowId"],["afterRowId"])
    after=uuid_value(d["afterRowId"]);_,size=page_args(d)
    # Query ordering (including published view and personal search) is authoritative.
    q,*_=query_setup(a,t,d,now)
    found=False
    locked=live_q(now).filter(work_id=OuterRef("pk"))
    for i,(rid,number,busy) in enumerate(q.annotate(busy=Exists(locked)).values_list("pk","row_number","busy").iterator(chunk_size=200)):
        if found and not busy:
            return {"next":{"id":str(rid),"rowNumber":str(number),"page":i//size+1},"reason":"available"}
        if rid==after:found=True
    return {"next":None,"reason":"end" if found else "anchorUnavailable"}

def live_marker(actor,team,now):
    # The active-set hash also changes when a lease expires while the dispatcher
    # is down; renewal alone won't cause noisy full-page refreshes. No raw IDs,
    # hidden table predicates, counts or credentials leave the server.
    active=[(str(i),str(g)) for i,g in live_q(now).filter(work__row__team_id=team.pk).order_by("pk").values_list("pk","generation")]
    return command_fingerprint({"data":snapshot_key(actor,team,now),"leases":revision(team)["leases"],
        "active":active,"org":str(OrganizationState.objects.get(pk=1).revision)})

@endpoint(["GET"],team_scoped=True)
def live_state(request,team_id):
    team=team_for(request.actor,team_id);now=timezone.now()
    return {"revision":live_marker(request.actor,team,now),"serverNow":now}

@endpoint(["POST"],team_scoped=True,read=True)
def visible_snapshot(request,pk):
    a=request.actor;t=table_for(a,pk);now=timezone.now()
    d=object_body(request,["rowIds","datasetTypeId"],["rowIds"])
    ids=ids_list(d["rowIds"],200)
    cols,modes=columns_for(a,t,d.get("datasetTypeId"))
    q=active_membership_queryset(t,now).filter(pk__in=ids)
    if d.get("datasetTypeId"):q=q.filter(origin_table_id=uuid_value(d["datasetTypeId"]))
    by_id={r.pk:r for r in q.select_related("batch")}
    rows=[by_id[i] for i in ids if i in by_id]
    dtos=row_dtos(rows,t,cols,visible_tables(a,t.team),admin_metadata=a.role in ADMINS)
    states=work_projection(rows,request,now)
    for dto,row in zip(dtos,rows):dto["work"]=states.get(row.pk,{})
    return {"rows":dtos,"columns":[col_dto(c,modes[c.pk],t.team) for c in cols],"schemaRevision":str(t.schema_revision)}
