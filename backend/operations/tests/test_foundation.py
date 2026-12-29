from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone as tz
from hashlib import sha256
from threading import Barrier
from uuid import uuid4

from django.db import IntegrityError, connection, connections, transaction
from django.test import Client, SimpleTestCase, TransactionTestCase
from django.utils import timezone

from operations.clock import active_trash, cairo_window, in_window
from operations.foundation import (
    active_membership_queryset, active_trash_queryset, allocate_row_numbers,
    command_fingerprint, historical_capabilities, record_invalidation,
)
from operations.models import (
    AuditEvent, Branch, ColumnDefinition, ColumnPermission, ColumnState,
    CommandReceipt, CustomerCell, CustomerRow, DataTable, EntrySource, LeaseKind,
    Origin, OrganizationState, OutboxEvent, PermissionMode, Provenance, Role,
    RowHistory, RowWork, Stream, TableKind, Team, TeamRevision, TeamView, UploadBatch,
    User, WorkLease, WorkSession,
)
from .factories import AT, column, organization, upload


UTC = tz.utc

def digest(value):
    return sha256(value.encode()).hexdigest()


class CalendarTests(SimpleTestCase):
    def test_year_rollover_cairo_midnight(self):
        before = datetime(2026, 12, 31, 21, 59, 59, tzinfo=UTC)
        after = datetime(2026, 12, 31, 22, 0, 0, tzinfo=UTC)
        self.assertEqual(cairo_window(before), (datetime(2026, 10, 31, 22, tzinfo=UTC), after))
        self.assertEqual(cairo_window(after), (datetime(2026, 11, 30, 22, tzinfo=UTC), datetime(2027, 1, 31, 22, tzinfo=UTC)))
        self.assertFalse(in_window(before - timedelta(days=50), cairo_window(after)))
        self.assertTrue(in_window(cairo_window(after)[0], cairo_window(after)))
        self.assertFalse(in_window(cairo_window(after)[1], cairo_window(after)))

    def test_leap_month_and_summer_offset(self):
        self.assertEqual(cairo_window(datetime(2028, 3, 8, tzinfo=UTC))[0], datetime(2028, 1, 31, 22, tzinfo=UTC))
        self.assertEqual(cairo_window(datetime(2026, 7, 8, tzinfo=UTC))[0], datetime(2026, 5, 31, 21, tzinfo=UTC))

    def test_unknown_and_naive_dates(self):
        window = cairo_window(AT)
        self.assertFalse(in_window(None, window))
        self.assertFalse(active_trash(AT, None, window))
        with self.assertRaises(ValueError):
            cairo_window(datetime(2026, 12, 15))
        with self.assertRaises(ValueError):
            in_window(datetime(2026, 12, 15), window)

    def test_fingerprint_is_canonical_and_content_sensitive(self):
        a = {"type": "edit", "value": "00123", "version": 1}
        b = {"version": 1, "value": "00123", "type": "edit"}
        self.assertEqual(command_fingerprint(a), command_fingerprint(b))
        self.assertNotEqual(command_fingerprint(a), command_fingerprint({**a, "version": 2}))
        self.assertNotEqual(command_fingerprint(a), command_fingerprint({**a, "value": "123"}))


