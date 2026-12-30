"""Create synthetic org/manifest on an EMPTY disposable database (DEBUG only)."""
import json,sys
from pathlib import Path
from datetime import timedelta
from uuid import uuid4
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from operations.models import *
from operations.stage25_schema import ensure_fixed

def seed(path):
    if not settings.DEBUG or User.objects.exists() or Team.objects.exists():
        raise RuntimeError("Only use on an empty disposable DEBUG database.")
    now=timezone.now();recent=now.isoformat();old=(now-timedelta(days=125)).isoformat()
    with transaction.atomic():
        branch=Branch.objects.create(name="Synthetic Branch")
        team=Team.objects.create(branch=branch,name="Alpha Team")
        other=Team.objects.create(branch=branch,name="Beta Team")
        common="Stage27-Synthetic!927"
        director=User.objects.create_user(username="director27",display_name="Director Test",role=Role.DIRECTOR,password=common)
        admin=User.objects.create_user(username="admin27",display_name="Team Admin Test",role=Role.TEAM_ADMIN,team=team,branch=branch,password=common)
        a=User.objects.create_user(username="agent27a",display_name="Agent A",role=Role.AGENT,team=team,branch=branch,password=common)
        b=User.objects.create_user(username="agent27b",display_name="Agent B",role=Role.AGENT,team=team,branch=branch,password=common)
        branch_admin=User.objects.create_user(username="branch27",display_name="Branch Admin Test",role=Role.BRANCH_ADMIN,branch=branch,password=common)
        super_agent=User.objects.create_user(username="super27",display_name="Super Agent Test",role=Role.SUPER_AGENT,team=team,branch=branch,password=common)
        ensure_fixed(team);ensure_fixed(other)
        ds=DataTable.objects.create(team=team,kind=TableKind.DATASET,name="Daily Leads")
        gen=DataTable.objects.create(team=team,kind=TableKind.GENERAL,name="Accepted Customers")
        ds2=DataTable.objects.create(team=other,kind=TableKind.DATASET,name="Beta Leads")
        cols={c.key:str(c.pk) for c in ColumnDefinition.objects.filter(team=team)}
        for table in [ds,gen]:
            for label in ["agentNotes","feedback","agent"]:
                ColumnPermission.objects.create(team=team,table=table,column_id=cols[label],mode=PermissionMode.EDIT)
        aid=str(admin.pk)
        def row(k,name,phone,**more):
            return {"sourceKey":k,"values":{cols["name"]:name,cols["contactPhone"]:phone},**more}
        manifest={"format":"operations-reviewed-v1","operationId":str(uuid4()),"teamId":str(team.pk),"directorId":str(director.pk),"batches":[
            {"sourceKey":"recent","originTableId":str(ds.pk),"filename":"synthetic-current.xlsx","uploadedAt":recent,"uploaderId":aid,"rows":[
                row("r1","Synthetic One","0012345",rowNumber="344",history=[{"sourceKey":"verified-1","type":"edit","at":recent,"actorId":aid,"tableId":str(ds.pk),"columnId":cols["name"],"before":"First","after":"Synthetic One"}]),
                row("r2","Synthetic Two","0012345",rowNumber="345"),
                row("r3","Synthetic Three","0099999",general={"tableId":str(gen.pk),"enteredAt":recent}),
                row("r4","Synthetic Trash","000777",trash={"previousTableId":str(gen.pk),"previousEnteredAt":recent,"at":recent,"actorId":aid}),
                row("r5","Synthetic Excluded","000888",excludedAt=recent,excludedById=aid),
                *[row(f"extra-{i}",f"Synthetic Lead {i:02}","00"+str(6000+i)) for i in range(1,15)]
            ]},
            {"sourceKey":"old","originTableId":str(ds.pk),"filename":"synthetic-old.xlsx","uploadedAt":old,"uploaderId":aid,"rows":[row("older","Synthetic Older","000001",general={"tableId":str(gen.pk),"enteredAt":recent})]},
            {"sourceKey":"unknown","originTableId":str(ds.pk),"filename":"synthetic-unknown.xlsx","uploadedAt":None,"rows":[row("unknown","Synthetic Unknown Date","000002",general={"tableId":str(gen.pk),"enteredAt":None})]},
            {"sourceKey":"archived","originTableId":str(ds.pk),"filename":"synthetic-archived.xlsx","uploadedAt":recent,"uploaderId":aid,"archivedAt":recent,"archivedById":aid,"rows":[row("archived","Synthetic Archived Batch","000003",general={"tableId":str(gen.pk),"enteredAt":recent})]}
        ]}
    Path(path).write_text(json.dumps(manifest,indent=2),encoding="utf-8")
    print(json.dumps({"team":str(team.pk),"dataset":str(ds.pk),"general":str(gen.pk),"otherTeam":str(other.pk),"otherDataset":str(ds2.pk),"columns":cols}))
if __name__=="__main__":
    seed(sys.argv[1])
