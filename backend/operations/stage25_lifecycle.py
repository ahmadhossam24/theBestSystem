"""Atomic row lifecycle, bulk changes, and the guarded Stage 25 cell-write contract."""
from django.db.models import Count, Exists, OuterRef
from django.utils.dateparse import parse_datetime
from django.utils.crypto import constant_time_compare
from .models import *
from .access import modes_for
from .stage25_common import *
from .stage24_http import endpoint,object_body,bool_value
from .stage25_import_export import xlsx_result,MAX_EXPORT,check_export_text

COMMON=["rowIds","expectedSchemaRevision","operationId","previewToken"]

def raw_intent(t,d):
    return {"table":str(t.pk),**{k:v for k,v in d.items() if k not in ("operationId","previewToken","reservationToken","editToken")}}

def version_intent(raw,rows,**extra):
    return {**raw,"rowVersions":{str(r.pk):str(r.version) for r in rows},**extra}

def clear_trash(r):
    r.trash_at=None;r.trash_by=None;r.trash_by_name="";r.trash_previous_table=None
    r.trash_previous_name="";r.trash_previous_entered_at=None;r.trash_previous_entry_source=""

def to_trash(actor,r,t,now):
    r.trash_previous_table=t;r.trash_previous_name=t.name
    r.trash_previous_entered_at=r.general_entered_at;r.trash_previous_entry_source=r.general_entry_source
    r.trash_at=now;r.trash_by=actor;r.trash_by_name=actor.display_name
    r.general_table=None;r.general_entered_at=None;r.general_entry_source=""

def transfer_to(r,target,now):
    clear_trash(r)
    r.general_table=target;r.general_entered_at=now;r.general_entry_source=EntrySource.TRANSFER

def target_general(actor,t,target_id):
    target=table_for(actor,uuid_value(target_id))
    if target.team_id!=t.team_id or target.kind!=TableKind.GENERAL:missing()
    return target

def lock_status(rows,now):
    return set(active_leases(rows,now).values_list("work_id",flat=True))

@endpoint(["POST"],team_scoped=True)
def transfers(request,pk,preview=False):
    a=request.actor;t=table_for(a,pk);now=timezone.now()
    d=object_body(request,[*COMMON,"targetTableId","action","reservationToken"],["rowIds","expectedSchemaRevision","action"])
    action=d["action"]
    if action not in ("transfer","trash"):bad("Invalid transfer action.")
    if action=="trash":
        if t.kind!=TableKind.GENERAL or d.get("targetTableId") is not None:blocked("Trash removes an existing general membership.")
        target=None
    else:target=target_general(a,t,d.get("targetTableId"))
    cmd="rows."+action;intent=raw_intent(t,d)
    if not preview:
        op=op_id(d);receipt_obj,fp=receipt(a,op,cmd,intent,t.team)
        if receipt_obj:return receipt_obj.result
    schema_check(t,d)
    rows=selected(active_membership_queryset(t,now),ids_list(d["rowIds"]))
    effective=version_intent(intent,rows,targetSchema=str(target.schema_revision) if target else None)
    # A reservation owned by this exact session/token may transfer after
    # acknowledged save/release of its edit lock. All other work blocks.
    from .stage26_work import session_for,matching,remove_leases,memberships
    session=session_for(request,now)
    locked=set()
    owned=[]
    for lease in active_leases(rows,now).select_related("work"):
        if lease.kind==LeaseKind.RESERVATION and matching(lease,session,d.get("reservationToken")):owned.append(lease)
        else:locked.add(lease.work_id)
    if preview:
        # Generic reconfirmation: no unauthorized destination identity or values.
        return {"affectedCount":len(rows),"lockedCount":len(locked),"unlockedRowIds":[str(r.pk) for r in rows if r.pk not in locked],
            "requiresConfirmation":True,"previewToken":sign_preview(request,cmd,effective,t.team,now)}
    check_preview(request,d.get("previewToken"),cmd,effective,t.team,now)
    if locked:raise Problem("locked","Selected records have active work. Release it first.",423)
    changed=0
    released=False
    owned_ids={x.work_id:x.pk for x in owned}
    for r in rows:
        old=r.general_table or r.trash_previous_table
        if target and r.general_table_id==target.pk and not r.trash_at:continue
        if action=="trash":to_trash(a,r,t,now)
        else:transfer_to(r,target,now)
        bump(r);changed+=1
        history(a,r,action,op,t,from_table=old,to_table=target,from_table_name=old.name if old else "",
            to_table_name=target.name if target else "")
        # Keep reservation across memberships if still visible. An inaccessible
        # row cannot remain active work after explicit transfer/Trash.
        if r.pk in owned_ids and not memberships(a,r,now):
            remove_leases(WorkLease.objects.filter(pk=owned_ids[r.pk]));released=True
    return finish(a,op,cmd,fp,t.team,{"count":changed,"unchanged":len(rows)-changed,**({"reservationReleased":True} if released else {})},table=t)

