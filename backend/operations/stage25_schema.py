"""Recoverable schema commands. All writes use the stage24 serial transaction."""
from django.db.models import Max
from .models import *
from .stage25_common import *
from .stage24_http import endpoint,object_body,bool_value
from .stage24_org import name_value
from .stage24_permissions import tables as table_catalog

FIXED=(
 ("landline","Landline","text",False,"all",[]),("name","Name","text",False,"all",[]),
 ("contactPhone","Contact phone","text",False,"all",[]),("uploadDate","Upload date","date",True,"all",[]),
 ("agent","Agent","choices",False,"all",[]),("feedback","Feedback","choices",False,"all",["Accept","No Answer","Next time"]),
 ("agentNotes","Agent notes","text",False,"all",[]),("datasetType","Dataset type","text",True,"general",[]),
 ("@currentDestination","Current destination","text",True,"all",[]),
)

def ensure_fixed(team):
    for i,(key,label,kind,computed,applies,options) in enumerate(FIXED):
        existing=ColumnDefinition.objects.filter(team=team,owner_table=None,key=key).first()
        if existing:
            if existing.origin!=Origin.FIXED or existing.computed!=computed: blocked("Existing schema needs reviewed fixed-column mapping.")
            continue
        if ColumnDefinition.objects.filter(team=team,owner_table=None,state=ColumnState.ACTIVE,label__iexact=label).exists():
            blocked("Existing column conflicts with a required system column.")
        ColumnDefinition.objects.create(team=team,key=key,label=label,origin=Origin.FIXED,value_type=kind,
            computed=computed,read_only=computed,applies_to=applies,options=options,position=i)

def advance_schema(team,op):
    # Team shared/own schemas and derived general projections are coupled.
    # Advance all table revisions (even deleted tables) conservatively.
    DataTable.objects.filter(team=team).update(schema_revision=F("schema_revision")+1)
    record_invalidation(stream=Stream.ACCESS,team_id=team.pk,operation_id=op)

def team_schema_check(team,d):
    if decimal(d.get("expectedRevision"))!=int(revision(team)["schema"]): conflict("Team schema changed. Refresh.")

def table_info(t):
    return {"id":str(t.pk),"teamId":str(t.team_id),"name":t.name,"kind":t.kind,"schemaRevision":str(t.schema_revision),
            "deletedAt":t.deleted_at}

@endpoint(["GET","POST"])
def team_tables(request,team_id):
    a=request.actor
    team=team_for(a,team_id)
    if request.method=="GET":
        if request.GET.get("deleted")=="true":
            admin(a)
            return [table_info(t) for t in DataTable.objects.filter(team=team,deleted_at__isnull=False).order_by("name")]
        visible=visible_tables(a,team)
        return [{**table_info(t),"columns":[col_dto(c,modes[c.pk],team) for c in cols]}
                for t in visible.values() for cols,modes in [columns_for(a,t)]]
    admin(a)
    d=object_body(request,["name","kind","expectedRevision","operationId"],["name","kind","expectedRevision","operationId"])
    op=op_id(d); command="table.create"
    r,fp=receipt(a,op,command,d,team)
    if r: return r.result
    team_schema_check(team,d)
    now=timezone.now(); schema_unlocked(team,now)
    if d["kind"] not in TableKind.values: bad("Invalid table kind.")
    ensure_fixed(team)
    name=name_value(d["name"])
    if name.casefold() in {"trash","restricted"}:bad("Reserved system name.")
    t=DataTable.objects.create(team=team,name=name,kind=d["kind"])
    advance_schema(team,op); t.refresh_from_db()
    audit(a,command,"table",t.pk,branch_id=team.branch_id,team_id=team.pk,op=op)
    return finish(a,op,command,fp,team,{"tableId":str(t.pk),"schemaRevision":str(t.schema_revision)},table=t,stream=Stream.SCHEMA),201

@endpoint(["GET"])
def schema(request,pk):
    a=request.actor;t=table_for(a,pk)
    cols,modes=columns_for(a,t,request.GET.get("datasetTypeId"))
    return {**table_info(t),"columns":[col_dto(c,modes[c.pk],t.team) for c in cols],
            "teamRevisions":revision(t.team),"historicalAccess":capabilities(a),
            "canConfigure":a.role in ADMINS,"canImport":a.role in ADMINS,"canExport":a.role in ADMINS}

