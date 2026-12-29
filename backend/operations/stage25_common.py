"""Shared transaction, scope, preview and projection primitives for Stage 25."""
from datetime import date
from uuid import UUID
from django.core import signing
from django.db.models import F, Q
from django.utils import timezone
from .models import *
from .access import ADMINS, bucket_columns, modes_for, table_visible, teams_for
from .clock import cairo_window, CAIRO, in_window
from .foundation import (active_membership_queryset, active_trash_queryset, historical_capabilities,
                         record_invalidation, command_fingerprint)
from .stage24_http import (bad, blocked, conflict, forbidden, missing, Problem, uuid_value, str_value)
from .stage24_auth import audit, digest
from .stage24_org import lookup

MAX_SELECTION=1000
MAX_ROWS=1000
MAX_CELL=4000
PREVIEW_AGE=120

def admin(actor):
    if actor.role not in ADMINS: forbidden()

def team_for(actor,pk):
    return lookup(teams_for(actor),pk)

def table_for(actor,pk,*,deleted=False):
    t=lookup(DataTable.objects.filter(team__in=teams_for(actor),deleted_at__isnull=not deleted),pk)
    if actor.role==Role.AGENT:
        cols=list(bucket_columns(t))
        if not table_visible(actor,cols,modes_for(actor,t,cols)): missing()
    return t

def visible_tables(actor,team):
    result={}
    for t in DataTable.objects.filter(team=team,deleted_at=None).order_by("name","pk"):
        cols=list(bucket_columns(t))
        if table_visible(actor,cols,modes_for(actor,t,cols)):
            result[t.pk]=t
    return result

def capabilities(actor):
    return historical_capabilities(actor)

def require_history(actor,export=False):
    admin(actor)
    if not capabilities(actor)["export" if export else "view"]: forbidden()

def decimal(value):
    if not isinstance(value,str) or not value.isascii() or not value.isdecimal() or len(value)>19:
        bad("Expected decimal-string revision.")
    n=int(value)
    if n>MAX_BIGINT: bad("Revision out of range.")
    return n

def op_id(data):
    return uuid_value(data.get("operationId"))

def revision(team):
    x=TeamRevision.objects.filter(team=team).first()
    return {k:str(getattr(x,k,0)) for k in ("rows","schema","access","views","leases")}

def snapshot_key(actor,team,now):
    start,end=cairo_window(now)
    return command_fingerprint({"team":str(team.pk),"revisions":{k:v for k,v in revision(team).items() if k!="leases"},"actor":str(actor.pk),
        "auth":str(actor.auth_revision),"window":[start.isoformat(),end.isoformat()]})

def schema_check(table,d):
    if decimal(d.get("expectedSchemaRevision"))!=table.schema_revision: conflict("Schema changed. Refresh.")

def receipt(actor,op,command,intent,team):
    fp=command_fingerprint({"team":str(team.pk),"command":command,"intent":intent})
    r=CommandReceipt.objects.filter(actor=actor,operation_id=op).first()
    if r and (r.command!=command or r.team_id!=team.pk or r.fingerprint!=fp):
        conflict("Operation ID already used for different intent.")
    return r,fp

def finish(actor,op,command,fp,team,value,*,table=None,stream=Stream.ROWS):
    # Store only safe counts and opaque non-sensitive IDs in command result.
    CommandReceipt.objects.create(actor=actor,operation_id=op,command=command,fingerprint=fp,team=team,result=value)
    record_invalidation(stream=stream,team_id=team.pk,table_id=table.pk if table else None,operation_id=op)
    if command in ("rows.transfer","rows.trash","rows.bulk","dataset.archiveRows","dataset.restoreRows","dataset.archiveBatches","dataset.restoreBatches","trash.restore"):
        audit(actor,command,"table" if table else "team",table.pk if table else team.pk,branch_id=team.branch_id,team_id=team.pk,op=op,
              details={"count":value.get("count",0)})
    return value

def sign_preview(request,command,intent,team,now):
    return signing.dumps({"actor":str(request.actor.pk),"session":digest("session",request.session.session_key),
      "command":command,"hash":command_fingerprint(intent),"snapshot":snapshot_key(request.actor,team,now)},
      salt="operations.stage25.preview")

