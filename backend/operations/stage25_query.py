"""Permission-projected SQL filters, sorting, counts, views and history."""
from datetime import date
from django.db.models import Q, F, Value, Case, When, CharField, TextField, IntegerField, Subquery, OuterRef
from django.db.models.functions import Coalesce, Cast, TruncDate, Lower, NullIf
from .models import *
from .stage25_common import *
from .stage24_http import endpoint,object_body,bool_value
from .clock import CAIRO

QUERY_FIELDS=("page","pageSize","view","datasetTypeId","search","filters","sort","snapshotRevision")
PAGE_SIZES=(10,50,100,200)

def date_text(v):
    try:
        if not isinstance(v,str) or date.fromisoformat(v).isoformat()!=v:raise ValueError()
    except ValueError:bad("Invalid date filter.")
    return v

def spec(data,cols,*,stored=False):
    search=str_value(data.get("search",""),200,"search",allow_empty=True)
    filters=data.get("filters",[]);sort=data.get("sort",[])
    if not isinstance(filters,list) or len(filters)>30 or not isinstance(sort,list) or len(sort)>5:bad("Invalid query conditions.")
    result={"search":search,"filters":[],"sort":[]}
    if search:
        refs=data.get("searchColumns",[]) if stored else [str(c.pk) for c in cols]
        if not isinstance(refs,list) or (stored and not refs):bad("Invalid published search.")
        result["searchColumns"]=[str(column_ref(cols,x).pk) for x in refs]
    for f in filters:
        if not isinstance(f,dict) or set(f)-{"cellId","op","values"}:bad("Invalid filter.")
        c=column_ref(cols,f.get("cellId"));op=f.get("op");values=f.get("values",[])
        allowed={"in","notIn","exact","empty","notEmpty"}
        if c.value_type==ColumnType.TEXT:allowed|={"contains"}
        if c.value_type==ColumnType.DATE:allowed|={"between","gte","lte"}
        if not isinstance(op,str) or op not in allowed or not isinstance(values,list) or len(values)>100:bad("Invalid filter operator.")
        vals=[str_value(x,MAX_CELL,"filter",allow_empty=True) for x in values]
        if op in ("empty","notEmpty") and vals or op in ("contains","exact","gte","lte") and len(vals)!=1 or op=="between" and len(vals)!=2 or op in ("in","notIn") and not vals:
            bad("Invalid filter values.")
        if c.value_type==ColumnType.DATE:
            vals=[date_text(x) if x else x for x in vals]
            if op in ("between","gte","lte") and any(not x for x in vals):bad("A date boundary is required.")
        if op=="between" and vals[0]>vals[1]:bad("Invalid date range.")
        result["filters"].append({"cellId":str(c.pk),"op":op,"values":vals})
    seen=set()
    for s in sort:
        if not isinstance(s,dict) or set(s)!={"cellId","direction"} or s["direction"] not in ["asc","desc"]:bad("Invalid sort.")
        cid="@rowNumber" if s["cellId"]=="@rowNumber" else str(column_ref(cols,s["cellId"]).pk)
        if cid in seen:bad("Duplicate sort field.")
        seen.add(cid);result["sort"].append({"cellId":cid,"direction":s["direction"]})
    return result

def annotations(cols,visible):
    fields={};aliases={}
    vis_ids=list(visible)
    # Names are projected only when their IDs are actually authorized.
    for i,c in enumerate(cols):
        alias=f"col_{i}";aliases[str(c.pk)]=alias
        if c.computed and c.key=="uploadDate":
            expr=Coalesce(Cast(TruncDate("created_at",tzinfo=CAIRO),CharField()),Value(""))
        elif c.computed and c.key=="datasetType":
            expr=Case(When(origin_kind=TableKind.GENERAL,then=Value("")),
                      When(origin_table_id__in=vis_ids,then=F("origin_table__name")),default=Value("Restricted"),output_field=CharField())
        elif c.computed and c.key=="@currentDestination":
            expr=Case(When(trash_at__isnull=False,then=Value("Trash")),When(general_table=None,then=Value("")),
                 When(general_table_id__in=vis_ids,then=F("general_table__name")),default=Value("Restricted"),output_field=CharField())
        elif c.computed:expr=Value("")
        else:
            expr=Coalesce(Subquery(CustomerCell.objects.filter(row_id=OuterRef("pk"),column=c).values("value")[:1],output_field=TextField()),
                          Value("",output_field=TextField()),output_field=TextField())
        fields[alias]=expr
    return fields,aliases