@endpoint(["POST"],team_scoped=True)
def bulk(request,pk,preview=False):
    a=request.actor;admin(a);t=table_for(a,pk);now=timezone.now()
    d=object_body(request,[*COMMON,"cellId","value","datasetTypeId"],["rowIds","expectedSchemaRevision","cellId","value"])
    cmd="rows.bulk";intent=raw_intent(t,d)
    if not preview:
        op=op_id(d);r,fp=receipt(a,op,cmd,intent,t.team)
        if r:return r.result
    schema_check(t,d)
    cols,modes=columns_for(a,t,d.get("datasetTypeId"))
    c=column_ref(cols,d["cellId"])
    if c.value_type!=ColumnType.CHOICES or modes[c.pk]!=PermissionMode.EDIT:bad("Bulk edits are limited to editable choice fields.")
    value=value_for(c,d["value"],t.team)
    q=active_membership_queryset(t,now)
    if d.get("datasetTypeId"):q=q.filter(origin_table_id=uuid_value(d["datasetTypeId"]))
    rows=selected(q,ids_list(d["rowIds"]))
    if c.owner_table_id and any(c.owner_table_id not in {t.pk,r.dataset_table_id} for r in rows):bad("Column does not belong to all selected records.")
    effective=version_intent(intent,rows)
    locked=lock_status(rows,now)
    if preview:return {"affectedCount":len(rows),"lockedCount":len(locked),"unlockedRowIds":[str(r.pk) for r in rows if r.pk not in locked],
                      "previewToken":sign_preview(request,cmd,effective,t.team,now)}
    check_preview(request,d.get("previewToken"),cmd,effective,t.team,now);unlocked(rows,now)
    changed=0
    values=dict(CustomerCell.objects.filter(row__in=rows,column=c).values_list("row_id","value"))
    for r in rows:
        if values.get(r.pk,"")==value:continue
        bump(r);write_cell(a,r,c,value,op,t,"bulk-edit");changed+=1
    return finish(a,op,cmd,fp,t.team,{"count":changed,"unchanged":len(rows)-changed},table=t)

def live_edit(request,row,d,now):
    # Valid, unexpired, session-bound token is the write fence.
    a=request.actor
    token=str_value(d.get("editToken"),250,"editToken")
    leases=list(active_leases([row],now).select_related("work__session"))
    edit=next((x for x in leases if x.kind==LeaseKind.EDIT),None)
    def match(lease,raw):
        return lease and isinstance(raw,str) and len(raw)<=250 and lease.actor_id==a.pk and lease.work.session.actor_id==a.pk and (
          lease.work.session.session_digest==digest("session",request.session.session_key)) and constant_time_compare(lease.token_digest,digest("lease",raw))
    if not match(edit,token):raise Problem("locked","A valid current row editing lease is required.",423)
    reservation=next((x for x in leases if x.kind==LeaseKind.RESERVATION),None)
    if reservation and not match(reservation,d.get("reservationToken")):
        raise Problem("locked","A valid reservation lease is also required.",423)