def check_preview(request,token,command,intent,team,now):
    if not isinstance(token,str) or len(token)>4096: bad("Preview token required.")
    try: signed=signing.loads(token,salt="operations.stage25.preview",max_age=PREVIEW_AGE)
    except signing.BadSignature: conflict("Preview expired or invalid; review again.")
    expected={"actor":str(request.actor.pk),"session":digest("session",request.session.session_key),
      "command":command,"hash":command_fingerprint(intent),"snapshot":snapshot_key(request.actor,team,now)}
    if signed!=expected: conflict("Data, permissions, date window or selection changed; preview again.")

def ids_list(v,limit=MAX_SELECTION):
    if not isinstance(v,list) or not 1<=len(v)<=limit: bad("Select a bounded non-empty set.")
    ids=[uuid_value(x) for x in v]
    if len(set(ids))!=len(ids): bad("Duplicate selection.")
    return ids

def selected(qs,ids):
    rows=list(qs.filter(pk__in=ids).order_by("row_number"))
    if len(rows)!=len(ids): missing()
    return rows

def active_leases(rows,now):
    ids=[r.pk for r in rows]
    return WorkLease.objects.filter(work_id__in=ids,expires_at__gt=now,work__session__revoked_at=None,
        work__session__expires_at__gt=now)

def unlocked(rows,now):
    if active_leases(rows,now).exists(): raise Problem("locked","Selected records have active work. Release it first.",423)

def schema_unlocked(team,now):
    if WorkLease.objects.filter(work__row__team=team,expires_at__gt=now,work__session__revoked_at=None,work__session__expires_at__gt=now).exists():
        raise Problem("locked","Active work in this team; finish it before changing schema.",423)

def version_check(row,v):
    if decimal(v)!=row.version: conflict("Row changed. Refresh.")

def bump(row):
    row.version+=1
    row.save()

def history(actor,row,kind,op,table,**kw):
    return RowHistory.objects.create(team=row.team,row=row,actor=actor,actor_name=actor.display_name,
        type=kind,operation_id=op,row_version=row.version,table=table,**kw)

def value_for(c,value,team,*,orphan=False):
    value=str_value(value,MAX_CELL,"value",allow_empty=True)
    if c.read_only or c.computed: forbidden()
    if any((ord(ch)<32 and ch not in "\t\n\r") or ord(ch) in (0xfffe,0xffff) for ch in value):
        bad("Cell contains unsupported control characters.")
    if value and c.value_type==ColumnType.DATE:
        try:
            if date.fromisoformat(value).isoformat()!=value: raise ValueError()
        except ValueError: bad("Date must be YYYY-MM-DD.")
    if value and c.value_type==ColumnType.CHOICES and not orphan:
        opts=c.options
        if c.key=="agent" and c.origin==Origin.FIXED:
            opts=list(User.objects.filter(team=team,role__in=[Role.AGENT,Role.SUPER_AGENT],is_active=True,deleted_at=None).values_list("username",flat=True))
        if value not in opts: bad("Value is not an allowed choice.")
    return value

def col_dto(c,mode,team):
    from .stage24_permissions import col_dto as base
    v=base(c,mode)
    opts=c.options
    if c.key=="agent" and c.origin==Origin.FIXED:
        opts=list(User.objects.filter(team=team,role__in=[Role.AGENT,Role.SUPER_AGENT],is_active=True,deleted_at=None).order_by("username").values_list("username",flat=True))
    v.update(cellId=str(c.pk),origin=c.origin,options=opts,position=c.position,state=c.state)
    return v

def columns_for(actor,t,dataset_id=None,*,deleted=False):
    cols=list(bucket_columns(t))
    if dataset_id:
        if t.kind!=TableKind.GENERAL: bad("Dataset type only applies to a general table.")
        base_modes=modes_for(actor,t,cols)
        if not any(c.key=="datasetType" and base_modes[c.pk]!=PermissionMode.HIDDEN for c in cols): missing()
        dt=table_for(actor,uuid_value(dataset_id))
        if dt.team_id!=t.team_id or dt.kind!=TableKind.DATASET: missing()
        cols+=list(ColumnDefinition.objects.filter(owner_table=dt,state=ColumnState.ACTIVE).order_by("position","id"))
    if deleted:
        admin(actor)
        cols+=list(ColumnDefinition.objects.filter(team=t.team,state=ColumnState.DELETED).filter(
            Q(owner_table=t)|Q(owner_table=None,applies_to__in=["all",t.kind])).order_by("position","id"))
        if dataset_id:
            cols+=list(ColumnDefinition.objects.filter(owner_table=dt,state=ColumnState.DELETED).order_by("position","id"))
    modes=modes_for(actor,t,cols)
    return [c for c in cols if modes[c.pk]!=PermissionMode.HIDDEN],modes