def condition(s,aliases,cols):
    q=Q()
    if s.get("search"):
        by_id={str(c.pk):c for c in cols}
        stored_ids=[k for k in s["searchColumns"] if not by_id[k].computed]
        # One semi-join against only authorized stored fields instead of one
        # correlated value lookup per column per row. Computed labels retain
        # the existing permission-safe CASE expressions.
        searches=[Q(pk__in=CustomerCell.objects.filter(column_id__in=stored_ids,value__icontains=s["search"]).values("row_id"))] if stored_ids else []
        searches += [Q(**{aliases[k]+"__icontains":s["search"]}) for k in s["searchColumns"] if by_id[k].computed]
        if not searches: q&=Q(pk__isnull=True)
        else:
            any_q=searches[0]
            for x in searches[1:]:any_q|=x
            q&=any_q
    for f in s["filters"]:
        alias=aliases[f["cellId"]];op=f["op"];v=f["values"]
        if op=="in":x=Q(**{alias+"__in":v})
        elif op=="notIn":x=~Q(**{alias+"__in":v})
        elif op=="exact":x=Q(**{alias:v[0]})
        elif op=="contains":x=Q(**{alias+"__icontains":v[0]})
        elif op=="empty":x=Q(**{alias:""})
        elif op=="notEmpty":x=~Q(**{alias:""})
        elif op=="between":x=Q(**{alias+"__gte":v[0],alias+"__lte":v[1]}) & ~Q(**{alias:""})
        else:x=Q(**{alias+"__"+op:v[0]}) & ~Q(**{alias:""})
        q&=x
    return q

def order(s,aliases):
    result=[]
    for x in s["sort"]:
        expr=F("row_number") if x["cellId"]=="@rowNumber" else NullIf(Lower(F(aliases[x["cellId"]])),Value(""))
        result.append(expr.asc(nulls_last=True) if x["direction"]=="asc" else expr.desc(nulls_last=True))
    return result

def view_dependencies(d,cols,actor,t):
    ids={x["cellId"] for x in d["filters"]}|{x["cellId"] for x in d["sort"] if x["cellId"]!="@rowNumber"}|set(d.get("searchColumns",[]))
    if d.get("datasetTypeId"):
        ids|={str(c.pk) for c in cols if c.key=="datasetType"}
    dependencies=[c for c in cols if str(c.pk) in ids]
    visible=visible_tables(actor,t.team)
    for c in dependencies:
        kind={"@currentDestination":TableKind.GENERAL,"datasetType":TableKind.DATASET}.get(c.key) if c.computed else None
        if kind and DataTable.objects.filter(team=t.team,kind=kind,deleted_at=None).exclude(pk__in=visible).exists():
            blocked("Published view is unavailable.")
    return {str(c.pk):[c.value_type,str(c.owner_table_id or ""),sorted(c.options)] for c in dependencies}


def view_definition(actor,t,v):
    if not v or not v.active:return None,None
    try:
        d=v.definition
        cols,_=columns_for(actor,t,d.get("datasetTypeId"))
        validated=spec(d,cols,stored=True)
        if d.get("datasetTypeId"):validated["datasetTypeId"]=d["datasetTypeId"]
        if d.get("dependencies")!=view_dependencies(validated,cols,actor,t):return None,None
        return validated,cols
    except Problem:return None,None

def view_state(actor,t,v):
    if not v or not v.active:return {"active":False,"revision":str(v.revision if v else 0)}
    d,cols=view_definition(actor,t,v)
    if d is None:return {"active":True,"available":False,**({"revision":str(v.revision)} if actor.role in ADMINS else {})}
    # No hidden predicate, order, instructions or name leaks for unavailable views.
    return {"active":True,"available":True,"revision":str(v.revision),"mode":v.mode,"name":v.name,
            "instructions":v.instructions,"definition":d,"publishedBy":v.published_by.display_name if v.published_by else "", "publishedAt":v.published_at}

