import base64,io,uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from datetime import timedelta
from django.test import Client,TestCase,TransactionTestCase,override_settings
from django.db import connections
from django.utils import timezone
from openpyxl import Workbook,load_workbook
from operations.models import *
from operations.clock import cairo_window
from operations.stage24_auth import digest
from operations.stage25_common import revision
from .test_stage24 import alive,send,PW
from .factories import upload

def op():return str(uuid.uuid4())

@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class Stage25Tests(TestCase):
    def setUp(self):
        OrganizationState.objects.get_or_create(pk=1)
        self.b=Branch.objects.create(name="Test branch")
        self.t=Team.objects.create(name="Test team",branch=self.b)
        self.other=Team.objects.create(name="Other team",branch=self.b)
        self.d=User.objects.create_user(username="director",role=Role.DIRECTOR,password=PW)
        self.ta=User.objects.create_user(username="team-admin",role=Role.TEAM_ADMIN,team=self.t,branch=self.b,password=PW)
        self.ag=User.objects.create_user(username="agent-one",role=Role.AGENT,team=self.t,branch=self.b,password=PW)
        self.ag2=User.objects.create_user(username="agent-two",role=Role.AGENT,team=self.t,branch=self.b,password=PW)
        self.cd=self.client_for(self.d);self.ca=self.client_for(self.ag);self.ct=self.client_for(self.ta)
        self.ds=self.create_table(self.t,"Leads","dataset")
        self.gen=self.create_table(self.t,"Accepted","general")
        self.gen2=self.create_table(self.t,"Follow-up","general")
        self.foreign=self.create_table(self.other,"Foreign","dataset")
    def client_for(self,u):
        c=Client(enforce_csrf_checks=True);alive(c,u);return c
    def check(self,r,status=200):
        self.assertEqual(r.status_code,status,r.content[:1500])
        self.assertEqual(r.json()["ok"],status<300,r.content[:1500])
        return r.json().get("value")
    def create_table(self,team,name,kind):
        result=self.check(send(self.cd,"post",f"teams/{team.pk}/tables/",{
            "name":name,"kind":kind,"expectedRevision":revision(team)["schema"],"operationId":op()}),201)
        return DataTable.objects.get(pk=result["tableId"])
    def path(self,t,p):return f"tables/{t.pk}/{p}"
    def schema_rev(self,t):
        t.refresh_from_db();return str(t.schema_revision)
    def col(self,key,t=None):
        t=t or self.ds
        return ColumnDefinition.objects.get(team=t.team,key=key,owner_table=None)
    def import_data(self,t=None,rows=None,client=None,*,commit=True,extra=None):
        t=t or self.ds;client=client or self.cd
        d={"filename":"fixture.xlsx","expectedSchemaRevision":self.schema_rev(t)}
        if extra:d.update(extra)
        else:d["rows"]=rows or [{"name":"Alice","contactPhone":"00123","feedback":"Accept"},{"name":"Bob","contactPhone":"00456"}]
        p=self.check(send(client,"post",self.path(t,"imports/preview/"),d))
        if not commit:return d,p
        d.update(operationId=op(),previewToken=p["previewToken"])
        r=self.check(send(client,"post",self.path(t,"imports/"),d),201)
        return r,d
    def query(self,t=None,client=None,d=None,*,historical=False,status=200):
        return self.check(send(client or self.cd,"post",self.path(t or self.ds,"historical/query/" if historical else "query/"),d or {}),status)
    def rows(self,t=None):
        return list(CustomerRow.objects.filter(origin_table=t or self.ds).order_by("row_number"))
    def preview_commit(self,t,route,d,client=None,*,status=200,commit=True):
        c=client or self.cd
        d={**d,"expectedSchemaRevision":self.schema_rev(t)}
        preview=self.check(send(c,"post",self.path(t,route+"/preview/"),d))
        if not commit:return d,preview
        d.update(operationId=op(),previewToken=preview["previewToken"])
        return self.check(send(c,"post",self.path(t,route+"/"),d),status),d
    def transfer(self,row,target=None,source=None,action="transfer",client=None):
        d={"rowIds":[str(row.pk)],"action":action}
        if target:d["targetTableId"]=str(target.pk)
        return self.preview_commit(source or self.ds,"transfers",d,client)
    def schema_command(self,route,team,d,client=None,preview=False,expected=None,status=200):
        c=client or self.cd
        d={**d,"expectedRevision":revision(team)["schema"] if expected is None else expected}
        if not preview:d.setdefault("operationId",op())
        return self.check(send(c,"post" if preview else "patch",route,d),status)
    def test_schema_and_roles(self):
        result=self.check(send(self.ca,"get",self.path(self.ds,"schema/")))
        self.assertIn("contactPhone",{c["key"] for c in result["columns"]})
        self.assertTrue(next(c for c in result["columns"] if c["key"]=="uploadDate")["readOnly"])
        self.check(send(self.ca,"post",f"teams/{self.t.pk}/tables/",{"name":"No","kind":"dataset","expectedRevision":"0","operationId":op()}),403)
        self.check(send(self.ca,"get",self.path(self.foreign,"schema/")),404)
        self.check(send(self.ca,"post",self.path(self.ds,"imports/preview/"),{}),403)
    def test_import_atomic_duplicate_warning_idempotency(self):
        r,d=self.import_data(rows=[{"name":"One","contactPhone":"00123"},{"name":"Two","contactPhone":"00123"}])
        self.assertEqual(r["count"],2)
        self.assertEqual(CustomerRow.objects.filter(team=self.t).count(),2)
        self.assertEqual(self.check(send(self.cd,"post",self.path(self.ds,"imports/"),d)),r)
        self.assertEqual(UploadBatch.objects.filter(team=self.t).count(),1)
        q=self.query()
        self.assertEqual(q["rows"][0]["values"][str(self.col("contactPhone").pk)],"00123")
        self.assertEqual({r["rowNumber"] for r in q["rows"]},{"1","2"})
        _,p=self.import_data(rows=[{"contactPhone":"00123"},{"contactPhone":"00123"}],commit=False)
        self.assertEqual(p["warnings"]["duplicateRowsInFile"],1)
        self.assertEqual(p["warnings"]["rowsMatchingActivePhones"],2)
        self.check(send(self.cd,"post",self.path(self.ds,"imports/"),{**d,"rows":[{"name":"Different"}]}),409)
    def test_preview_stale_scope_and_atomic_invalid_import(self):
        d,p=self.import_data(commit=False)
        self.import_data(rows=[{"name":"Changed"}])
        self.check(send(self.cd,"post",self.path(self.ds,"imports/"),{**d,"operationId":op(),"previewToken":p["previewToken"]}),409)
        count=CustomerRow.objects.count()
        self.check(send(self.cd,"post",self.path(self.ds,"imports/preview/"),{"filename":"bad.xlsx","expectedSchemaRevision":self.schema_rev(self.ds),
            "rows":[{"name":"Good"},{"feedback":"Nonexistent"}]}),400)
        self.assertEqual(CustomerRow.objects.count(),count)
        self.check(send(self.ct,"post",self.path(self.ds,"imports/"),{**d,"operationId":op(),"previewToken":p["previewToken"]}),409)
    def test_import_excel_text_numeric_and_formula(self):
        w=Workbook();ws=w.active;ws.append(["Name","Phone"]);ws.append(["Alice",123]);ws["B2"].number_format="00000"
        buf=io.BytesIO();w.save(buf)
        body={"workbookBase64":base64.b64encode(buf.getvalue()).decode(),"mapping":{"name":"Name","contactPhone":"Phone"}}
        self.import_data(extra=body)
        self.assertEqual(CustomerCell.objects.get(column=self.col("contactPhone")).value,"00123")
        ws["A2"]="=1+1";buf=io.BytesIO();w.save(buf);body["workbookBase64"]=base64.b64encode(buf.getvalue()).decode()
        self.check(send(self.cd,"post",self.path(self.ds,"imports/preview/"),{"filename":"bad.xlsx","expectedSchemaRevision":self.schema_rev(self.ds),**body}),400)
    def test_sql_query_search_filter_sort_paging_lookup(self):
        self.import_data(rows=[{"name":f"Name {i:02}","contactPhone":str(i).zfill(4)} for i in range(23)])
        q=self.query(d={"page":1,"pageSize":10,"sort":[{"cellId":"name","direction":"desc"}]})
        self.assertEqual(q["filteredTotal"],23);self.assertEqual(len(q["rows"]),10)
        self.assertEqual(q["rows"][0]["values"][str(self.col("name").pk)],"Name 22")
        q2=self.query(d={"page":2,"pageSize":10,"sort":[{"cellId":"name","direction":"desc"}],"snapshotRevision":q["snapshotRevision"]})
        self.assertTrue(set(x["id"] for x in q["rows"]).isdisjoint(x["id"] for x in q2["rows"]))
        self.assertEqual(self.query(d={"search":"Name 01"})["filteredTotal"],1)
        self.import_data(rows=[{"name":"Latest"}])
        self.assertEqual(self.query()["rows"][0]["rowNumber"],"1")
        self.assertEqual(self.query(d={"sort":[{"cellId":"@rowNumber","direction":"desc"}]})["rows"][0]["rowNumber"],"24")
        self.assertEqual(self.query(d={"filters":[{"cellId":"contactPhone","op":"exact","values":["0003"]}]})["filteredTotal"],1)
        row=q["rows"][0];lookup_path=f"teams/{self.t.pk}/rows/by-number/{row['rowNumber']}/?tableId={self.ds.pk}"
        self.assertEqual(self.check(send(self.ca,"get",lookup_path))["id"],row["id"])
        self.check(send(self.ca,"get",f"teams/{self.other.pk}/rows/by-number/1/?tableId={self.foreign.pk}"),404)
    def test_hidden_search_filter_sort_history_and_destination(self):
        self.import_data(rows=[{"name":"Visible","contactPhone":"PRIVATE001"}])
        c=self.col("contactPhone")
        ColumnPermission.objects.create(team=self.t,table=self.ds,column=c,mode="hidden")
        q=self.query(client=self.ca,d={"search":"PRIVATE001"})
        self.assertEqual(q["filteredTotal"],0)
        self.assertNotIn(str(c.pk),self.query(client=self.ca)["rows"][0]["values"])
        self.query(client=self.ca,d={"filters":[{"cellId":str(c.pk),"op":"exact","values":["PRIVATE001"]}]},status=400)
        self.query(client=self.ca,d={"sort":[{"cellId":str(c.pk),"direction":"asc"}]},status=400)
        r=self.rows()[0]
        RowHistory.objects.create(team=self.t,row=r,actor=self.d,type="edit",operation_id=uuid.uuid4(),row_version=1,table=self.ds,column=c,before="SECRET",after="PRIVATE001")
        h=self.check(send(self.ca,"get",self.path(self.ds,f"rows/{r.pk}/history/")))
        self.assertNotIn("SECRET",str(h))
        self.transfer(r,self.gen)
        for cc in ColumnDefinition.objects.filter(team=self.t,computed=False,state="active"):
            ColumnPermission.objects.create(team=self.t,table=self.gen,column=cc,mode="hidden")
        result=self.query(client=self.ca)["rows"][0]
        self.assertEqual(result["currentDestination"],{"kind":"restricted","tableId":None})
        self.assertNotIn("Accepted",str(result))
        self.query(self.gen,self.ca,status=404)
    def test_dates_and_direct_general_import(self):
        old=cairo_window(timezone.now())[0]-timedelta(seconds=1)
        _,oldrows=upload(self.ds,self.d,at=old)
        self.import_data()
        self.assertEqual(self.query()["filteredTotal"],2)
        self.assertEqual(self.query(historical=True)["filteredTotal"],3)
        self.query(client=self.ct,historical=True,status=403)
        self.query(client=self.ca,historical=True,status=403)
        self.import_data(self.gen,[{"name":"Direct"}])
        r=self.rows(self.gen)[0]
        self.assertEqual(r.general_table_id,self.gen.pk)
        self.assertEqual(self.query(self.gen)["filteredTotal"],1)
        self.check(send(self.cd,"post",self.path(self.ds,"transfers/preview/"),{"rowIds":[str(oldrows[0].pk)],"action":"transfer","targetTableId":str(self.gen.pk),"expectedSchemaRevision":self.schema_rev(self.ds)}),404)
    def test_transfer_trash_retransfer_same_target_and_restore(self):
        self.import_data();r=self.rows()[0]
        self.transfer(r,self.gen,client=self.ca)
        r.refresh_from_db();original=r.general_entered_at;number=r.row_number
        self.transfer(r,self.gen,client=self.ca)
        r.refresh_from_db();self.assertEqual(r.general_entered_at,original)
        self.assertEqual(self.query()["filteredTotal"],2)
        self.transfer(r,source=self.gen,action="trash",client=self.ca)
        r.refresh_from_db();self.assertIsNotNone(r.trash_at);self.assertIsNone(r.general_table)
        self.assertEqual(self.query(self.gen)["filteredTotal"],0)
        self.assertEqual(self.query()["filteredTotal"],2)
        path=f"teams/{self.t.pk}/trash/"
        self.check(send(self.ca,"post",path+"query/",{}),403)
        self.assertEqual(self.check(send(self.cd,"post",path+"query/",{}))["filteredTotal"],1)
        d={"rowIds":[str(r.pk)]}
        p=self.check(send(self.cd,"post",path+"restore/preview/",d))
        self.check(send(self.cd,"post",path+"restore/",{**d,"operationId":op(),"previewToken":p["previewToken"]}))
        r.refresh_from_db();self.assertEqual(r.general_entered_at,original)
        self.transfer(r,source=self.gen,action="trash",client=self.ca)
        self.transfer(r,self.gen2,client=self.ca)
        r.refresh_from_db();self.assertEqual(r.general_table_id,self.gen2.pk)
        self.assertIsNone(r.trash_at);self.assertGreaterEqual(r.general_entered_at,original);self.assertEqual(r.row_number,number)
    def test_archive_batch_and_row_independent(self):
        result,_=self.import_data();r=self.rows()[0]
        self.transfer(r,self.gen)
        self.preview_commit(self.ds,"archive",{"action":"archiveRows","rowIds":[str(r.pk)]})
        self.preview_commit(self.ds,"archive",{"action":"archiveBatches","batchIds":[result["batchId"]]})
        self.assertEqual(self.query()["filteredTotal"],0);self.assertEqual(self.query(self.gen)["filteredTotal"],1)
        self.preview_commit(self.ds,"archive",{"action":"restoreBatches","batchIds":[result["batchId"]]})
        self.assertEqual(self.query()["filteredTotal"],1)
        self.preview_commit(self.ds,"archive",{"action":"restoreRows","rowIds":[str(r.pk)]})
        self.assertEqual(self.query()["filteredTotal"],2)
        self.assertEqual(self.check(send(self.cd,"get",self.path(self.ds,"batches/")))[0]["initialCount"],2)
    def lease(self,row,client,user,kind="edit",token="synthetic-test-lease-token"):
        session=WorkSession.objects.get(actor=user,session_digest=digest("session",client.session.session_key),revoked_at=None)
        row.lease_generation+=1;row.save()
        work,_=RowWork.objects.get_or_create(row=row,defaults={"actor":user,"session":session})
        return WorkLease.objects.create(work=work,actor=user,kind=kind,token_digest=digest("lease",token),generation=row.lease_generation,
                    expires_at=timezone.now()+timedelta(minutes=5))
    def test_lease_blocks_archive_transfer_bulk_and_schema(self):
        self.import_data();r=self.rows()[0];self.lease(r,self.ca,self.ag)
        for route,d in [("transfers",{"action":"transfer","targetTableId":str(self.gen.pk),"rowIds":[str(r.pk)]}),
                        ("archive",{"action":"archiveRows","rowIds":[str(r.pk)]}),
                        ("bulk",{"cellId":"feedback","value":"No Answer","rowIds":[str(r.pk)]})]:
            body,p=self.preview_commit(self.ds,route,d,commit=False)
            self.assertEqual(p["lockedCount"],1)
            self.check(send(self.cd,"post",self.path(self.ds,route+"/"),{**body,"operationId":op(),"previewToken":p["previewToken"]}),423)
        self.check(send(self.cd,"patch",self.path(self.ds,""),{"name":"Blocked","expectedSchemaRevision":self.schema_rev(self.ds),"operationId":op()}),423)
    def test_guarded_cell_version_history(self):
        self.import_data();r=self.rows()[0]
        c=self.col("agentNotes");ColumnPermission.objects.create(team=self.t,table=self.ds,column=c,agent=self.ag,mode="edit")
        path=self.path(self.ds,f"rows/{r.pk}/cell/")
        d={"cellId":str(c.pk),"value":"called","expectedVersion":str(r.version),"expectedSchemaRevision":self.schema_rev(self.ds),
            "editToken":"synthetic-test-lease-token","operationId":op()}
        self.check(send(self.ca,"patch",path,d),423)
        self.lease(r,self.ca,self.ag)
        self.check(send(self.ca,"patch",path,{**d,"editToken":"wrong"}),423)
        result=self.check(send(self.ca,"patch",path,d))
        self.assertEqual(result["version"],"2")
        self.check(send(self.ca,"patch",path,{**d,"operationId":op(),"value":"stale"}),409)
        self.assertEqual(CustomerCell.objects.get(row=r,column=c).last_mutation.after,"called")
        self.assertNotIn(d["editToken"],str(list(CommandReceipt.objects.values("result","fingerprint"))))
    def test_bulk_choice_and_stale_preview(self):
        self.import_data();rows=self.rows()
        args={"rowIds":[str(r.pk) for r in rows],"cellId":"feedback","value":"Next time"}
        body,p=self.preview_commit(self.ds,"bulk",args,commit=False)
        self.preview_commit(self.ds,"bulk",{**args,"value":"No Answer"})
        self.check(send(self.cd,"post",self.path(self.ds,"bulk/"),{**body,"operationId":op(),"previewToken":p["previewToken"]}),409)
        self.assertEqual(set(CustomerCell.objects.filter(column=self.col("feedback")).values_list("value",flat=True)),{"No Answer"})
    def test_column_restore_purge_tombstone_and_redaction(self):
        route=self.path(self.ds,"columns/")
        result=self.schema_command(route,self.t,{"action":"create","key":"extra","label":"Extra","type":"text"})
        cid=result["columnId"]
        self.import_data(rows=[{"name":"Alice",cid:"private"}])
        r=self.rows()[0];col=ColumnDefinition.objects.get(pk=cid)
        RowHistory.objects.create(team=self.t,row=r,actor=self.d,type="edit",operation_id=uuid.uuid4(),row_version=1,table=self.ds,column=col,before="former",after="private")
        ColumnPermission.objects.create(team=self.t,table=self.ds,column=col,agent=self.ag,mode="hidden")
        self.schema_command(route,self.t,{"action":"delete","columnId":cid})
        self.assertNotIn(cid,self.query()["rows"][0]["values"])
        self.schema_command(route,self.t,{"action":"restore","columnId":cid})
        self.assertEqual(self.query()["rows"][0]["values"][cid],"private")
        self.assertNotIn(cid,self.query(client=self.ca)["rows"][0]["values"])
        self.schema_command(route,self.t,{"action":"delete","columnId":cid})
        payload={"action":"purge","columnId":cid}
        preview=self.schema_command(route+"preview/",self.t,payload,preview=True)
        self.schema_command(route,self.t,{**payload,"previewToken":preview["previewToken"]})
        col.refresh_from_db();self.assertEqual(col.state,"purged")
        self.assertFalse(CustomerCell.objects.filter(column=col).exists())
        h=RowHistory.objects.get(column=col);self.assertTrue(h.redacted);self.assertIsNone(h.before)
        self.schema_command(route,self.t,{"action":"create","key":"extra","label":"Extra","type":"text"},status=409)
    def test_team_view_focus_priority_hidden_predicate(self):
        self.import_data();view_path=self.path(self.ds,"team-view/")
        d={"active":True,"mode":"focus","name":"Priority","definition":{"filters":[{"cellId":"feedback","op":"in","values":["Accept"]}]},"expectedRevision":"0","operationId":op()}
        self.check(send(self.ct,"put",view_path,d))
        self.assertEqual(self.query(client=self.ca,d={"view":"team"})["filteredTotal"],1)
        self.assertEqual(self.query(client=self.ca,d={"view":"personal"})["filteredTotal"],2)
        ColumnPermission.objects.create(team=self.t,table=self.ds,column=self.col("feedback"),agent=self.ag,mode="hidden")
        state=self.check(send(self.ca,"get",view_path));self.assertFalse(state["available"]);self.assertNotIn("definition",state);self.assertNotIn("revision",state)
        self.query(client=self.ca,d={"view":"team"},status=409)
        self.query(client=self.ca,d={"view":"personal"})
        self.check(send(self.ct,"put",view_path,{**d,"expectedRevision":"1","mode":"prioritize","operationId":op()}))
        q=self.query(d={"view":"team"});self.assertEqual(q["filteredTotal"],2)
        self.assertEqual(q["rows"][0]["values"][str(self.col("feedback").pk)],"Accept")
    def test_xlsx_export_text_and_historical_grant(self):
        self.import_data(rows=[{"name":"=2+2","contactPhone":"00123"}])
        file=self.check(send(self.ct,"post",self.path(self.ds,"exports/"),{}))
        wb=load_workbook(io.BytesIO(base64.b64decode(file["base64"])),read_only=True,data_only=False)
        row=list(wb.active.iter_rows())[1];vals=[c.value for c in row]
        self.assertIn("00123",vals);self.assertEqual(next(c for c in row if c.value=="=2+2").data_type,"s")
        wb.close()
        self.check(send(self.ct,"post",self.path(self.ds,"exports/"),{"allDates":True}),403)
        self.check(send(self.ca,"post",self.path(self.ds,"exports/"),{}),403)
        self.ta.historical_view=True;self.ta.historical_export=False;self.ta.save()
        self.check(send(self.ct,"post",self.path(self.ds,"exports/"),{"allDates":True}),403)
        self.ta.historical_export=True;self.ta.save()
        self.check(send(self.ct,"post",self.path(self.ds,"exports/"),{"allDates":True}))
    def test_dataset_custom_projection_owner_bucket(self):
        route=self.path(self.ds,"columns/")
        c=self.schema_command(route,self.t,{"action":"create","key":"sourceInfo","label":"Source info","type":"text"})["columnId"]
        self.import_data(rows=[{"name":"Alice",c:"owner-only"}]);self.transfer(self.rows()[0],self.gen)
        q=self.query(self.gen,d={"datasetTypeId":str(self.ds.pk)})
        self.assertEqual(q["rows"][0]["values"][c],"owner-only")
        ColumnPermission.objects.create(team=self.t,table=self.ds,column_id=c,agent=self.ag,mode="hidden")
        q=self.query(self.gen,self.ca,{"datasetTypeId":str(self.ds.pk)})
        self.assertNotIn(c,q["rows"][0]["values"])
        ColumnPermission.objects.create(team=self.t,table=self.gen,column=self.col("datasetType"),agent=self.ag,mode="hidden")
        self.query(self.gen,self.ca,{"datasetTypeId":str(self.ds.pk)},status=404)
        self.assertIsNone(self.query(self.gen,self.ca)["rows"][0]["originDatasetId"])
    def test_table_delete_blocked_with_retained_records(self):
        self.import_data()
        self.check(send(self.cd,"post",self.path(self.ds,"delete/"),{"expectedSchemaRevision":self.schema_rev(self.ds),"operationId":op()}),409)
        self.check(send(self.cd,"post",self.path(self.gen2,"delete/"),{"expectedSchemaRevision":self.schema_rev(self.gen2),"operationId":op()}))
        self.check(send(self.cd,"get",self.path(self.gen2,"schema/")),404)
        self.check(send(self.cd,"post",self.path(self.gen2,"restore/"),{"expectedSchemaRevision":self.schema_rev(self.gen2),"operationId":op()}))

    def test_recent_archive_query_and_historical_boundary(self):
        self.import_data();r=self.rows()[0]
        self.preview_commit(self.ds,"archive",{"action":"archiveRows","rowIds":[str(r.pk)]})
        path=self.path(self.ds,"archive/query/")
        v=self.check(send(self.ct,"post",path,{"archiveScope":"archived"}))
        self.assertEqual(v["filteredTotal"],1)
        self.assertIsNotNone(v["rows"][0]["datasetExcludedAt"])
        self.check(send(self.ct,"post",path,{"allDates":True}),403)
        file=self.check(send(self.ct,"post",self.path(self.ds,"exports/"),{"archiveScope":"archived"}))
        self.assertEqual(file["count"],1)
        self.preview_commit(self.ds,"archive",{"action":"restoreRows","rowIds":[str(r.pk)]},self.ct)
        self.assertEqual(self.check(send(self.ct,"post",path,{}))["filteredTotal"],0)
    def test_trash_old_previous_date_not_visible_without_grant(self):
        old=cairo_window(timezone.now())[0]-timedelta(seconds=1)
        _,(r,)=upload(self.gen,self.d,at=old)
        # Reviewed fixture: trash recent, previous membership older.
        r.trash_previous_table=self.gen;r.trash_previous_name=self.gen.name
        r.trash_previous_entered_at=r.general_entered_at;r.trash_previous_entry_source=r.general_entry_source
        r.general_table=None;r.general_entered_at=None;r.general_entry_source=""
        r.trash_at=timezone.now();r.trash_by=self.d;r.trash_by_name=self.d.display_name;r.save()
        path=f"teams/{self.t.pk}/trash/"
        self.assertEqual(self.check(send(self.ct,"post",path+"query/",{}))["filteredTotal"],0)
        self.check(send(self.ct,"post",path+"query/",{"allDates":True}),403)
        self.assertEqual(self.check(send(self.cd,"post",path+"query/",{"allDates":True}))["filteredTotal"],1)
        body={"rowIds":[str(r.pk)],"allDates":True}
        token=self.check(send(self.cd,"post",path+"restore/preview/",body))["previewToken"]
        self.check(send(self.cd,"post",path+"restore/",{**body,"previewToken":token,"operationId":op()}))
        r.refresh_from_db();self.assertEqual(r.general_entered_at,old);self.assertEqual(self.query(self.gen)["filteredTotal"],0)
    def test_import_rollback_preserves_counter_and_no_receipt(self):
        from unittest.mock import patch
        from django.db import IntegrityError
        d,p=self.import_data(commit=False)
        before=Team.objects.get(pk=self.t.pk).row_high_water
        op_value=op()
        with patch("operations.stage25_import_export.CustomerCell.objects.bulk_create",side_effect=IntegrityError("synthetic failure")):
            self.check(send(self.cd,"post",self.path(self.ds,"imports/"),{**d,"operationId":op_value,"previewToken":p["previewToken"]}),409)
        self.assertEqual(Team.objects.get(pk=self.t.pk).row_high_water,before)
        self.assertFalse(CustomerRow.objects.filter(team=self.t).exists())
        self.assertFalse(UploadBatch.objects.filter(team=self.t).exists())
        self.assertFalse(CommandReceipt.objects.filter(operation_id=op_value).exists())
    def test_assignment_rename_audited_atomic_and_lock_protected(self):
        self.import_data(rows=[{"name":"Alice","agent":self.ag.username}])
        r=self.rows()[0];c=self.col("agent")
        path=f"users/{self.ag.pk}/"
        l=self.lease(r,self.ca,self.ag)
        self.check(send(self.ct,"patch",path,{"username":"renamed-agent"}),423)
        l.delete()
        self.check(send(self.ct,"patch",path,{"username":"renamed-agent"}))
        self.assertEqual(CustomerCell.objects.get(row=r,column=c).value,"renamed-agent")
        self.assertEqual(RowHistory.objects.get(row=r,type="assignee-rename").after,"renamed-agent")
        r.refresh_from_db();self.assertEqual(r.version,2)
    def test_hidden_upload_date_and_invalid_filter_type(self):
        self.import_data()
        ColumnPermission.objects.create(team=self.t,table=self.ds,column=self.col("uploadDate"),agent=self.ag,mode="hidden")
        q=self.query(client=self.ca)
        self.assertIsNone(q["rows"][0]["membershipAt"])
        self.query(client=self.ca,d={"filters":[{"cellId":"name","op":[],"values":[]}]},status=400)
    def test_trash_search_and_safe_export(self):
        self.import_data(rows=[{"name":"Search Alice","contactPhone":"00123"}])
        r=self.rows()[0];self.transfer(r,self.gen);self.transfer(r,source=self.gen,action="trash")
        path=f"teams/{self.t.pk}/trash/"
        v=self.check(send(self.cd,"post",path+"query/",{"search":"Search Alice"}))
        self.assertEqual(v["filteredTotal"],1)
        self.assertEqual(self.check(send(self.cd,"post",path+"query/",{"search":"XYZ"}))["filteredTotal"],0)
        export=self.check(send(self.cd,"post",path+"exports/",{"search":"Search Alice"}))
        wb=load_workbook(io.BytesIO(base64.b64decode(export["base64"])),read_only=True)
        self.assertIn("00123",list(wb.active.values)[1]);wb.close()

    def test_published_dependency_change_and_hidden_derived_label(self):
        self.import_data()
        view=self.path(self.ds,"team-view/")
        body={"active":True,"mode":"focus","definition":{"filters":[{"cellId":"feedback","op":"exact","values":["Accept"]}]},"expectedRevision":"0","operationId":op()}
        self.check(send(self.cd,"put",view,body))
        self.schema_command(f"teams/{self.t.pk}/shared-columns/",self.t,{"action":"update","columnId":str(self.col("feedback").pk),"options":["Accept","Other"]})
        self.assertFalse(self.check(send(self.ca,"get",view))["available"])
        for c in ColumnDefinition.objects.filter(team=self.t,computed=False,state="active"):
            ColumnPermission.objects.create(team=self.t,table=self.gen,column=c,agent=self.ag,mode="hidden")
        self.check(send(self.cd,"put",view,{**body,"expectedRevision":"1","operationId":op(),"definition":{"filters":[{"cellId":"@currentDestination","op":"exact","values":["Accepted"]}]}}))
        self.assertFalse(self.check(send(self.ca,"get",view))["available"])