@endpoint(["PATCH"],team_scoped=True)
def cell(request,pk,row_id):
    a=request.actor;t=table_for(a,pk);now=timezone.now()
    d=object_body(request,["cellId","value","expectedVersion","expectedSchemaRevision","editToken","reservationToken","operationId","datasetTypeId"],
                  ["cellId","value","expectedVersion","expectedSchemaRevision","editToken","operationId"])
    # Raw edit/reservation tokens must never be persisted in receipts.
    intent={"row":str(row_id),**{k:v for k,v in raw_intent(t,d).items() if k not in ("editToken","reservationToken")}}
    cmd="row.cell";op=op_id(d)
    cols,modes=columns_for(a,t,d.get("datasetTypeId"));c=column_ref(cols,d["cellId"])
    if modes[c.pk]!=PermissionMode.EDIT:forbidden()
    row=permitted_row(a,t,row_id,now)
    if c.owner_table_id and c.owner_table_id not in {t.pk,row.dataset_table_id}:missing()
    r,fp=receipt(a,op,cmd,intent,t.team)
    if r:return r.result
    schema_check(t,d);version_check(row,d["expectedVersion"])
    live_edit(request,row,d,now)
    value=value_for(c,d["value"],t.team)
    prev=CustomerCell.objects.filter(row=row,column=c).values_list("value",flat=True).first() or ""
    changed=prev!=value
    if changed:bump(row);write_cell(a,row,c,value,op,t)
    stamp=CustomerCell.objects.filter(row=row,column=c).values_list("last_mutation_id",flat=True).first()
    return finish(a,op,cmd,fp,t.team,{"rowId":str(row.pk),"version":str(row.version),"changed":changed,"historyId":str(stamp) if changed and stamp else None},table=t)

def batch_allowed(a,b,now):
    if capabilities(a)["view"]:return True
    window=cairo_window(now)
    return in_window(b.uploaded_at,window) and not b.rows.filter(Q(created_at__isnull=True)|Q(created_at__lt=window[0])|Q(created_at__gte=window[1])).exists()

@endpoint(["GET"],team_scoped=True)
def batches(request,pk):
    a=request.actor;admin(a);t=table_for(a,pk);now=timezone.now()
    try:
        limit=int(request.GET.get("limit",200));offset=int(request.GET.get("offset",0))
    except ValueError:bad("Invalid batch pagination.")
    if not 1<=limit<=200 or not 0<=offset<=100000:bad("Invalid batch pagination.")
    q=UploadBatch.objects.filter(origin_table=t)
    if not capabilities(a)["view"]:
        start,end=cairo_window(now)
        old=CustomerRow.objects.filter(batch_id=OuterRef("pk")).filter(Q(created_at__isnull=True)|Q(created_at__lt=start)|Q(created_at__gte=end))
        q=q.filter(uploaded_at__gte=start,uploaded_at__lt=end).annotate(has_old=Exists(old)).filter(has_old=False)
    for param,lookup_op in (("uploadedFrom","uploaded_at__gte"),("uploadedUntil","uploaded_at__lt")):
        if param in request.GET:
            try: stamp=parse_datetime(request.GET[param])
            except ValueError:bad("Invalid upload timestamp.")
            if stamp is None or timezone.is_naive(stamp):bad("Use an ISO timestamp with timezone.")
            q=q.filter(**{lookup_op:stamp})
    if "archived" in request.GET:
        flag=request.GET["archived"]
        if flag not in ("true","false"):bad("Invalid archived filter.")
        q=q.filter(archived_at__isnull=flag=="false")
    result=[]
    for b in q.order_by("-recorded_at","pk")[offset:offset+limit]:
        rows=b.rows.all()
        states={"trash":rows.filter(trash_at__isnull=False).count(),"none":rows.filter(trash_at=None,general_table=None).count(),
                "general":rows.filter(general_table__isnull=False).count()}
        # Counts describe dataset batch rows, not inferred business states.
        feedback=CustomerCell.objects.filter(row__batch=b,column__key="feedback",column__origin=Origin.FIXED).exclude(value="").count()
        result.append({"id":str(b.pk),"filename":b.filename,"uploadedAt":b.uploaded_at,"uploader":b.uploader_name,
             "initialCount":b.initial_count,"archivedAt":b.archived_at,"individuallyArchived":rows.filter(dataset_excluded_at__isnull=False).count(),
             "destinationCounts":states,"withFeedback":feedback,"withoutFeedback":rows.count()-feedback,
             "activeWork":WorkLease.objects.filter(work__row__batch=b,expires_at__gt=now,work__session__revoked_at=None,
                                                  work__session__expires_at__gt=now).values("work_id").distinct().count()})
    return result