@endpoint(["PATCH"])
def table_detail(request,pk):
    a=request.actor;admin(a);t=table_for(a,pk)
    d=object_body(request,["name","kind","expectedSchemaRevision","operationId"],["expectedSchemaRevision","operationId"])
    op=op_id(d);cmd="table.update";r,fp=receipt(a,op,cmd,{"table":str(t.pk),**d},t.team)
    if r:return r.result
    schema_check(t,d);schema_unlocked(t.team,timezone.now())
    if "name" in d:
        t.name=name_value(d["name"])
        if t.name.casefold() in {"trash","restricted"}:bad("Reserved system name.")
    if "kind" in d and d["kind"]!=t.kind:
        if d["kind"] not in TableKind.values:bad("Invalid table kind.")
        if UploadBatch.objects.filter(origin_table=t).exists() or CustomerRow.objects.filter(Q(general_table=t)|Q(trash_previous_table=t)).exists() or RowHistory.objects.filter(Q(table=t)|Q(from_table=t)|Q(to_table=t)).exists():
            blocked("Table kind cannot change after retained use.")
        # Custom cells cannot silently change ownership semantics.
        if CustomerCell.objects.filter(column__owner_table=t).exists():blocked("Table has retained custom data.")
        t.kind=d["kind"]
    t.save();advance_schema(t.team,op);t.refresh_from_db()
    audit(a,cmd,"table",t.pk,branch_id=t.team.branch_id,team_id=t.team_id,op=op)
    return finish(a,op,cmd,fp,t.team,{"tableId":str(t.pk),"schemaRevision":str(t.schema_revision)},table=t,stream=Stream.SCHEMA)

@endpoint(["POST"])
def table_lifecycle(request,pk,action):
    a=request.actor;admin(a)
    t=lookup(DataTable.objects.filter(team__in=teams_for(a)),pk)
    d=object_body(request,["expectedSchemaRevision","operationId"],["expectedSchemaRevision","operationId"])
    op=op_id(d);cmd="table."+action;r,fp=receipt(a,op,cmd,{"table":str(t.pk),**d},t.team)
    if r:return r.result
    schema_check(t,d);schema_unlocked(t.team,timezone.now())
    if action=="delete":
        if t.deleted_at:missing()
        if CustomerRow.objects.filter(Q(origin_table=t)|Q(general_table=t)|Q(trash_previous_table=t)).exists() or UploadBatch.objects.filter(origin_table=t).exists():
            blocked("Table contains retained customer data.")
        t.deleted_at=timezone.now()
    else:
        if not t.deleted_at:missing()
        t.deleted_at=None
    t.save();advance_schema(t.team,op);t.refresh_from_db()
    audit(a,cmd,"table",t.pk,branch_id=t.team.branch_id,team_id=t.team_id,op=op)
    return finish(a,op,cmd,fp,t.team,{"tableId":str(t.pk),"schemaRevision":str(t.schema_revision)},table=t,stream=Stream.SCHEMA)

def label_value(v):
    from .models import clean_name
    s=clean_name(str_value(v,180,"label"))
    if not 1<=len(s)<=120:bad("Invalid column label.")
    return s

def label_check(team,owner,label,exclude=None):
    q=ColumnDefinition.objects.filter(team=team,state=ColumnState.ACTIVE,label__iexact=label)
    if owner:q=q.filter(Q(owner_table=owner)|Q(owner_table=None))
    if exclude:q=q.exclude(pk=exclude)
    if q.exists():conflict("An active column already has that label.")

def options_value(kind,v):
    if kind not in ColumnType.values:bad("Invalid column type.")
    if not isinstance(v,list) or len(v)>100:bad("Invalid options.")
    opts=[str_value(x,120,"option").strip() for x in v]
    if any(not x for x in opts) or len(set(opts))!=len(opts):bad("Options must be distinct and nonempty.")
    if kind!=ColumnType.CHOICES and opts:bad("Only choices columns have options.")
    return opts

def catalog(team,owner):
    q=ColumnDefinition.objects.filter(team=team,owner_table=owner)
    return {"revision":revision(team)["schema"],"columns":[col_dto(c,PermissionMode.READ if c.read_only else PermissionMode.EDIT,team)
                                           for c in q.exclude(state=ColumnState.PURGED).order_by("position","pk")]}

