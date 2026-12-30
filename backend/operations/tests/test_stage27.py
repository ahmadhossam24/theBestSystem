"""Synthetic migration and integration API regressions."""
from datetime import timedelta
import base64,copy,io
from uuid import uuid4
from django.test import TestCase,override_settings
from django.db import IntegrityError
from django.utils import timezone
from openpyxl import Workbook
from operations.models import *
from operations.stage27_migration import reconcile
from operations.stage25_schema import ensure_fixed
from .test_stage24 import send
from . import test_stage25 as prior

class MigrationTests(TestCase):
    def setUp(self):
        self.branch=Branch.objects.create(name="Migration Branch")
        self.team=Team.objects.create(name="Migration Team",branch=self.branch)
        self.other=Team.objects.create(name="Other",branch=self.branch)
        self.director=User.objects.create_user(username="migration-director",display_name="Migration director",role=Role.DIRECTOR)
        self.ds=DataTable.objects.create(team=self.team,kind=TableKind.DATASET,name="Dataset")
        self.gen=DataTable.objects.create(team=self.team,kind=TableKind.GENERAL,name="General")
        self.foreign=DataTable.objects.create(team=self.other,kind=TableKind.GENERAL,name="Foreign")
        ensure_fixed(self.team);self.phone=ColumnDefinition.objects.get(team=self.team,key="contactPhone")
        now=timezone.now().isoformat();old=(timezone.now()-timedelta(days=150)).isoformat()
        self.manifest={"format":"operations-reviewed-v1","operationId":str(uuid4()),"teamId":str(self.team.pk),"directorId":str(self.director.pk),"batches":[{"sourceKey":"batch","originTableId":str(self.ds.pk),"uploadedAt":now,"uploaderId":str(self.director.pk),"rows":[
            {"sourceKey":"one","rowNumber":"344","values":{str(self.phone.pk):"00123"},"general":{"tableId":str(self.gen.pk),"enteredAt":now}},
            {"sourceKey":"two","values":{str(self.phone.pk):"00123"},"createdAt":old,"trash":{"previousTableId":str(self.gen.pk),"at":now,"actorId":str(self.director.pk)}},
            {"sourceKey":"three","values":{str(self.phone.pk):"00000"},"createdAt":None}
        ]}]}
    def test_dry_run_replay_and_reconcile(self):
        dry=reconcile(self.manifest);self.assertEqual(dry["sourceChecksum"],dry["targetChecksum"])
        self.assertEqual(CustomerRow.objects.count(),0)
        self.team.refresh_from_db();self.assertEqual(self.team.row_high_water,0)
        result=reconcile(self.manifest,apply=True);self.assertEqual(result["sourceChecksum"],dry["sourceChecksum"])
        self.assertEqual(result["rowCount"],3);self.assertEqual(result["generalCount"],1);self.assertEqual(result["trashCount"],1)
        self.assertEqual(result["duplicatePhoneValues"],1);self.assertEqual(result["warnings"]["unknownUploadDates"],1)
        self.assertEqual(CustomerCell.objects.filter(value="00123").count(),2)
        self.assertEqual(list(CustomerRow.objects.order_by("row_number").values_list("row_number",flat=True)),[344,345,346])
        self.assertTrue(reconcile(self.manifest,apply=True)["replayed"]);self.assertEqual(CustomerRow.objects.count(),3)
        changed=copy.deepcopy(self.manifest);changed["batches"][0]["rows"][0]["values"][str(self.phone.pk)]="999"
        with self.assertRaises(ValueError):reconcile(changed,apply=True)
        self.assertEqual(CustomerRow.objects.count(),3)
    def test_invalid_timestamp_and_phone_numeric_rejected(self):
        for key,value in [("createdAt","2026-12-01T12:30:00"),("values",{str(self.phone.pk):123})]:
            bad=copy.deepcopy(self.manifest);bad["batches"][0]["rows"][2][key]=value
            with self.assertRaises(ValueError):reconcile(bad,apply=True)
            self.assertFalse(CustomerRow.objects.exists());self.assertFalse(UploadBatch.objects.exists())
    def test_same_row_uuid_twice_rolls_back_all_written_objects(self):
        bad=copy.deepcopy(self.manifest); row_id=str(uuid4())
        bad["batches"][0]["rows"][0]["rowId"]=row_id
        bad["batches"][0]["rows"][1]["rowId"]=row_id
        with self.assertRaises(IntegrityError):reconcile(bad,apply=True)
        self.assertFalse(CustomerRow.objects.exists());self.assertFalse(UploadBatch.objects.exists())
        self.assertFalse(RowHistory.objects.exists());self.team.refresh_from_db()
        self.assertEqual(self.team.row_high_water,0)
    def test_overlapping_source_key_with_new_id_fails(self):
        reconcile(self.manifest,apply=True)
        bad=copy.deepcopy(self.manifest);bad["operationId"]=str(uuid4())
        bad["batches"][0]["rows"][0]["rowNumber"]="347"
        with self.assertRaises(ValueError):reconcile(bad,apply=True)
        self.assertEqual(CustomerRow.objects.count(),3)
    def test_cross_team_destination_rejected(self):
        bad=copy.deepcopy(self.manifest);bad["batches"][0]["rows"][0]["general"]["tableId"]=str(self.foreign.pk)
        with self.assertRaises(ValueError):reconcile(bad,apply=True)
        self.assertFalse(CustomerRow.objects.exists())
    def test_number_collision_and_atomic_failure(self):
        reconcile(self.manifest,apply=True)
        bad=copy.deepcopy(self.manifest);bad["operationId"]=str(uuid4())
        with self.assertRaises(ValueError):reconcile(bad,apply=True)
        self.assertEqual(CustomerRow.objects.count(),3)

@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class IntegrationAPITests(TestCase):
    setUp=prior.Stage25Tests.setUp
    client_for=prior.Stage25Tests.client_for
    check=prior.Stage25Tests.check
    create_table=prior.Stage25Tests.create_table
    path=prior.Stage25Tests.path
    schema_rev=prior.Stage25Tests.schema_rev
    col=prior.Stage25Tests.col
    import_data=prior.Stage25Tests.import_data
    query=prior.Stage25Tests.query
    rows=prior.Stage25Tests.rows
    preview_commit=prior.Stage25Tests.preview_commit
    def test_workbook_headers_admin_only_and_duplicate_ignored(self):
        wb=Workbook();ws=wb.active;ws.append(["Name","Phone","Duplicate","Duplicate"]);ws.append(["Synthetic","001",1,2])
        out=io.BytesIO();wb.save(out);body={"workbookBase64":base64.b64encode(out.getvalue()).decode("ascii")}
        result=self.check(send(self.cd,"post",self.path(self.ds,"imports/headers/"),body))
        self.assertEqual(result["headers"],["Name","Phone"]);self.assertEqual(result["ignoredHeaderCount"],2)
        self.assertEqual(send(self.ca,"post",self.path(self.ds,"imports/headers/"),body).status_code,403)
    def test_number_lookup_page_is_active_scoped(self):
        self.import_data(rows=[{"name":f"Synthetic {i}"} for i in range(15)])
        row=self.rows()[-1]
        route=f"teams/{self.t.pk}/rows/by-number/{row.row_number}/?tableId={self.ds.pk}&pageSize=10"
        value=self.check(send(self.ca,"get",route))
        self.assertEqual(value["page"],2);self.assertEqual(value["id"],str(row.pk))