class ConcurrentImportTests(TransactionTestCase):
    def test_competing_import_previews_then_repreview(self):
        OrganizationState.objects.get_or_create(pk=1)
        b=Branch.objects.create(name="Branch");t=Team.objects.create(name="Team",branch=b)
        u=User.objects.create_user(username="director",role=Role.DIRECTOR,password=PW)
        c1=Client(enforce_csrf_checks=True);c2=Client(enforce_csrf_checks=True)
        alive(c1,u);alive(c2,u)
        result=send(c1,"post",f"teams/{t.pk}/tables/",{"name":"Leads","kind":"dataset","expectedRevision":"0","operationId":op()}).json()["value"]
        path=f"tables/{result['tableId']}/imports/"
        d={"filename":"demo.xlsx","expectedSchemaRevision":result["schemaRevision"],"rows":[{"name":"A"},{"name":"B"}]}
        previews=[send(c,"post",path+"preview/",d).json()["value"]["previewToken"] for c in (c1,c2)]
        barrier=Barrier(2)
        def worker(i):
            try:
                c=(c1,c2)[i];barrier.wait(timeout=10)
                return send(c,"post",path,{**d,"previewToken":previews[i],"operationId":op()}).status_code
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:outcomes=list(pool.map(worker,[0,1]))
        self.assertEqual(sorted(outcomes),[201,409])
        c=(c1,c2)[outcomes.index(409)]
        p=send(c,"post",path+"preview/",d).json()["value"]["previewToken"]
        self.assertEqual(send(c,"post",path,{**d,"previewToken":p,"operationId":op()}).status_code,201)
        self.assertEqual(list(CustomerRow.objects.filter(team=t).order_by("row_number").values_list("row_number",flat=True)),[1,2,3,4])
