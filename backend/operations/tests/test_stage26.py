"""Real PostgreSQL Stage 26 tests; synthetic accounts/rows only."""
from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier,Event
from unittest.mock import patch
from django.test import TestCase,TransactionTestCase,Client,override_settings
from django.db import connections,transaction
from django.utils import timezone
from operations.models import *
from operations.stage26_locks import global_guard,team_guard
from operations.stage26_outbox import sweep,publish_one
from operations.stage25_common import revision
from . import test_stage25 as prior
from .test_stage24 import alive,send,PW

class Fixture:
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
    transfer=prior.Stage25Tests.transfer
    def work(self,c,row,kind="reservation",action="acquire",table=None,status=201,**extra):
        return self.check(send(c,"post",self.path(table or self.ds,f"rows/{row.pk}/work/{action}/"),{"kind":kind,**extra}),status)
    def release(self,c,row,lease,status=200):
        return self.check(send(c,"post","work/release/",{"rowId":str(row.pk),"kind":lease["kind"],"token":lease["token"]}),status)
    def allow(self,c="agentNotes",agent=None,table=None,mode="edit"):
        return ColumnPermission.objects.create(team=self.t,table=table or self.ds,column=self.col(c),agent=agent or self.ag,mode=mode)
    def edit(self,c,row,lease,value,*,cell="agentNotes",reservation=None,status=200,table=None,version=None,operation=None):
        t=table or self.ds;row.refresh_from_db()
        d={"cellId":cell,"value":value,"expectedVersion":version or str(row.version),"expectedSchemaRevision":self.schema_rev(t),
          "editToken":lease["token"],"operationId":operation or prior.op()}
        if reservation:d["reservationToken"]=reservation["token"]
        return self.check(send(c,"patch",self.path(t,f"rows/{row.pk}/cell/"),d),status)
    def undo(self,c,row,lease,history,*,reservation=None,status=200):
        row.refresh_from_db()
        d={"historyId":history,"expectedVersion":str(row.version),"expectedSchemaRevision":self.schema_rev(self.ds),
           "editToken":lease["token"],"operationId":prior.op()}
        if reservation:d["reservationToken"]=reservation["token"]
        return self.check(send(c,"post",self.path(self.ds,f"rows/{row.pk}/undo/"),d),status)