@endpoint(["POST"],team_scoped=True)
def archive(request,pk,preview=False):
    a=request.actor;admin(a);t=table_for(a,pk);now=timezone.now()
    if t.kind!=TableKind.DATASET:blocked("Only dataset membership can be archived.")
    d=object_body(request,[*COMMON,"batchIds","action"],["expectedSchemaRevision","action"])
    action=d["action"]
    if action not in ("archiveRows","restoreRows","archiveBatches","restoreBatches"):bad("Invalid archive operation.")
    cmd="dataset."+action;intent=raw_intent(t,d)
    if not preview:
        op=op_id(d);r,fp=receipt(a,op,cmd,intent,t.team)
        if r:return r.result
    schema_check(t,d)
    bset=[]
    is_batch=action.endswith("Batches");restoring=action.startswith("restore")
    if is_batch:
        if "rowIds" in d:bad("Choose either rows or batches.")
        ids=ids_list(d.get("batchIds"),100)
        bset=list(UploadBatch.objects.filter(origin_table=t,pk__in=ids))
        if len(bset)!=len(ids):missing()
        if any(not batch_allowed(a,b,now) for b in bset):missing()
        if any(bool(b.archived_at)!=restoring for b in bset):conflict("Batch archive state changed.")
        q=retained_rows(t).filter(batch__in=bset)
        if q.count()>5000:blocked("Select fewer batches (5,000-row command limit).")
        rows=list(q.order_by("row_number"))
    else:
        if "batchIds" in d:bad("Choose either rows or batches.")
        q=retained_rows(t)
        if not capabilities(a)["view"]:
            start,end=cairo_window(now);q=q.filter(created_at__gte=start,created_at__lt=end)
        rows=selected(q,ids_list(d.get("rowIds")))
        if any(bool(r.dataset_excluded_at)!=restoring for r in rows):conflict("Row archive state changed.")
    effective=version_intent(intent,rows,batches={str(b.pk):b.archived_at.isoformat() if b.archived_at else None for b in bset})
    locked=lock_status(rows,now)
    if preview:return {"affectedCount":len(rows),"lockedCount":len(locked),"previewToken":sign_preview(request,cmd,effective,t.team,now)}
    check_preview(request,d.get("previewToken"),cmd,effective,t.team,now);unlocked(rows,now)
    for b in bset:
        b.archived_at=None if restoring else now;b.archived_by=None if restoring else a;b.save()
    for r in rows:
        if not is_batch:r.dataset_excluded_at=None if restoring else now;r.dataset_excluded_by=None if restoring else a
        bump(r);history(a,r,action,op,t)
    return finish(a,op,cmd,fp,t.team,{"count":len(rows),"batchCount":len(bset)},table=t)

def trash_records(a,team,now,all_dates):
    admin(a)
    if all_dates:require_history(a);return CustomerRow.objects.filter(team=team,trash_at__isnull=False)
    return active_trash_queryset(team.pk,now)