def query_setup(actor,t,d,now,*,historical=False,export=False,deleted=False,archive_scope=None):
    if historical:require_history(actor,export=export)
    cols,modes=columns_for(actor,t,d.get("datasetTypeId"),deleted=deleted)
    personal=spec(d,cols)
    v=TeamView.objects.filter(table=t).first()
    state=view_state(actor,t,v)
    use=d.get("view","team" if actor.role in {Role.AGENT,Role.SUPER_AGENT} else "personal")
    if use not in ("team","personal"):bad("Invalid view.")
    if archive_scope is not None:
        admin(actor)
        if t.kind!=TableKind.DATASET or archive_scope not in ("archived","active","all"):bad("Invalid dataset archive scope.")
        if use!="personal":bad("Archive management uses Personal View only.")
        base=retained_rows(t)
        if not historical:
            start,end=cairo_window(now);base=base.filter(created_at__gte=start,created_at__lt=end)
        archived=Q(batch__archived_at__isnull=False)|Q(dataset_excluded_at__isnull=False)
        if archive_scope=="archived":base=base.filter(archived)
        if archive_scope=="active":base=base.exclude(archived)
        if d.get("batchId"):base=base.filter(batch_id=uuid_value(d["batchId"]))
    else:base=retained_rows(t) if historical else active_membership_queryset(t,now)
    if d.get("datasetTypeId"):base=base.filter(origin_table_id=uuid_value(d["datasetTypeId"]),origin_kind=TableKind.DATASET)
    eligible=base.count()
    viewdef=None
    annotations_cols=list(cols)
    if use=="team" and state.get("active"):
        if not state.get("available"):blocked("Published view is unavailable. Switch to Personal View.")
        viewdef,other_cols=view_definition(actor,t,v)
        annotations_cols+= [c for c in other_cols if c.pk not in {x.pk for x in annotations_cols}]
    visible=visible_tables(actor,t.team)
    fields,aliases=annotations(annotations_cols,visible)
    q=base.annotate(**fields).filter(condition(personal,aliases,annotations_cols))
    ordering=[]
    if viewdef is not None:
        predicate=condition(viewdef,aliases,annotations_cols)
        if viewdef.get("datasetTypeId"):predicate &= Q(origin_table_id=uuid_value(viewdef["datasetTypeId"]),origin_kind=TableKind.DATASET)
        if v.mode=="focus":q=q.filter(predicate)
        elif v.mode=="prioritize":
            # An empty Q means all match; Case requires a real predicate.
            if not predicate:predicate=Q(pk__isnull=False)
            q=q.annotate(team_priority=Case(When(predicate,then=Value(0)),default=Value(1),output_field=IntegerField()))
            ordering.append("team_priority")
        ordering+=order(viewdef,aliases)
    ordering+=order(personal,aliases)
    # Preserve accepted Stage 16: ascending permanent number by default.
    return q.order_by(*ordering,"row_number"),cols,modes,eligible,visible,state

def page_args(d):
    page=d.get("page",1);size=d.get("pageSize",50)
    if type(page) is not int or not 1<=page<=1000000 or type(size) is not int or size not in PAGE_SIZES:
        bad("Invalid page or page size.")
    return page,size

def query_page(request,t,d,*,historical=False,archive_scope=None):
    now=timezone.now();page,size=page_args(d)
    key=snapshot_key(request.actor,t.team,now)
    if d.get("snapshotRevision") not in (None,key):conflict("Snapshot changed. Reload before paging.")
    q,cols,modes,eligible,visible,state=query_setup(request.actor,t,d,now,historical=historical,archive_scope=archive_scope)
    total=q.count()
    rows=list(q.select_related("batch")[(page-1)*size:page*size])
    projected=row_dtos(rows,t,cols,visible,admin_metadata=request.actor.role in ADMINS)
    if not historical and archive_scope is None:
        from .stage26_work import work_projection
        work=work_projection(rows,request,now)
        for dto,row in zip(projected,rows):dto["work"]=work.get(row.pk,{})
    return {"tableId":str(t.pk),"schemaRevision":str(t.schema_revision),"columns":[col_dto(c,modes[c.pk],t.team) for c in cols],
      "rows":projected,"page":page,"pageSize":size,"filteredTotal":total,"eligibleTotal":eligible,
      "snapshotRevision":key,"teamRevisions":revision(t.team),"teamView":state,"serverNow":now,"historical":historical}

@endpoint(["POST"],team_scoped=True,read=True)
def query(request,pk,historical=False):
    t=table_for(request.actor,pk)
    d=object_body(request,QUERY_FIELDS)
    return query_page(request,t,d,historical=historical)

@endpoint(["POST"],team_scoped=True,read=True)
def archive_query(request,pk):
    t=table_for(request.actor,pk)
    d=object_body(request,[*QUERY_FIELDS,"archiveScope","allDates","batchId"])
    return query_page(request,t,d,historical=bool_value(d.get("allDates",False)),archive_scope=d.get("archiveScope","archived"))

@endpoint(["GET"],team_scoped=True)
def row_number(request,team_id,number):
    a=request.actor;team=team_for(a,team_id)
    if not 1<=number<=MAX_BIGINT:missing()
    t=table_for(a,uuid_value(request.GET.get("tableId")))
    if t.team_id!=team.pk:missing()
    now=timezone.now()
    r=active_membership_queryset(t,now).filter(row_number=number).first()
    if not r:missing()
    cols,_=columns_for(a,t)
    result=row_dtos([r],t,cols,visible_tables(a,team),admin_metadata=a.role in ADMINS)[0]
    if "pageSize" in request.GET:
        try: size=int(request.GET["pageSize"])
        except ValueError: bad("Invalid page size.")
        if size not in (10,50,100,200): bad("Invalid page size.")
        result["page"]=active_membership_queryset(t,now).filter(row_number__lt=number).count()//size+1
    return result