@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class Stage26Tests(Fixture,TestCase):
    def test_reserve_one_customer_and_duplicate_phone_independent(self):
        self.import_data(rows=[{"name":"One","contactPhone":"001"},{"name":"Two","contactPhone":"001"}])
        first,second=self.rows();cb=self.client_for(self.ag2)
        l=self.work(self.ca,first)
        self.work(self.ca,second,status=423)
        self.work(cb,first,status=423)
        self.work(cb,second)
        self.assertFalse(CustomerCell.objects.filter(column=self.col("agent")).exists())
        self.assertTrue(self.release(self.ca,first,l)["released"])
        self.work(self.ca,first)
    def test_status_and_recovery_fence_same_session_other_login(self):
        self.import_data();row=self.rows()[0];l=self.work(self.ca,row)
        cb=self.client_for(self.ag2);other_login=self.client_for(self.ag)
        q=self.query(client=cb)
        work=q["rows"][0]["work"]["reservation"]
        self.assertEqual(work["ownerName"],self.ag.display_name);self.assertFalse(work["mine"])
        self.assertNotIn("token",work);self.assertNotIn(l["token"],str(q))
        self.work(other_login,row,action="recover",status=423)
        mine=self.check(send(self.ca,"get","work/me/"))["leases"][0]
        self.assertTrue(mine["sameSession"]);self.assertNotIn("token",mine)
        new=self.work(self.ca,row,action="recover",status=200)
        self.assertGreater(int(new["generation"]),int(l["generation"]))
        self.assertNotEqual(new["token"],l["token"])
        self.work(self.ca,row,action="renew",token=l["token"],status=423)
        self.release(self.ca,row,l,status=423)
        self.work(self.ca,row,action="renew",token=new["token"],status=200)
        self.release(self.ca,row,new)
    def test_edit_without_reservation_and_foreign_edit_blocks_reservation(self):
        self.import_data();row=self.rows()[0];self.allow()
        edit=self.work(self.ca,row,"edit")
        cb=self.client_for(self.ag2);self.work(cb,row,status=423)
        self.edit(self.ca,row,edit,"called")
        self.edit(self.ca,row,edit,"stale",version="1",status=409)
        self.release(self.ca,row,edit)
        self.work(cb,row)
    def test_reservation_requires_token_for_edit_and_finish_requires_closed_edit(self):
        self.import_data();row=self.rows()[0];self.allow();r=self.work(self.ca,row)
        self.work(self.ca,row,"edit",status=423)
        e=self.work(self.ca,row,"edit",reservationToken=r["token"])
        self.edit(self.ca,row,e,"blocked",status=423)
        self.edit(self.ca,row,e,"saved",reservation=r)
        self.release(self.ca,row,r,status=423)
        self.release(self.ca,row,e);self.release(self.ca,row,r)
    def test_expiry_sweep_and_stale_write_after_takeover(self):
        self.import_data();row=self.rows()[0];self.allow();self.allow(agent=self.ag2)
        e=self.work(self.ca,row,"edit")
        old=WorkLease.objects.get(work_id=row.pk,kind="edit")
        # Freeze service clock past expiry; don't violate acquiredAt constraint.
        future=old.expires_at+timedelta(seconds=1)
        cb=self.client_for(self.ag2)
        with patch("django.utils.timezone.now",return_value=future):
            self.assertEqual(sweep(),1)
            new=self.work(cb,row,"edit")
            self.edit(self.ca,row,e,"stale",status=423)
            self.edit(cb,row,new,"new")
        self.assertGreater(int(new["generation"]),int(e["generation"]))
    def test_marker_changes_on_expiry_even_without_dispatcher(self):
        from operations.stage26_work import live_marker
        self.import_data();row=self.rows()[0];self.work(self.ca,row)
        lease=WorkLease.objects.get(work_id=row.pk)
        self.assertNotEqual(live_marker(self.ag,self.t,timezone.now()),live_marker(self.ag,self.t,lease.expires_at+timedelta(seconds=1)))
        self.assertTrue(WorkLease.objects.filter(pk=lease.pk).exists())
    def test_same_row_across_dataset_general_and_own_transfer(self):
        self.import_data();row=self.rows()[0];self.allow()
        r=self.work(self.ca,row);cb=self.client_for(self.ag2)
        body={"action":"transfer","targetTableId":str(self.gen.pk),"rowIds":[str(row.pk)],"expectedSchemaRevision":self.schema_rev(self.ds)}
        p=self.check(send(cb,"post",self.path(self.ds,"transfers/preview/"),body))
        self.assertEqual(p["lockedCount"],1)
        body["reservationToken"]=r["token"]
        p=self.check(send(self.ca,"post",self.path(self.ds,"transfers/preview/"),body));self.assertEqual(p["lockedCount"],0)
        self.check(send(self.ca,"post",self.path(self.ds,"transfers/"),{**body,"previewToken":p["previewToken"],"operationId":prior.op()}))
        self.work(cb,row,table=self.gen,status=423)
        self.assertTrue(self.query(self.gen,self.ca)["rows"][0]["work"]["reservation"]["sameSession"])
        self.release(self.ca,row,r)
        self.work(cb,row,table=self.gen)
    def test_archive_blocks_even_own_reservation(self):
        self.import_data();row=self.rows()[0];res=self.work(self.cd,row)
        d,p=self.preview_commit(self.ds,"archive",{"action":"archiveRows","rowIds":[str(row.pk)]},commit=False)
        self.assertEqual(p["lockedCount"],1)
        self.check(send(self.cd,"post",self.path(self.ds,"archive/"),{**d,"previewToken":p["previewToken"],"operationId":prior.op()}),423)
        self.release(self.cd,row,res)
    def test_next_available_skips_locked_and_no_auto_reserve(self):
        self.import_data(rows=[{"name":str(i)} for i in range(5)])
        first,second,third,*_=self.rows();cb=self.client_for(self.ag2)
        l=self.work(self.ca,first);self.work(cb,second);self.release(self.ca,first,l)
        got=self.check(send(self.ca,"post",self.path(self.ds,"next-available/"),{"afterRowId":str(first.pk)}))
        self.assertEqual(got["next"]["id"],str(third.pk));self.assertFalse(WorkLease.objects.filter(work_id=third.pk).exists())
        last=self.rows()[-1]
        self.assertIsNone(self.check(send(self.ca,"post",self.path(self.ds,"next-available/"),{"afterRowId":str(last.pk)}))["next"])
    def test_undo_other_cells_ok_same_cell_changed_back_conflict(self):
        self.import_data();row=self.rows()[0];self.allow();self.allow("name",agent=self.ag2);self.allow(agent=self.ag2)
        e=self.work(self.ca,row,"edit");h=self.edit(self.ca,row,e,"mine")["historyId"];self.release(self.ca,row,e)
        cb=self.client_for(self.ag2);other=self.work(cb,row,"edit");self.edit(cb,row,other,"Other name",cell="name");self.release(cb,row,other)
        e=self.work(self.ca,row,"edit");self.undo(self.ca,row,e,h)
        self.assertEqual(CustomerCell.objects.get(row=row,column=self.col("agentNotes")).value,"")
        self.assertTrue(RowHistory.objects.filter(type="undo",metadata__undoOf=h).exists())
        h2=self.edit(self.ca,row,e,"mine2")["historyId"];self.release(self.ca,row,e)
        other=self.work(cb,row,"edit");self.edit(cb,row,other,"other");self.edit(cb,row,other,"mine2");self.release(cb,row,other)
        e=self.work(self.ca,row,"edit");self.undo(self.ca,row,e,h2,status=409)
    def test_logout_immediately_releases_other_session_stays_denied(self):
        self.import_data();row=self.rows()[0];self.work(self.ca,row)
        cb=self.client_for(self.ag2)
        self.check(send(self.ca,"post","auth/logout/",{}))
        self.assertFalse(WorkLease.objects.filter(work_id=row.pk).exists());self.work(cb,row)
        self.check(send(self.ca,"get","work/me/"),401)
    def test_permission_change_releases_hidden_row_and_snapshot_omits(self):
        self.import_data();row=self.rows()[0];self.allow();self.work(self.ca,row);self.work(self.ca,row,"edit",status=423)
        p=self.check(send(self.cd,"get",f"teams/{self.t.pk}/column-permissions/"))
        ent={str(c.pk):"hidden" for c in ColumnDefinition.objects.filter(team=self.t)}
        self.check(send(self.cd,"put",f"teams/{self.t.pk}/column-permissions/",{"action":"agent","tableId":str(self.ds.pk),"agentId":str(self.ag.pk),"entries":{k:v for k,v in ent.items() if k!=str(self.col("datasetType").pk)},"expectedRevision":p["revision"]}))
        self.assertFalse(WorkLease.objects.filter(work_id=row.pk).exists())
        self.check(send(self.ca,"post",self.path(self.ds,"rows/snapshot/"),{"rowIds":[str(row.pk)]}),404)
    def test_snapshot_strict_membership_and_no_cross_team_leak(self):
        self.import_data();row=self.rows()[0];self.import_data(self.foreign);foreign=self.rows(self.foreign)[0]
        result=self.check(send(self.ca,"post",self.path(self.ds,"rows/snapshot/"),{"rowIds":[str(row.pk),str(foreign.pk)]}))
        self.assertEqual([r["id"] for r in result["rows"]],[str(row.pk)])
        self.check(send(self.ca,"get",f"teams/{self.other.pk}/live-state/"),404)
        self.work(self.ca,foreign,table=self.foreign,status=404)
    def test_director_one_reservation_across_teams(self):
        self.import_data();self.import_data(self.foreign);row=self.rows()[0];other=self.rows(self.foreign)[0]
        l=self.work(self.cd,row);self.work(self.cd,other,table=self.foreign,status=423)
        self.release(self.cd,row,l);self.work(self.cd,other,table=self.foreign)
    def test_team_view_changes_do_not_revoke_existing_work(self):
        self.import_data();row=self.rows()[0];l=self.work(self.ca,row)
        self.check(send(self.cd,"put",self.path(self.ds,"team-view/"),{"active":True,"mode":"focus","definition":{"search":"Bob"},"expectedRevision":"0","operationId":prior.op()}))
        self.assertEqual(self.query(client=self.ca)["filteredTotal"],1)
        self.assertEqual(len(self.check(send(self.ca,"get","work/me/"))["leases"]),1)
        self.work(self.ca,row,action="renew",token=l["token"],status=200)
        self.assertEqual(self.query(client=self.ca,d={"view":"personal"})["filteredTotal"],2)
    def test_receipts_and_outbox_no_raw_token(self):
        self.import_data();row=self.rows()[0];self.allow();e=self.work(self.ca,row,"edit")
        self.edit(self.ca,row,e,"called");self.release(self.ca,row,e)
        self.assertNotIn(e["token"],str(list(CommandReceipt.objects.values())))
        self.assertNotIn(e["token"],str(list(OutboxEvent.objects.values())))
        self.assertNotEqual(WorkLease.objects.count(),1)