class DatabaseTests(TransactionTestCase):
    def setUp(self):
        self.branch, self.team, self.director, self.agent, self.admin, self.dataset, self.general = organization("A")
        self.branch2, self.team2, self.director2, self.agent2, self.admin2, self.dataset2, self.general2 = organization("B")
        self.batch, (self.row,) = upload(self.dataset, self.director)
        OrganizationState.objects.get_or_create(pk=1)

    def violates(self, call):
        # Nested atomic forces immediate PG composite/check/trigger constraints
        # without leaving the rest of the test's DB connection unusable.
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                call()
                with connection.cursor() as c:
                    c.execute("SET CONSTRAINTS ALL IMMEDIATE")

    def test_team_and_table_name_scope_and_soft_delete(self):
        self.violates(lambda: Branch.objects.create(name="branch a"))
        self.violates(lambda: Team.objects.create(branch=self.branch, name="team a"))
        self.violates(lambda: DataTable.objects.create(team=self.team, name="leads", kind=TableKind.GENERAL))
        Team.objects.create(branch=self.branch2, name="Team A")
        self.violates(lambda: DataTable.objects.filter(pk=self.dataset.pk).update(deleted_at=AT))
        empty=DataTable.objects.create(team=self.team,kind=TableKind.DATASET,name="Empty")
        empty.deleted_at=AT
        empty.save(update_fields=["deleted_at"])
        new=DataTable.objects.create(team=self.team,kind=TableKind.DATASET,name="Empty")
        self.assertNotEqual(new.pk,empty.pk)

    def test_user_placement_username_and_historical_permissions(self):
        self.violates(lambda: User.objects.create_user(username="AGENT-A", role=Role.AGENT, branch=self.branch, team=self.team))
        self.violates(lambda: User.objects.create_user(username="wrong-branch", role=Role.AGENT, branch=self.branch, team=self.team2))
        self.violates(lambda: User.objects.create_user(username="wrong-director", role=Role.DIRECTOR, branch=self.branch))
        self.violates(lambda: User.objects.filter(pk=self.agent.pk).update(historical_view=True))
        self.violates(lambda: User.objects.filter(pk=self.admin.pk).update(historical_export=True))
        self.assertEqual(historical_capabilities(self.director), {"view": True, "export": True})
        self.assertEqual(historical_capabilities(self.admin), {"view": False, "export": False})
        User.objects.filter(pk=self.admin.pk).update(historical_view=True)
        self.admin.refresh_from_db()
        self.assertEqual(historical_capabilities(self.admin), {"view": True, "export": False})
        self.violates(lambda: User.objects.filter(pk=self.admin.pk).update(branch=self.branch2, team=self.team2))
        User.objects.filter(pk=self.admin.pk).update(branch=self.branch2, team=self.team2, historical_view=False, historical_export=False)
        self.admin.refresh_from_db()
        self.assertFalse(self.admin.historical_view)
        self.violates(lambda: User.objects.filter(pk=self.agent.pk).update(deleted_at=AT))
        User.objects.filter(pk=self.agent.pk).update(deleted_at=AT, is_active=False)
        self.violates(lambda: User.objects.create_user(username="agent-a", role=Role.AGENT, branch=self.branch, team=self.team))

    def test_cross_team_batch_and_kind(self):
        args = dict(team=self.team, origin_table=self.dataset2, origin_kind=TableKind.DATASET, initial_count=1, provenance=Provenance.IMPORT, uploaded_at=AT, uploader=self.director)
        self.violates(lambda: UploadBatch.objects.create(**args))
        self.violates(lambda: UploadBatch.objects.create(**{**args, "origin_table":self.general}))
        self.violates(lambda: DataTable.objects.filter(pk=self.dataset.pk).update(kind=TableKind.GENERAL))
        self.violates(lambda: DataTable.objects.filter(pk=self.dataset.pk).update(team=self.team2))

    def test_row_identity_and_sequence(self):
        self.assertEqual(self.row.row_number, 1)
        _, (other,) = upload(self.dataset2, self.director2)
        self.assertEqual(other.row_number, 1)
        with transaction.atomic():
            self.assertEqual(list(allocate_row_numbers(self.team.pk, 2)), [2,3])
            self.violates(lambda: CustomerRow.objects.create(team=self.team, batch=self.batch, origin_table=self.dataset, origin_kind=TableKind.DATASET, row_number=1, created_at=AT))
            self.violates(lambda: CustomerRow.objects.create(team=self.team, batch=self.batch, origin_table=self.dataset, origin_kind=TableKind.DATASET, row_number=100, created_at=AT))
            self.violates(lambda: CustomerRow.objects.create(team=self.team, batch=self.batch, origin_table=self.dataset, origin_kind=TableKind.DATASET, row_number=2, created_at=None))
        self.violates(lambda: CustomerRow.objects.filter(pk=self.row.pk).update(row_number=3))
        self.violates(lambda: CustomerRow.objects.filter(pk=self.row.pk).update(team=self.team2))
        self.violates(lambda: CustomerRow.objects.filter(pk=self.row.pk).update(created_at=AT+timedelta(days=1)))
        self.violates(lambda: Team.objects.filter(pk=self.team.pk).update(row_high_water=0))
        self.violates(lambda: CustomerRow.objects.filter(pk=self.row.pk).delete())
        self.assertEqual(CustomerRow.objects.get(pk=self.row.pk).row_number, 1)

    def test_sequence_needs_transaction_and_rollback(self):
        with self.assertRaises(RuntimeError):
            allocate_row_numbers(self.team.pk, 1)
        with self.assertRaises(ValueError):
            with transaction.atomic():
                allocate_row_numbers(self.team.pk, True)
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                self.assertEqual(list(allocate_row_numbers(self.team.pk, 5)), list(range(2,7)))
                raise RuntimeError("simulated import failure")
        self.team.refresh_from_db()
        self.assertEqual(self.team.row_high_water, 1)
        _,(next_row,) = upload(self.dataset,self.director)
        self.assertEqual(next_row.row_number,2)

    def test_batch_row_scope_and_origin(self):
        other_batch, _ = upload(self.dataset2, self.director2)
        with transaction.atomic():
            (number,) = allocate_row_numbers(self.team.pk, 1)
            base = dict(team=self.team, batch=other_batch, origin_table=self.dataset, origin_kind=TableKind.DATASET, row_number=number, created_at=AT)
            self.violates(lambda: CustomerRow.objects.create(**base))
            self.violates(lambda: CustomerRow.objects.create(**{**base, "batch":self.batch, "origin_table": self.dataset2}))
        self.violates(lambda: CustomerRow.objects.filter(pk=self.row.pk).update(batch=other_batch))
        self.violates(lambda: UploadBatch.objects.filter(pk=self.batch.pk).update(initial_count=100))

    def test_direct_general_import_and_archive_independence(self):
        general_batch,(direct,)=upload(self.general,self.director)
        self.assertIsNone(direct.dataset_table_id)
        self.assertEqual(direct.general_table_id,self.general.pk)
        self.violates(lambda: UploadBatch.objects.filter(pk=general_batch.pk).update(archived_at=AT,archived_by=self.admin))
        self.violates(lambda: CustomerRow.objects.filter(pk=direct.pk).update(dataset_excluded_at=AT,dataset_excluded_by=self.admin))
        CustomerRow.objects.filter(pk=self.row.pk).update(general_table=self.general,general_entered_at=AT,general_entry_source=EntrySource.TRANSFER)
        UploadBatch.objects.filter(pk=self.batch.pk).update(archived_at=AT,archived_by=self.admin)
        self.assertFalse(active_membership_queryset(self.dataset, AT).exists())
        self.assertEqual(active_membership_queryset(self.general, AT).count(),2)
        CustomerRow.objects.filter(pk=self.row.pk).update(dataset_excluded_at=AT,dataset_excluded_by=self.admin)
        UploadBatch.objects.filter(pk=self.batch.pk).update(archived_at=None,archived_by=None)
        self.assertFalse(active_membership_queryset(self.dataset, AT).exists())
        CustomerRow.objects.filter(pk=self.row.pk).update(dataset_excluded_at=None,dataset_excluded_by=None)
        self.assertEqual(active_membership_queryset(self.dataset, AT).count(),1)

    def test_general_destination_and_trash_constraints(self):
        updates = dict(general_entered_at=AT,general_entry_source=EntrySource.TRANSFER)
        self.violates(lambda: CustomerRow.objects.filter(pk=self.row.pk).update(general_table=self.dataset,**updates))
        self.violates(lambda: CustomerRow.objects.filter(pk=self.row.pk).update(general_table=self.general2,**updates))
        CustomerRow.objects.filter(pk=self.row.pk).update(general_table=self.general,**updates)
        trash = dict(trash_previous_table=self.general,trash_previous_entered_at=AT,trash_previous_entry_source=EntrySource.TRANSFER,trash_at=AT,trash_by=self.agent)
        self.violates(lambda: CustomerRow.objects.filter(pk=self.row.pk).update(**trash))
        CustomerRow.objects.filter(pk=self.row.pk).update(general_table=None,general_entered_at=None,general_entry_source="",**trash)
        self.row.refresh_from_db()
        self.assertEqual(self.row.dataset_table_id,self.dataset.pk)
        self.assertEqual(active_membership_queryset(self.dataset, AT).count(),1)
        self.assertEqual(active_trash_queryset(self.team.pk,AT).count(),1)
        self.assertFalse(active_membership_queryset(self.general, AT).exists())
        self.violates(lambda: CustomerRow.objects.filter(pk=self.row.pk).update(trash_previous_table=self.general2))

    def test_cairo_historical_queries_and_unknown_provenance(self):
        old = datetime(2026,10,31,21,59,tzinfo=UTC)
        _,(row,)=upload(self.dataset,self.director,at=old)
        CustomerRow.objects.filter(pk=row.pk).update(general_table=self.general,general_entered_at=AT,general_entry_source=EntrySource.TRANSFER)
        self.assertFalse(active_membership_queryset(self.dataset,AT).filter(pk=row.pk).exists())
        self.assertTrue(active_membership_queryset(self.general,AT).filter(pk=row.pk).exists())
        _,(legacy,)=upload(self.general,self.director,at=None,provenance=Provenance.INFERRED)
        self.assertIsNone(legacy.general_entered_at)
        self.assertFalse(active_membership_queryset(self.general, AT).filter(pk=legacy.pk).exists())
        # An old general membership trashed today is still historical.
        _,(old_general,)=upload(self.general,self.director,at=old)
        CustomerRow.objects.filter(pk=old_general.pk).update(
            general_table=None,general_entered_at=None,general_entry_source="",trash_at=AT,trash_previous_table=self.general,
            trash_previous_entry_source=EntrySource.CREATED,trash_previous_entered_at=old,trash_by=self.agent,
        )
        self.assertFalse(active_trash_queryset(self.team.pk,AT).filter(pk=old_general.pk).exists())

    def test_column_ownership_and_cell_scope(self):
        cell_col=column(self.team)
        other_col=column(self.team2)
        self.violates(lambda: column(self.team,owner=self.dataset2))
        self.violates(lambda: CustomerCell.objects.create(team=self.team,row=self.row,column=other_col,value="001"))
        self.violates(lambda: CustomerCell.objects.create(team=self.team2,row=self.row,column=other_col,value="001"))
        cell=CustomerCell.objects.create(team=self.team,row=self.row,column=cell_col,value="001234")
        self.assertEqual(CustomerCell.objects.get(pk=cell.pk).value,"001234")
        self.violates(lambda: CustomerCell.objects.create(team=self.team,row=self.row,column=cell_col,value="other"))
        _,(second,)=upload(self.dataset,self.director)
        CustomerCell.objects.create(team=self.team,row=second,column=cell_col,value="001234")  # duplicates allowed
        self.assertEqual(CustomerCell.objects.filter(value="001234").count(),2)
        different_dataset=DataTable.objects.create(team=self.team,kind=TableKind.DATASET,name="Other dataset")
        extra=column(self.team,key="priority",label="Priority",owner=different_dataset)
        self.violates(lambda: CustomerCell.objects.create(team=self.team,row=self.row,column=extra,value="urgent"))
        computed=ColumnDefinition.objects.create(team=self.team,key="@currentDestination",label="Current destination",origin=Origin.FIXED,value_type="text",read_only=True,computed=True)
        self.violates(lambda: CustomerCell.objects.create(team=self.team,row=self.row,column=computed,value="forged"))

    def test_column_lifecycle_and_history_stamp(self):
        col=column(self.team)
        col2=column(self.team,key="note",label="Note")
        evt=RowHistory.objects.create(team=self.team,row=self.row,actor=self.agent,type="edit",operation_id=uuid4(),row_version=1,column=col,before="001",after="002")
        cell=CustomerCell.objects.create(team=self.team,row=self.row,column=col,value="002",last_mutation=evt)
        self.violates(lambda: CustomerCell.objects.create(team=self.team,row=self.row,column=col2,value="002",last_mutation=evt))
        self.violates(lambda: RowHistory.objects.create(team=self.team2,row=self.row,type="edit",operation_id=uuid4(),row_version=1))
        self.violates(lambda: RowHistory.objects.filter(pk=evt.pk).update(after="forged"))
        self.violates(lambda: RowHistory.objects.filter(pk=evt.pk).delete())
        ColumnDefinition.objects.filter(pk=col.pk).update(state=ColumnState.DELETED,deleted_at=AT)
        self.assertEqual(CustomerCell.objects.get(pk=cell.pk).value,"002")
        self.violates(lambda: CustomerCell.objects.filter(pk=cell.pk).update(value="bad"))
        ColumnDefinition.objects.filter(pk=col.pk).update(state=ColumnState.ACTIVE,deleted_at=None)
        self.assertEqual(CustomerCell.objects.get(pk=cell.pk).value,"002")
        ColumnDefinition.objects.filter(pk=col.pk).update(state=ColumnState.DELETED,deleted_at=AT)
        self.violates(lambda: ColumnDefinition.objects.filter(pk=col.pk).update(state=ColumnState.PURGED,purged_at=AT))
        cell.delete()
        RowHistory.objects.filter(pk=evt.pk).update(redacted=True,before=None,after=None)
        ColumnDefinition.objects.filter(pk=col.pk).update(state=ColumnState.PURGED,purged_at=AT)
        self.violates(lambda: column(self.team))
        self.violates(lambda: ColumnDefinition.objects.filter(pk=col.pk).update(state=ColumnState.ACTIVE,deleted_at=None,purged_at=None))
        self.violates(lambda: RowHistory.objects.create(team=self.team,row=self.row,type="edit",operation_id=uuid4(),row_version=1,column=col,after="bad"))

    def test_permissions_scope_and_uniqueness(self):
        extra=column(self.team,key="priority",label="Priority",owner=self.dataset)
        args=dict(team=self.team,table=self.dataset,column=extra,mode=PermissionMode.READ)
        ColumnPermission.objects.create(**args)
        self.violates(lambda: ColumnPermission.objects.create(**args))
        ColumnPermission.objects.create(**args,agent=self.agent)
        self.violates(lambda: ColumnPermission.objects.create(**args,agent=self.agent))
        self.violates(lambda: ColumnPermission.objects.create(**args,agent=self.agent2))
        self.violates(lambda: ColumnPermission.objects.create(**args,agent=self.admin))
        self.violates(lambda: ColumnPermission.objects.create(**{**args,"table":self.general}))
        self.violates(lambda: ColumnPermission.objects.create(**{**args,"table":self.dataset2}))

    def test_published_view_unique_scope_and_revision(self):
        view=TeamView.objects.create(team=self.team,table=self.dataset)
        self.violates(lambda: TeamView.objects.create(team=self.team,table=self.dataset))
        self.violates(lambda: TeamView.objects.create(team=self.team,table=self.dataset2))
        self.violates(lambda: TeamView.objects.filter(pk=view.pk).update(active=True,mode="enforce"))
        TeamView.objects.filter(pk=view.pk).update(active=True,mode="focus",revision=1,published_by=self.admin,published_at=AT)
        TeamView.objects.filter(pk=view.pk).update(active=False,mode="",revision=2)
        self.violates(lambda: TeamView.objects.filter(pk=view.pk).update(revision=1))

    def make_session(self,actor,name):
        return WorkSession.objects.create(actor=actor,session_digest=digest(name),created_at=AT,expires_at=AT+timedelta(days=1))

    def lease(self,work,kind,generation,digest_name,actor=None):
        return WorkLease.objects.create(work=work,actor=actor or work.actor,kind=kind,generation=generation,
            token_digest=digest(digest_name),acquired_at=AT,expires_at=AT+timedelta(minutes=5))

    def test_lease_ownership_uniqueness_and_fencing(self):
        s1=self.make_session(self.agent,"s1")
        s2=self.make_session(self.agent2,"s2")
        self.violates(lambda: RowWork.objects.create(row=self.row,actor=self.agent,session=s2))
        work=RowWork.objects.create(row=self.row,actor=self.agent,session=s1)
        self.violates(lambda: RowWork.objects.create(row=self.row,actor=self.agent2,session=s2))
        self.violates(lambda: self.lease(work,LeaseKind.RESERVATION,1,"bad"))
        CustomerRow.objects.filter(pk=self.row.pk).update(lease_generation=1)
        reservation=self.lease(work,LeaseKind.RESERVATION,1,"reservation")
        self.violates(lambda: self.lease(work,LeaseKind.RESERVATION,1,"duplicate"))
        CustomerRow.objects.filter(pk=self.row.pk).update(lease_generation=2)
        self.violates(lambda: self.lease(work,LeaseKind.EDIT,2,"wrong",actor=self.agent2))
        self.lease(work,LeaseKind.EDIT,2,"own-edit")
        self.violates(lambda: WorkLease.objects.filter(pk=reservation.pk).update(token_digest=digest("replacement")))
        _,(other,)=upload(self.dataset,self.director)
        other_work=RowWork.objects.create(row=other,actor=self.agent,session=s1)
        CustomerRow.objects.filter(pk=other.pk).update(lease_generation=1)
        self.violates(lambda: self.lease(other_work,LeaseKind.RESERVATION,1,"second"))
        reservation.delete()
        self.lease(other_work,LeaseKind.RESERVATION,1,"second")
        self.assertEqual(WorkLease.objects.filter(kind=LeaseKind.RESERVATION,actor=self.agent).count(),1)

    def test_outbox_revision_and_rollback(self):
        op=uuid4()
        with self.assertRaises(RuntimeError):
            record_invalidation(stream=Stream.ROWS,team_id=self.team.pk)
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                record_invalidation(stream=Stream.ROWS,team_id=self.team.pk,operation_id=op)
                raise RuntimeError("rollback")
        self.assertFalse(OutboxEvent.objects.filter(team=self.team).exists())
        with transaction.atomic():
            a=record_invalidation(stream=Stream.ROWS,team_id=self.team.pk,operation_id=op)
            b=record_invalidation(stream=Stream.LEASES,team_id=self.team.pk)
            c=record_invalidation(stream=Stream.ROWS,team_id=self.team.pk)
            d=record_invalidation(stream=Stream.ORG)
        self.assertEqual((a.revision,b.revision,c.revision,d.revision),(1,1,2,1))
        self.assertEqual(TeamRevision.objects.get(team=self.team).rows,2)
        self.violates(lambda: OutboxEvent.objects.create(team=self.team,stream=Stream.VIEWS,revision=1,table=self.dataset2))
        self.violates(lambda: OutboxEvent.objects.create(team=self.team,stream=Stream.ROWS,revision=2))
        self.violates(lambda: TeamRevision.objects.filter(team=self.team).update(rows=0))

    def test_idempotency_receipt_and_audit(self):
        op=uuid4()
        args=dict(actor=self.agent,team=self.team,operation_id=op,command="edit",fingerprint=command_fingerprint({"row":str(self.row.pk),"version":1}),result={"version":2})
        receipt=CommandReceipt.objects.create(**args)
        self.violates(lambda: CommandReceipt.objects.create(**{**args,"team":self.team2}))
        CommandReceipt.objects.create(**{**args,"actor":self.agent2})
        self.assertEqual(receipt.result,{"version":2})
        entry=AuditEvent.objects.create(actor=self.director,team=self.team,branch=self.branch,type="grant",target_type="user",target_id=self.admin.pk,operation_id=op)
        self.violates(lambda: AuditEvent.objects.filter(pk=entry.pk).update(type="forged"))
        self.violates(lambda: AuditEvent.objects.create(actor=self.director,team=self.team,branch=self.branch2,type="grant",target_type="user",operation_id=op))

    def test_real_postgres_concurrent_number_allocation(self):
        barrier=Barrier(4)
        ids=(self.dataset.pk,self.director.pk)
        def worker(i):
            try:
                barrier.wait(timeout=10)
                table=DataTable.objects.get(pk=ids[0])
                actor=User.objects.get(pk=ids[1])
                _,rows=upload(table,actor,count=4)
                return [r.row_number for r in rows]
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=4) as ex:
            groups=list(ex.map(worker,range(4)))
        self.assertEqual(sorted(n for group in groups for n in group),list(range(2,18)))
        self.assertTrue(all(group==list(range(group[0],group[0]+4)) for group in groups))
        self.team.refresh_from_db()
        self.assertEqual(self.team.row_high_water,17)
        self.assertEqual(CustomerRow.objects.filter(team=self.team).count(),17)

    def test_real_postgres_owner_race(self):
        other=User.objects.create_user(username="other-agent",role=Role.AGENT,branch=self.branch,team=self.team)
        sessions=[self.make_session(self.agent,"race-a"),self.make_session(other,"race-b")]
        barrier=Barrier(2)
        row_id=self.row.pk
        def worker(session):
            try:
                barrier.wait(timeout=10)
                with transaction.atomic():
                    RowWork.objects.create(row_id=row_id,actor_id=session.actor_id,session_id=session.pk)
                return True
            except IntegrityError:
                return False
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as ex:
            results=list(ex.map(worker,sessions))
        self.assertEqual(sorted(results),[False,True])
        self.assertEqual(RowWork.objects.filter(row_id=row_id).count(),1)

    def test_health_and_no_business_api(self):
        client=Client()
        self.assertEqual(client.get("/api/v1/health/").json()["value"]["stage"],24)
        self.assertEqual(client.get("/api/v1/ready/").status_code,200)
        response=client.post("/api/v1/health/",{})
        self.assertEqual(response.status_code,405)
        self.assertEqual(response.json()["code"],"method_not_allowed")
        self.assertEqual(client.get("/api/v1/tables/").status_code,404)