@endpoint(["GET"],team_scoped=True)
def row_history(request,pk,row_id):
    a=request.actor;t=table_for(a,pk);historical=request.GET.get("historical","false")
    if historical not in ("true","false"):bad("Invalid historical flag.")
    r=permitted_row(a,t,row_id,timezone.now(),all_dates=historical=="true")
    cols,_=columns_for(a,t,request.GET.get("datasetTypeId"))
    allowed={c.pk:c for c in cols};vis=visible_tables(a,t.team)
    destination_visible=any(c.key=="@currentDestination" for c in cols)
    events=[]
    for e in RowHistory.objects.filter(row=r).select_related("column","table").order_by("-at","-pk")[:500]:
        if e.column_id:
            if e.column_id not in allowed:
                if a.role in ADMINS and e.redacted:
                    events.append({"id":str(e.pk),"type":e.type,"at":e.at,"actorName":e.actor_name,"rowNumber":str(r.row_number),
                        "rowVersion":str(e.row_version),"columnId":None,"columnLabel":"Purged column","before":None,"after":None,
                        "fromTable":None,"toTable":None})
                continue
            if e.table_id:
                if e.table_id not in vis:continue
                if modes_for(a,vis[e.table_id],[e.column])[e.column_id]==PermissionMode.HIDDEN:continue
        elif e.table_id and e.table_id not in vis:continue
        events.append({"id":str(e.pk),"type":e.type,"at":e.at,"actorName":e.actor_name,"rowNumber":str(r.row_number),
            "rowVersion":str(e.row_version),"columnId":str(e.column_id) if e.column_id else None,
            "columnLabel":allowed[e.column_id].label if e.column_id else "",
            "before":None if e.redacted else e.before,"after":None if e.redacted else e.after,
            "fromTable":(vis[e.from_table_id].name if e.from_table_id in vis else ("Restricted" if e.from_table_id else None)) if destination_visible else None,
            "toTable":(vis[e.to_table_id].name if e.to_table_id in vis else ("Restricted" if e.to_table_id else None)) if destination_visible else None})
    return {"rowId":str(r.pk),"rowNumber":str(r.row_number),"events":events}

@endpoint(["GET","PUT"],team_scoped=True)
def team_view(request,pk):
    a=request.actor;t=table_for(a,pk);v=TeamView.objects.filter(table=t).first()
    if request.method=="GET":return view_state(a,t,v)
    admin(a)
    d=object_body(request,["active","mode","name","instructions","definition","expectedRevision","operationId"],["active","expectedRevision","operationId"])
    op=op_id(d);cmd="view.publish";r,fp=receipt(a,op,cmd,{"table":str(t.pk),**d},t.team)
    if r:return r.result
    if decimal(d["expectedRevision"])!=(v.revision if v else 0):conflict("Published view changed.")
    active=bool_value(d["active"])
    if active:
        if d.get("mode") not in ("prioritize","focus"):bad("Invalid view mode.")
        body=d.get("definition",{})
        if not isinstance(body,dict) or set(body)-{"search","filters","sort","datasetTypeId"}:bad("Invalid view definition.")
        cols,_=columns_for(a,t,body.get("datasetTypeId"));definition=spec(body,cols)
        if body.get("datasetTypeId"):definition["datasetTypeId"]=str(uuid_value(body["datasetTypeId"]))
        definition["dependencies"]=view_dependencies(definition,cols,a,t)
        name=str_value(d.get("name",""),120,"name",allow_empty=True)
        instructions=str_value(d.get("instructions",""),1000,"instructions",allow_empty=True)
    else:definition={};name="";instructions=""
    if not v:v=TeamView(team=t.team,table=t)
    v.revision+=1;v.active=active;v.mode=d["mode"] if active else "";v.name=name;v.instructions=instructions
    v.definition=definition;v.published_by=a;v.published_at=timezone.now();v.save()
    audit(a,cmd if active else "view.clear","table",t.pk,branch_id=t.team.branch_id,team_id=t.team_id,op=op,
          details={"revision":str(v.revision),"active":active})
    return finish(a,op,cmd,fp,t.team,{"revision":str(v.revision),"active":active},table=t,stream=Stream.VIEWS)

@endpoint(["GET"],team_scoped=True)
def view_audit(request,pk):
    a=request.actor;admin(a);t=table_for(a,pk)
    return [{"at":e.at,"actorName":e.actor_name,"type":e.type,"revision":e.details.get("revision")} for e in
        AuditEvent.objects.filter(team=t.team,target_id=t.pk,type__in=["view.publish","view.clear"]).order_by("-at")[:200]]
