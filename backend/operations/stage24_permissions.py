"""Permission management and authorized catalog, no customer data or table writes."""
from uuid import uuid4

from .access import ADMINS,bucket_columns,modes_for,table_visible,teams_for
from .foundation import record_invalidation
from .models import ColumnPermission, DataTable, PermissionMode, Role, Stream, TeamRevision, User
from .stage24_auth import audit
from .stage24_http import endpoint,object_body,uuid_value,bad,conflict,forbidden,missing
from .stage24_org import lookup, replay_receipt, save_receipt


def col_dto(c,mode=None):
    result={"id":str(c.pk),"key":c.key,"label":c.label,"type":c.value_type,
            "ownerTableId":str(c.owner_table_id) if c.owner_table_id else None,
            "readOnly":c.read_only or c.computed,"computed":c.computed}
    if mode is not None:
        result["mode"]=mode
    return result


def table_dto(t,columns,modes=None):
    return {"id":str(t.pk),"teamId":str(t.team_id),"name":t.name,"kind":t.kind,
            "schemaRevision":str(t.schema_revision),
            "columns":[col_dto(c,modes[c.pk] if modes is not None else None)
                       for c in columns if modes is None or modes[c.pk]!=PermissionMode.HIDDEN]}


def access_revision(team):
    return TeamRevision.objects.filter(team=team).values_list("access",flat=True).first() or 0


def snapshot(team):
    tables=[]
    for table in DataTable.objects.filter(team=team,deleted_at=None).order_by("name","pk"):
        tables.append(table_dto(table,list(bucket_columns(table))))
    agents=User.objects.filter(team=team,role=Role.AGENT,deleted_at=None,is_active=True).order_by("display_name","pk")
    active_agents=set(agents.values_list("pk",flat=True))
    active_pairs={(t["id"],c["id"]) for t in tables for c in t["columns"]}
    settings=[{"tableId":str(p.table_id),"columnId":str(p.column_id),
               "agentId":str(p.agent_id) if p.agent_id else None,"mode":p.mode}
              for p in ColumnPermission.objects.filter(team=team).order_by("table_id","column_id","agent_id")
              if (str(p.table_id),str(p.column_id)) in active_pairs and (p.agent_id is None or p.agent_id in active_agents)]
    return {"teamId":str(team.pk),"revision":str(access_revision(team)),"tables":tables,
            "agents":[{"id":str(u.pk),"name":u.display_name,"username":u.username} for u in agents],
            "settings":settings}


@endpoint(["GET"])
def tables(request,team_id):
    team=lookup(teams_for(request.actor),team_id)
    result=[]
    for table in DataTable.objects.filter(team=team,deleted_at=None).order_by("name","pk"):
        cols=list(bucket_columns(table))
        modes=modes_for(request.actor,table,cols)
        if table_visible(request.actor,cols,modes):
            result.append(table_dto(table,cols,modes))
    return result


@endpoint(["GET","PUT"])
def permissions(request,team_id):
    a=request.actor
    if a.role not in ADMINS:
        forbidden()
    team=lookup(teams_for(a),team_id)
    if request.method=="GET":
        return snapshot(team)
    d=object_body(request,["action","tableId","agentId","entries","expectedRevision","confirmedReplaced","operationId"],
                  ["action","tableId","expectedRevision"])
    table=lookup(DataTable.objects.filter(team=team,deleted_at=None),uuid_value(d["tableId"]))
    op=uuid_value(d["operationId"]) if "operationId" in d else uuid4()
    receipt,fp=replay_receipt(a,op,"permissions.update",{"team":str(team.pk),**{k:v for k,v in d.items() if k!="operationId"}})
    if receipt:
        return snapshot(team)
    if d["expectedRevision"]!=str(access_revision(team)):
        conflict("Permissions changed. Reload and confirm again.")
    action=d["action"]
    if action not in ("default","agent","resetAgent","applyAll"):
        bad("Invalid permission action.")
    agents=User.objects.filter(team=team,role=Role.AGENT,deleted_at=None,is_active=True)
    agent=None
    if action in ("agent","resetAgent"):
        agent=lookup(agents,uuid_value(d.get("agentId")))
    elif d.get("agentId") is not None:
        bad("Unexpected agent ID.")
    if action=="resetAgent":
        if "entries" in d or "confirmedReplaced" in d:
            bad("Unexpected fields.")
        ColumnPermission.objects.filter(team=team,table=table,agent=agent,column__state="active").delete()
        count=0
    else:
        entries=d.get("entries")
        if not isinstance(entries,dict) or not entries or len(entries)>500:
            bad("Provide a valid permission map.")
        cols={str(c.pk):c for c in bucket_columns(table)}
        for k,mode in entries.items():
            c=cols.get(k)
            if not c or not isinstance(mode,str) or mode not in PermissionMode.values:
                bad("Invalid column or permission mode.")
            if (c.read_only or c.computed) and mode==PermissionMode.EDIT:
                bad("System/read-only columns cannot be editable.")
        if action=="applyAll":
            ids=list(agents.values_list("pk",flat=True))
            count=sum(p.mode!=entries[str(p.column_id)] for p in ColumnPermission.objects.filter(
                team=team,table=table,agent_id__in=ids,column_id__in=entries))
            if type(d.get("confirmedReplaced")) is not int or d["confirmedReplaced"]!=count:
                conflict(f"This replaces {count} individual setting(s). Confirm that count after reviewing the current revision.")
            targets=ids
        else:
            if "confirmedReplaced" in d:
                bad("Unexpected confirmation.")
            count=0
            targets=[agent.pk if agent else None]
        for aid in targets:
            for cid,mode in entries.items():
                ColumnPermission.objects.update_or_create(team=team,table=table,column_id=cid,agent_id=aid,defaults={"mode":mode})
    audit(a,"permissions.update","table",table.pk,branch_id=team.branch_id,team_id=team.pk,
          details={"action":action,"replaced":count},op=op)
    from django.utils import timezone
    from .stage26_work import reconcile_team_work
    reconcile_team_work(team.pk,timezone.now())
    record_invalidation(stream=Stream.ACCESS,team_id=team.pk,operation_id=op)
    save_receipt(a,op,"permissions.update",fp,team.pk)
    return snapshot(team)