def column_ref(cols,ref):
    if not isinstance(ref,str): bad("Invalid cell reference.")
    matches=[c for c in cols if str(c.pk)==ref or c.key==ref]
    if len(matches)!=1: bad("Unavailable or ambiguous column.")
    return matches[0]

def permitted_row(actor,t,pk,now,*,all_dates=False):
    if all_dates:
        require_history(actor)
        q=retained_rows(t)
    else: q=active_membership_queryset(t,now)
    return lookup(q,pk)

def retained_rows(t):
    q=CustomerRow.objects.filter(team=t.team)
    if t.kind==TableKind.DATASET: return q.filter(origin_table=t,origin_kind=TableKind.DATASET)
    return q.filter(general_table=t,trash_at=None)

def write_cell(actor,row,c,value,op,t,kind="edit",metadata=None):
    old=CustomerCell.objects.filter(row=row,column=c).first()
    before=old.value if old else ""
    if before==value: return False
    h=history(actor,row,kind,op,t,column=c,column_label=c.label,before=before,after=value,metadata=metadata or {})
    CustomerCell.objects.update_or_create(team=row.team,row=row,column=c,defaults={"value":value,"last_mutation":h})
    return True

def system_value(row,c,visible):
    if c.key=="uploadDate": return row.created_at.astimezone(CAIRO).date().isoformat() if row.created_at else ""
    if c.key=="datasetType": return visible[row.origin_table_id].name if row.origin_kind==TableKind.DATASET and row.origin_table_id in visible else ("Restricted" if row.origin_kind==TableKind.DATASET else "")
    if c.key=="@currentDestination":
        if row.trash_at: return "Trash"
        if not row.general_table_id: return ""
        return visible[row.general_table_id].name if row.general_table_id in visible else "Restricted"
    return ""

def row_dtos(rows,t,cols,visible,*,admin_metadata=False):
    cells={}
    for x in CustomerCell.objects.filter(row__in=rows,column_id__in=[c.pk for c in cols]).only("row_id","column_id","value","last_mutation_id"):
        cells[(x.row_id,x.column_id)]=x
    out=[]
    for r in rows:
        values={}
        stamps={}
        for c in cols:
            if c.owner_table_id and c.owner_table_id not in {t.pk,r.dataset_table_id}: continue
            x=cells.get((r.pk,c.pk))
            values[str(c.pk)]=system_value(r,c,visible) if c.computed else (x.value if x else "")
            if x and x.last_mutation_id: stamps[str(c.pk)]=str(x.last_mutation_id)
        v={"id":str(r.pk),"rowNumber":str(r.row_number),"version":str(r.version),"values":values,"mutationStamps":stamps,
           "membershipAt":(r.created_at if t.kind==TableKind.DATASET else r.general_entered_at) if admin_metadata or any(c.key=="uploadDate" for c in cols) else None,
           "originDatasetId":str(r.origin_table_id) if r.origin_kind==TableKind.DATASET and r.origin_table_id in visible and (t.kind==TableKind.DATASET or any(c.key=="datasetType" for c in cols)) else None}
        if any(c.key=="@currentDestination" for c in cols):
            v["currentDestination"]={"kind":"trash" if r.trash_at else "none" if not r.general_table_id else "general" if r.general_table_id in visible else "restricted",
                "tableId":str(r.general_table_id) if r.general_table_id in visible else None}
        if admin_metadata and t.kind==TableKind.DATASET:
            v.update(batchId=str(r.batch_id),batchArchivedAt=r.batch.archived_at,datasetExcludedAt=r.dataset_excluded_at)
        out.append(v)
    return out