def trash_filter(actor,team,q,d):
    if "rowNumber" in d:q=q.filter(row_number=decimal(d["rowNumber"]))
    if "previousTableId" in d:
        t=lookup(DataTable.objects.filter(team=team,kind=TableKind.GENERAL),uuid_value(d["previousTableId"]))
        q=q.filter(trash_previous_table=t)
    if "search" in d:
        search=str_value(d["search"],200,"search",allow_empty=True)
        if search:
            cells=CustomerCell.objects.filter(row_id=OuterRef("pk"),column__state=ColumnState.ACTIVE,value__icontains=search).filter(
                Q(column__owner_table_id=OuterRef("trash_previous_table_id"))|Q(column__owner_table=None,column__applies_to__in=["all","general"]))
            q=q.annotate(matches=Exists(cells)).filter(Q(matches=True)|Q(trash_previous_name__icontains=search))
    return q

def trash_dtos(rows,visible):
    # Trash is an admin-only workflow. Keep scope and snapshot fields small; general
    # properties are read from the previous membership, not from client data.
    result=[]
    for r in rows:
        cols=list(bucket_columns(r.trash_previous_table))
        vals=row_dtos([r],r.trash_previous_table,cols,visible,admin_metadata=True)[0]["values"]
        result.append({"id":str(r.pk),"rowNumber":str(r.row_number),"version":str(r.version),
            "previousTableId":str(r.trash_previous_table_id),"previousTableName":r.trash_previous_name or r.trash_previous_table.name,
            "previousEnteredAt":r.trash_previous_entered_at,"trashAt":r.trash_at,"trashBy":r.trash_by_name,
            "values":vals,"columns":[{"id":str(c.pk),"label":c.label} for c in cols]})
    return result

@endpoint(["POST"],team_scoped=True,read=True)
def trash_query(request,team_id):
    a=request.actor;team=team_for(a,team_id);now=timezone.now()
    d=object_body(request,["allDates","page","pageSize","snapshotRevision","rowNumber","previousTableId","search"])
    all_dates=bool_value(d.get("allDates",False))
    q=trash_records(a,team,now,all_dates)
    q=trash_filter(a,team,q,d)
    from .stage25_query import page_args
    page,size=page_args(d)
    key=snapshot_key(a,team,now)
    if d.get("snapshotRevision") not in (None,key):conflict("Snapshot changed.")
    count=q.count();rows=list(q.select_related("trash_previous_table").order_by("-trash_at","row_number")[(page-1)*size:page*size])
    return {"rows":trash_dtos(rows,visible_tables(a,team)),"page":page,"pageSize":size,"filteredTotal":count,"snapshotRevision":key,"serverNow":now}

@endpoint(["POST"],team_scoped=True)
def trash_restore(request,team_id,preview=False):
    a=request.actor;admin(a);team=team_for(a,team_id);now=timezone.now()
    d=object_body(request,["rowIds","targetTableId","allDates","operationId","previewToken"],["rowIds"])
    all_dates=bool_value(d.get("allDates",False))
    q=trash_records(a,team,now,all_dates)
    target=None
    if d.get("targetTableId"):
        target=table_for(a,uuid_value(d["targetTableId"]))
        if target.team_id!=team.pk or target.kind!=TableKind.GENERAL:missing()
    cmd="trash.restore";intent={"team":str(team.pk),**{k:v for k,v in d.items() if k not in ("previewToken","operationId")}}
    if not preview:
        op=op_id(d);r,fp=receipt(a,op,cmd,intent,team)
        if r:return r.result
    rows=selected(q,ids_list(d["rowIds"]))
    for row in rows:
        if target is None and (row.trash_previous_table.deleted_at or row.trash_previous_table.kind!=TableKind.GENERAL):
            blocked("Select a valid recovery destination.")
    effective=version_intent(intent,rows)
    if preview:return {"affectedCount":len(rows),"lockedCount":len(lock_status(rows,now)),"previewToken":sign_preview(request,cmd,effective,team,now)}
    check_preview(request,d.get("previewToken"),cmd,effective,team,now);unlocked(rows,now)
    for row in rows:
        prior=row.trash_previous_table;dest=target or prior
        if dest.pk==prior.pk:
            entered=row.trash_previous_entered_at;source=row.trash_previous_entry_source
        else:entered=now;source=EntrySource.TRANSFER
        clear_trash(row);row.general_table=dest;row.general_entered_at=entered;row.general_entry_source=source
        bump(row);history(a,row,"trash.restore",op,dest,from_table=prior,to_table=dest,from_table_name=prior.name,to_table_name=dest.name)
    return finish(a,op,cmd,fp,team,{"count":len(rows)})