@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class Stage26Races(Fixture,TransactionTestCase):
    def race(self,clients,rows):
        barrier=Barrier(2)
        def worker(pair):
            c,row=pair
            try:
                barrier.wait(timeout=8)
                return send(c,"post",self.path(self.ds,f"rows/{row.pk}/work/acquire/"),{"kind":"reservation"}).status_code
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as ex:return list(ex.map(worker,zip(clients,rows)))
    def test_two_accounts_same_row_only_one_wins(self):
        self.import_data();r=self.rows()[0];cb=self.client_for(self.ag2)
        self.assertEqual(sorted(self.race([self.ca,cb],[r,r])),[201,423]);self.assertEqual(WorkLease.objects.count(),1)
    def test_same_actor_independent_logins_different_rows_only_one_wins(self):
        self.import_data();r,s=self.rows();cb=self.client_for(self.ag)
        self.assertEqual(sorted(self.race([self.ca,cb],[r,s])),[201,423]);self.assertEqual(WorkLease.objects.count(),1)
    def test_different_teams_do_not_wait_for_team_write_guard(self):
        entered=Event();release=Event();done=Event()
        def held():
            try:
                with transaction.atomic():
                    global_guard(shared=True);team_guard(self.t.pk);entered.set();release.wait(6)
            finally:connections.close_all()
        def independent():
            try:
                entered.wait(6)
                r=send(self.cd,"post",self.path(self.foreign,"query/"),{})
                if r.status_code==200:done.set()
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as ex:
            a=ex.submit(held);b=ex.submit(independent)
            try:self.assertTrue(done.wait(3),"Unrelated team was blocked")
            finally:release.set()
            a.result();b.result()
    def test_outbox_rollback_not_published_and_failed_send_retried(self):
        from operations.foundation import record_invalidation
        baseline=OutboxEvent.objects.count()
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                record_invalidation(stream=Stream.ROWS,team_id=self.t.pk);raise RuntimeError()
        self.assertEqual(OutboxEvent.objects.count(),baseline)
        OutboxEvent.objects.all().update(published_at=timezone.now())
        with transaction.atomic():ev=record_invalidation(stream=Stream.ROWS,team_id=self.t.pk)
        with patch("operations.stage26_outbox.get_channel_layer",side_effect=ConnectionError):
            self.assertFalse(publish_one())
        ev.refresh_from_db();self.assertIsNone(ev.published_at);self.assertEqual(ev.attempts,1)
        OutboxEvent.objects.filter(pk=ev.pk).update(available_at=timezone.now())
        async def sent(layer,group):return None
        with patch("operations.stage26_outbox.send_group",sent),patch("operations.stage26_outbox.get_channel_layer",return_value=object()):
            self.assertTrue(publish_one())
        ev.refresh_from_db();self.assertIsNotNone(ev.published_at)
