"""A new audited mutation; never rewrites history or trusts a browser old value."""
from .stage25_common import *
from .stage24_http import endpoint,object_body
from .stage25_lifecycle import live_edit
from .access import modes_for

@endpoint(["POST"],team_scoped=True)
def undo(request,pk,row_id):
    a=request.actor;t=table_for(a,pk);now=timezone.now()
    d=object_body(request,["historyId","expectedVersion","expectedSchemaRevision","editToken","reservationToken","operationId","datasetTypeId"],
        ["historyId","expectedVersion","expectedSchemaRevision","editToken","operationId"])
    row=permitted_row(a,t,row_id,now)
    h=lookup(RowHistory.objects.filter(row=row,actor=a,type="edit",redacted=False),uuid_value(d["historyId"]))
    cols,modes=columns_for(a,t,d.get("datasetTypeId"));c=column_ref(cols,str(h.column_id))
    if modes[c.pk]!=PermissionMode.EDIT:forbidden()
    vis=visible_tables(a,t.team)
    if not h.table_id or h.table_id not in vis or modes_for(a,vis[h.table_id],[c])[c.pk]==PermissionMode.HIDDEN:missing()
    if c.owner_table_id and c.owner_table_id not in {t.pk,row.dataset_table_id}:missing()
    op=op_id(d);cmd="row.undo";intent={"table":str(t.pk),"row":str(row.pk),**{k:v for k,v in d.items() if k not in ("editToken","reservationToken","operationId")}}
    rec,fp=receipt(a,op,cmd,intent,t.team)
    if rec:return rec.result
    schema_check(t,d);version_check(row,d["expectedVersion"]);live_edit(request,row,d,now)
    cell=CustomerCell.objects.filter(row=row,column=c).first()
    if not cell or cell.last_mutation_id!=h.pk or cell.value!=h.after:
        conflict("That cell has changed since your edit. Undo is unsafe.")
    value=value_for(c,h.before or "",t.team)
    bump(row);write_cell(a,row,c,value,op,t,"undo",metadata={"undoOf":str(h.pk)})
    audit(a,"row.undo","row",row.pk,team_id=t.team_id,branch_id=t.team.branch_id,op=op)
    return finish(a,op,cmd,fp,t.team,{"rowId":str(row.pk),"version":str(row.version),"changed":True},table=t)
