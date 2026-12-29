"""Called by rehearse.py only against disposable databases, never the normal app DB."""
import json
import os
import sys
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
import django
django.setup()

from django.apps import apps
from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, transaction
from django.db.migrations.recorder import MigrationRecorder
from operations.foundation import record_invalidation
from operations.models import (
    AuditEvent, Branch, ColumnPermission, CustomerCell, CustomerRow, DataTable,
    EntrySource, PermissionMode, Stream, TeamRevision, RowHistory, UploadBatch, User,
    Role, Team, TeamView, WorkSession, RowWork, WorkLease, LeaseKind, CommandReceipt,
)
from operations.tests.factories import AT, organization, upload, column

if not settings.DEBUG or not settings.DATABASES["default"]["NAME"].startswith(("stage23_src_", "stage23_dst_")):
    raise SystemExit("Fixture rehearsal requires an explicitly disposable Stage 23 database.")

def seed():
    if User.objects.exists() or Team.objects.exists():
        raise RuntimeError("Synthetic seed requires an empty rehearsal database.")
    with transaction.atomic():
        branch,team,director,agent,admin,dataset,general=organization("Rehearsal")
        _,team2,director2,_,_,dataset2,_=organization("Other")
        batch,rows=upload(dataset,director,count=3)
        _,(direct,)=upload(general,director)
        upload(dataset2,director2)
        phone=column(team)
        history=RowHistory.objects.create(team=team,row=rows[0],actor=agent,actor_name=agent.display_name,type="upload",row_version=1,operation_id=uuid4(),table=dataset)
        CustomerCell.objects.create(team=team,row=rows[0],column=phone,value="000123")
        CustomerCell.objects.create(team=team,row=rows[1],column=phone,value="000123")
        CustomerRow.objects.filter(pk=rows[0].pk).update(general_table=general,general_entered_at=AT,general_entry_source=EntrySource.TRANSFER,version=2)
        CustomerRow.objects.filter(pk=rows[1].pk).update(dataset_excluded_at=AT,dataset_excluded_by=admin)
        CustomerRow.objects.filter(pk=direct.pk).update(
            general_table=None,general_entered_at=None,general_entry_source="",trash_previous_table=general,
            trash_previous_entered_at=AT,trash_previous_entry_source=EntrySource.CREATED,trash_at=AT,trash_by=agent,
        )
        ColumnPermission.objects.create(team=team,table=dataset,column=phone,agent=agent,mode=PermissionMode.EDIT)
        TeamView.objects.create(team=team,table=dataset,active=True,mode="prioritize",revision=1,published_by=admin,published_at=AT,name="Synthetic")
        AuditEvent.objects.create(actor=director,team=team,branch=branch,type="synthetic",target_type="team",target_id=team.pk,operation_id=uuid4())
        op=uuid4()
        CommandReceipt.objects.create(actor=director,team=team,operation_id=op,command="synthetic",fingerprint=sha256(b"synthetic").hexdigest(),result={"count":3})
        record_invalidation(stream=Stream.ROWS,team_id=team.pk,operation_id=op)
    print("Synthetic fixture created: 2 teams, 5 rows, 3 upload batches; every account has an unusable password.")

def summary():
    assert ("operations","0002_postgresql_invariants") in MigrationRecorder(connection).applied_migrations()
    assert Team.objects.count()==2 and CustomerRow.objects.count()==5 and UploadBatch.objects.count()==3
    assert CustomerCell.objects.filter(value="000123").count()==2
    assert CustomerRow.objects.filter(trash_at__isnull=False).count()==1
    assert Team.objects.filter(row_high_water=4).count()==1
    assert User.objects.count()==6 and all(not u.has_usable_password() for u in User.objects.all())
    all_data={}
    for model in apps.get_app_config("operations").get_models():
        all_data[model._meta.label_lower]=list(model.objects.order_by("pk").values())
    data=json.dumps(all_data,sort_keys=True,cls=DjangoJSONEncoder,ensure_ascii=False,separators=(",",":")).encode()
    print(json.dumps({"counts":{name:len(items) for name,items in all_data.items()},"sha256":sha256(data).hexdigest()},sort_keys=True))

if __name__=="__main__":
    if sys.argv[1:]==["seed"]:
        seed()
    elif sys.argv[1:]==["summary"]:
        summary()
    else:
        raise SystemExit("Use seed or summary.")