@endpoint(["POST"],team_scoped=True,read=True)
def trash_export(request,team_id):
    a=request.actor;admin(a);team=team_for(a,team_id);now=timezone.now()
    d=object_body(request,["allDates","rowIds","rowNumber","previousTableId","search","snapshotRevision"])
    all_dates=bool_value(d.get("allDates",False))
    if all_dates:require_history(a,export=True)
    q=trash_filter(a,team,trash_records(a,team,now,all_dates),d)
    if d.get("snapshotRevision") not in (None,snapshot_key(a,team,now)):conflict("Snapshot changed.")
    if "rowIds" in d:
        ids=ids_list(d["rowIds"])
        if q.filter(pk__in=ids).count()!=len(ids):missing()
        q=q.filter(pk__in=ids)
    if q.count()>MAX_EXPORT:blocked("Export limit exceeded.")
    rows=list(q.order_by("-trash_at","row_number"))
    # Stable union of previous-table columns: never conflate same label/different ownership.
    column_map={}
    table_cols={}
    for t in DataTable.objects.filter(pk__in={r.trash_previous_table_id for r in rows}):
        cs=list(bucket_columns(t));table_cols[t.pk]=cs
        for c in cs:column_map[c.pk]=c.label+(f" [{t.name}]" if c.owner_table_id else "")
    if len(rows)*max(1,len(column_map))>500000:blocked("Export cell limit exceeded.")
    check_export_text([r.pk for r in rows],column_map)
    values={(c.row_id,c.column_id):c.value for c in CustomerCell.objects.filter(row__in=rows,column_id__in=column_map)}
    vis=visible_tables(a,team);header=["Row number","Previous table","Previous entry","Trashed at",*column_map.values()]
    records=[]
    for r in rows:
        cs={c.pk:c for c in table_cols[r.trash_previous_table_id]}
        records.append([str(r.row_number),r.trash_previous_name or r.trash_previous_table.name,r.trash_previous_entered_at,r.trash_at,
            *[(system_value(r,cs[cid],vis) if cs[cid].computed else values.get((r.pk,cid),"")) if cid in cs else "" for cid in column_map]])
    return xlsx_result(header,records,"trash.xlsx")

def rename_assignments(actor,old_username,new_username,operation_id):
    """Atomic identity repair, not automatic assignment. Called by scoped user edit."""
    if old_username==new_username:return
    cells=CustomerCell.objects.filter(column__origin=Origin.FIXED,column__key="agent",value__iexact=old_username).select_related(
        "row__team","row__batch","row__origin_table","row__general_table","row__trash_previous_table","column")
    if cells.count()>5000:blocked("Retained assignments require a reviewed bulk identity migration.")
    items=list(cells.order_by("row__team_id","row__row_number"))
    if not items:return
    scope=set(teams_for(actor).values_list("pk",flat=True));now=timezone.now();window=cairo_window(now)
    for x in items:
        r=x.row
        active_dataset=r.origin_kind==TableKind.DATASET and not r.batch.archived_at and not r.dataset_excluded_at and in_window(r.created_at,window)
        active_general=r.general_table_id is not None and in_window(r.general_entered_at,window)
        if r.team_id not in scope or (not (active_dataset or active_general) and not capabilities(actor)["view"]):
            blocked("Retained assignments require a director or authorized historical scope for identity repair.")
    unlocked([x.row for x in items],now)
    teams=set()
    for x in items:
        r=x.row;t=r.general_table or r.trash_previous_table or r.origin_table
        bump(r);write_cell(actor,r,x.column,new_username,operation_id,t,"assignee-rename")
        teams.add(r.team_id)
    for tid in sorted(teams,key=str):
        record_invalidation(stream=Stream.ROWS,team_id=tid,operation_id=operation_id)