def column_command(request,team,owner,preview=False):
    a=request.actor;admin(a)
    if request.method=="GET":return catalog(team,owner)
    allowed=["action","columnId","label","key","type","options","position","expectedRevision","operationId","previewToken"]
    d=object_body(request,allowed,["action","expectedRevision"])
    action=d["action"]
    if action not in ("create","update","delete","restore","purge"):bad("Invalid column action.")
    if preview and action!="purge":bad("Only irreversible purge requires this preview.")
    cmd="column."+action; now=timezone.now()
    intent={"owner":str(owner.pk) if owner else None,**{k:v for k,v in d.items() if k not in ("previewToken","operationId")}}
    if not preview:
        op=op_id(d);r,fp=receipt(a,op,cmd,intent,team)
        if r:return r.result
    team_schema_check(team,d)
    schema_unlocked(team,now)
    if action=="create":ensure_fixed(team)
    q=ColumnDefinition.objects.filter(team=team,owner_table=owner)
    c=None
    if action!="create":
        c=lookup(q,uuid_value(d.get("columnId")))
        if c.origin==Origin.FIXED and not(action=="update" and c.key=="feedback" and set(d)<= {"action","columnId","options","expectedRevision","operationId"}):
            blocked("Fixed system columns cannot be modified.")
        if c.state==ColumnState.PURGED:missing()
    if action=="purge":
        if c.state!=ColumnState.DELETED:blocked("Delete the column before purging it.")
        count=CustomerCell.objects.filter(column=c).count()
        if preview:
            return {"affectedCells":count,"previewToken":sign_preview(request,cmd,intent,team,now)}
        check_preview(request,d.get("previewToken"),cmd,intent,team,now)
        CustomerCell.objects.filter(column=c).delete()
        RowHistory.objects.filter(column=c).update(before=None,after=None,redacted=True)
        ColumnPermission.objects.filter(column=c).delete()
        # Predicate values could contain removed data. Clear affected active and inactive definitions.
        views=list(TeamView.objects.filter(team=team))
        cleared=False
        for view in views:
            if str(c.pk) in str(view.definition) or c.key in str(view.definition):
                view.active=False;view.mode="";view.definition={};view.revision+=1;view.save();cleared=True
        if cleared:record_invalidation(stream=Stream.VIEWS,team_id=team.pk,operation_id=op)
        c.state=ColumnState.PURGED;c.purged_at=now;c.save()
    elif action=="create":
        if q.filter(state=ColumnState.ACTIVE).count()>=100:blocked("Column limit reached; retire unused columns before creating more.")
        label=label_value(d.get("label"));label_check(team,owner,label)
        key=str_value(d.get("key"),120,"key")
        if key.startswith("@") or not all(x.isalnum() or x in "_-" for x in key):bad("Invalid custom column key.")
        if q.filter(key=key).exists():conflict("Column key is reserved, including deleted/purged columns.")
        kind=d.get("type","text");opts=options_value(kind,d.get("options",[]))
        pos=d.get("position",100+(q.aggregate(m=Max("position"))["m"] or 0))
        if type(pos) is not int or not 0<=pos<=100000:bad("Invalid position.")
        c=ColumnDefinition.objects.create(team=team,owner_table=owner,key=key,label=label,origin=Origin.CUSTOM if owner else Origin.GLOBAL,
                                         value_type=kind,options=opts,position=pos)
    elif action=="update":
        if c.state!=ColumnState.ACTIVE:missing()
        if "label" in d:
            c.label=label_value(d["label"]);label_check(team,owner,c.label,c.pk)
        kind=d.get("type",c.value_type)
        if kind!=c.value_type and CustomerCell.objects.filter(column=c).exists():blocked("Retained values prevent changing column type.")
        c.options=options_value(kind,d.get("options",c.options if kind==c.value_type else []));c.value_type=kind
        if "position" in d:
            if type(d["position"]) is not int or not 0<=d["position"]<=100000:bad("Invalid position.")
            c.position=d["position"]
        c.save()
    elif action=="delete":
        if c.state!=ColumnState.ACTIVE:missing()
        c.state=ColumnState.DELETED;c.deleted_at=now;c.save()
        # Retain the original grants, including hidden, across recoverable deletion.
    elif action=="restore":
        if c.state!=ColumnState.DELETED:missing()
        label_check(team,owner,c.label,c.pk)
        c.state=ColumnState.ACTIVE;c.deleted_at=None;c.save()
    advance_schema(team,op)
    audit(a,cmd,"column",c.pk,branch_id=team.branch_id,team_id=team.pk,op=op)
    return finish(a,op,cmd,fp,team,{"columnId":str(c.pk),"state":c.state},table=owner,stream=Stream.SCHEMA)

@endpoint(["GET","PATCH"])
def shared(request,team_id):
    return column_command(request,team_for(request.actor,team_id),None)

@endpoint(["POST"])
def shared_preview(request,team_id):
    return column_command(request,team_for(request.actor,team_id),None,True)

@endpoint(["GET","PATCH"])
def custom(request,pk):
    t=table_for(request.actor,pk);return column_command(request,t.team,t)

@endpoint(["POST"])
def custom_preview(request,pk):
    t=table_for(request.actor,pk);return column_command(request,t.team,t,True)
