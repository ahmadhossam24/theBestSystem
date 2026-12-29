import json
from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.conf import settings
from django.contrib.auth.hashers import identify_hasher
from django.db import connections
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from operations.models import (AuditEvent, Branch, ColumnPermission, DataTable, LoginRateBucket, OrganizationState,
    OutboxEvent, Role, Team, User, WorkSession, Stream)
from operations.stage24_auth import bootstrap_director
from operations.stage24_http import Problem
from .factories import column,upload

PW="Z4!violet-chalk-bridge"

def alive(client,user,password=PW):
    token=client.get("/api/v1/auth/csrf/").json()["value"]["csrfToken"]
    r=client.post("/api/v1/auth/login/",json.dumps({"username":user.username,"password":password}),content_type="application/json",HTTP_X_CSRFTOKEN=token)
    assert r.status_code==200,r.content
    return r.json()["value"]

def send(client,method,path,data=None,token=True,**kw):
    if token and method not in ("get","head"):
        kw["HTTP_X_CSRFTOKEN"]=client.get("/api/v1/auth/csrf/").json()["value"]["csrfToken"]
    return getattr(client,method)("/api/v1/"+path, data=json.dumps(data if data is not None else {}),content_type="application/json",**kw) if method not in ("get","head") else getattr(client,method)("/api/v1/"+path,**kw)

@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class Stage24Tests(TestCase):
    def setUp(self):
        OrganizationState.objects.get_or_create(pk=1)
        self.b1=Branch.objects.create(name="Cairo synthetic")
        self.b2=Branch.objects.create(name="Alex synthetic")
        self.t1=Team.objects.create(name="Sales",branch=self.b1)
        self.t2=Team.objects.create(name="Support",branch=self.b1)
        self.t3=Team.objects.create(name="Remote",branch=self.b2)
        self.d=self.user("director",Role.DIRECTOR)
        self.ba=self.user("branchadmin",Role.BRANCH_ADMIN,self.b1)
        self.ta=self.user("teamadmin",Role.TEAM_ADMIN,self.b1,self.t1)
        self.sa=self.user("superagent",Role.SUPER_AGENT,self.b1,self.t1)
        self.ag=self.user("agent-one",Role.AGENT,self.b1,self.t1)
        self.other=self.user("agent-other",Role.AGENT,self.b2,self.t3)
        self.table=DataTable.objects.create(team=self.t1,kind="dataset",name="Leads")
        self.c=column(self.t1,key="phone",label="Phone")
        self.note=column(self.t1,key="notes",label="Notes")
        from operations.models import ColumnDefinition
        self.computed=ColumnDefinition.objects.create(team=self.t1,key="uploadDate",label="Upload date",origin="fixed",value_type="date",computed=True,read_only=True)
        self.client=Client(enforce_csrf_checks=True)
    def user(self,name,role,b=None,t=None):
        return User.objects.create_user(username=name,display_name=name,role=role,branch=b,team=t,password=PW)
    def client_as(self,user):
        c=Client(enforce_csrf_checks=True);alive(c,user);return c
    def check(self,response,status):
        self.assertEqual(response.status_code,status,response.content)
        self.assertEqual(response.json()["ok"],200<=status<300,response.content)
        return response.json()
    def test_anonymous_and_actor_injection(self):
        for p in ["auth/me/","branches/","teams/","users/","audit/",f"teams/{self.t1.pk}/tables/"]:
            self.check(send(self.client,"get",p),401)
        c=self.client_as(self.ag)
        self.check(send(c,"post","users/",{"actorId":str(self.d.pk),"username":"forged"}),403)
        self.check(send(c,"get","users/"),403)
    def test_csrf_login_and_mutation(self):
        self.check(send(self.client,"post","auth/login/",{"username":self.d.username,"password":PW},token=False),403)
        c=self.client_as(self.d)
        self.check(send(c,"post","branches/",{"name":"CSRF"},token=False),403)
        self.check(send(c,"post","branches/",{"name":"CSRF"},HTTP_ORIGIN="https://untrusted.example"),403)
        self.check(send(c,"post","branches/",{"name":"Legitimate"}),201)
    def test_login_case_insensitive_rotation_and_no_hash(self):
        v=alive(self.client,self.d)
        old=self.client.cookies[settings.SESSION_COOKIE_NAME].value
        self.assertNotIn("password",v);self.assertNotIn("username_key",v)
        self.d.username="DIRECTOR";self.d.save()
        alive(self.client,self.d)
        new=self.client.cookies[settings.SESSION_COOKIE_NAME].value
        self.assertNotEqual(old,new)
        self.assertEqual(WorkSession.objects.filter(actor=self.d,revoked_at=None).count(),1)
        replay=Client();replay.cookies[settings.SESSION_COOKIE_NAME]=old
        self.check(send(replay,"get","auth/me/"),401)
    def test_session_logout_and_replay(self):
        c=self.client_as(self.ag); key=c.cookies[settings.SESSION_COOKIE_NAME].value
        self.check(send(c,"post","auth/logout/"),200)
        self.assertTrue(WorkSession.objects.filter(actor=self.ag,revoked_at__isnull=False).exists())
        c.cookies[settings.SESSION_COOKIE_NAME]=key
        self.check(send(c,"get","auth/me/"),401)
    def test_session_expiry(self):
        c=self.client_as(self.ag)
        WorkSession.objects.filter(actor=self.ag).update(created_at=timezone.now()-timedelta(hours=2),expires_at=timezone.now()-timedelta(hours=1))
        self.check(send(c,"get","auth/me/"),401)
    def test_wrong_password_unknown_deleted_identical(self):
        self.other.deleted_at=timezone.now();self.other.is_active=False;self.other.save()
        results=[]
        for name in [self.d.username,"unknown-user",self.other.username]:
            r=send(self.client,"post","auth/login/",{"username":name,"password":"not-the-password"})
            results.append(self.check(r,401))
        self.assertEqual(results[0],results[1]);self.assertEqual(results[1],results[2])
    def test_rate_limit_persists_across_clients(self):
        for i in range(10):
            c=Client(enforce_csrf_checks=True)
            self.check(send(c,"post","auth/login/",{"username":self.d.username.upper(),"password":"wrong-pass"}),401)
        r=send(self.client,"post","auth/login/",{"username":self.d.username,"password":PW})
        self.check(r,429);self.assertIn("Retry-After",r)
        self.assertEqual(LoginRateBucket.objects.count(),2)
    def test_bootstrap_status_and_already_initialized(self):
        r=self.check(send(self.client,"get","auth/bootstrap/status/"),200)
        self.assertFalse(r["value"]["needsFirstRun"])
        self.check(send(self.client,"post","auth/bootstrap/"),404)
        with self.assertRaises(Problem):
            bootstrap_director("second-director","Second",PW)
    def test_role_scoped_lists(self):
        for u,expected in [(self.d,3),(self.ba,2),(self.ta,1),(self.sa,1),(self.ag,1)]:
            c=self.client_as(u)
            self.assertEqual(len(self.check(send(c,"get","teams/"),200)["value"]),expected)
            self.assertEqual(len(self.check(send(c,"get",f"teams/?branchId={self.b2.pk}"),200)["value"]),1 if u==self.d else 0)
    def test_branch_and_team_rank_boundaries(self):
        b=self.client_as(self.ba)
        self.check(send(b,"post","branches/",{"name":"No"}),403)
        self.check(send(b,"post","teams/",{"name":"More","branchId":str(self.b1.pk)}),201)
        self.check(send(b,"post","teams/",{"name":"No","branchId":str(self.b2.pk)}),404)
        self.check(send(b,"patch",f"teams/{self.t3.pk}/",{"name":"Cross"}),404)
        t=self.client_as(self.ta)
        self.check(send(t,"post","teams/",{"name":"No","branchId":str(self.b1.pk)}),403)
    def test_user_rank_and_move_scope(self):
        c=self.client_as(self.ta)
        self.check(send(c,"patch",f"users/{self.sa.pk}/",{"role":"teamAdmin"}),403)
        self.check(send(c,"patch",f"users/{self.other.pk}/",{"displayName":"Cross-team"}),404)
        self.check(send(c,"patch",f"users/{self.ag.pk}/",{"teamId":str(self.t2.pk)}),404)
        self.check(send(c,"patch",f"users/{self.ta.pk}/",{"displayName":"Own"}),403)
        self.check(send(c,"post","users/",{"role":"agent","teamId":str(self.t1.pk),"username":"new-agent","password":PW}),201)
        self.check(send(c,"post","users/",{"role":"teamAdmin","teamId":str(self.t1.pk),"username":"new-admin","password":PW}),403)
    def test_branchadmin_cannot_manage_peer_or_other_branch(self):
        peer=self.user("peer-ba",Role.BRANCH_ADMIN,self.b1)
        c=self.client_as(self.ba)
        self.check(send(c,"post",f"users/{peer.pk}/delete/"),403)
        self.check(send(c,"post",f"users/{self.other.pk}/delete/"),404)
    def test_director_other_director_and_self_rule(self):
        c=self.client_as(self.d)
        r=self.check(send(c,"post","users/",{"role":"director","username":"director-two","password":PW}),201)
        peer=r["value"]["id"]
        self.check(send(c,"post",f"users/{peer}/delete/"),200)
        self.check(send(c,"post",f"users/{self.d.pk}/delete/"),403)
        self.check(send(c,"patch",f"users/{self.d.pk}/",{"role":"agent","teamId":str(self.t1.pk)}),403)
        self.check(send(c,"patch",f"users/{self.d.pk}/",{"displayName":"New Director"}),200)
    def test_soft_delete_restore_reserved_username_and_revocation(self):
        ac=self.client_as(self.ag);c=self.client_as(self.ta)
        self.check(send(c,"post",f"users/{self.ag.pk}/delete/"),200)
        self.check(send(ac,"get","auth/me/"),401)
        self.check(send(c,"post","users/",{"role":"agent","teamId":str(self.t1.pk),"username":self.ag.username.upper(),"password":PW}),409)
        self.check(send(c,"post",f"users/{self.ag.pk}/restore/"),200)
        self.check(send(ac,"get","auth/me/"),401)
        alive(ac,self.ag)
    def test_deletion_blockers_and_restore_conflict(self):
        c=self.client_as(self.d)
        self.check(send(c,"post",f"branches/{self.b1.pk}/delete/"),409)
        self.check(send(c,"post",f"teams/{self.t1.pk}/delete/"),409)
        self.check(send(c,"post",f"teams/{self.t2.pk}/delete/"),200)
        self.check(send(c,"post","teams/",{"branchId":str(self.b1.pk),"name":self.t2.name}),201)
        self.check(send(c,"post",f"teams/{self.t2.pk}/restore/"),409)
    def test_retained_data_blocks_team_delete(self):
        empty=Team.objects.create(branch=self.b1,name="Retained")
        table=DataTable.objects.create(team=empty,kind="dataset",name="Data")
        upload(table,self.d)
        c=self.client_as(self.d)
        self.check(send(c,"post",f"teams/{empty.pk}/delete/"),409)
    def test_password_reset_requires_actor_password_and_revokes(self):
        ac=self.client_as(self.ag);c=self.client_as(self.ta)
        route=f"users/{self.ag.pk}/password/"
        self.check(send(c,"post",route,{"password":"Another!Strong77","currentPassword":"wrong"}),403)
        self.check(send(c,"post",route,{"password":"123456","currentPassword":PW}),400)
        self.check(send(c,"post",route,{"password":"Another!Strong77","currentPassword":PW}),200)
        self.check(send(ac,"get","auth/me/"),401)
        alive(ac,self.ag,"Another!Strong77")
        self.assertNotIn("Another!Strong77",str(list(AuditEvent.objects.values("details"))))
    def test_historical_grants_director_only_and_live(self):
        c=self.client_as(self.d); tc=self.client_as(self.ta)
        self.check(send(tc,"patch",f"users/{self.ag.pk}/historical-access/",{"view":True,"export":True}),403)
        self.check(send(c,"patch",f"users/{self.ta.pk}/historical-access/",{"view":False,"export":True}),400)
        self.assertEqual(self.check(send(c,"patch",f"users/{self.ta.pk}/historical-access/",{"view":True,"export":False}),200)["value"]["historicalAccess"],{"view":True,"export":False})
        self.assertEqual(self.check(send(tc,"get","auth/me/"),200)["value"]["historicalAccess"],{"view":True,"export":False})
        self.check(send(c,"patch",f"users/{self.ta.pk}/historical-access/",{"view":False,"export":False}),200)
        self.assertFalse(self.check(send(tc,"get","auth/me/"),200)["value"]["historicalAccess"]["view"])
    def test_role_move_revokes_and_clears_grants_and_overrides(self):
        c=self.client_as(self.d);tc=self.client_as(self.ta);ac=self.client_as(self.ag)
        self.check(send(c,"patch",f"users/{self.ta.pk}/historical-access/",{"view":True,"export":True}),200)
        ColumnPermission.objects.create(team=self.t1,table=self.table,column=self.c,agent=self.ag,mode="edit")
        self.check(send(c,"patch",f"users/{self.ta.pk}/",{"teamId":str(self.t2.pk)}),200)
        self.check(send(tc,"get","auth/me/"),401)
        self.ta.refresh_from_db();self.assertFalse(self.ta.historical_view)
        self.check(send(c,"patch",f"users/{self.ag.pk}/",{"teamId":str(self.t2.pk)}),200)
        self.check(send(ac,"get","auth/me/"),401)
        self.assertFalse(ColumnPermission.objects.filter(agent=self.ag).exists())
    def perm_route(self):
        return f"teams/{self.t1.pk}/column-permissions/"
    def perm(self,client,action,entries=None,agent=None,confirmed=None,revision=None):
        route=self.perm_route()
        if revision is None:
            revision=self.check(send(client,"get",route),200)["value"]["revision"]
        d={"action":action,"tableId":str(self.table.pk),"expectedRevision":revision}
        if entries is not None:d["entries"]=entries
        if agent:d["agentId"]=str(agent.pk)
        if confirmed is not None:d["confirmedReplaced"]=confirmed
        return send(client,"put",route,d)
    def test_permission_inheritance_override_reset_and_table_hidden(self):
        c=self.client_as(self.ta);a=self.client_as(self.ag)
        route=f"teams/{self.t1.pk}/tables/"
        default=self.check(send(a,"get",route),200)["value"][0]
        self.assertEqual({x["key"]:x["mode"] for x in default["columns"]}["phone"],"read")
        self.check(self.perm(c,"default",{str(self.c.pk):"hidden",str(self.note.pk):"hidden"}),200)
        self.assertEqual(self.check(send(a,"get",route),200)["value"],[])
        self.check(self.perm(c,"agent",{str(self.c.pk):"edit"},self.ag),200)
        projected=self.check(send(a,"get",route),200)["value"][0]["columns"]
        self.assertEqual({x["key"]:x["mode"] for x in projected},{"phone":"edit","uploadDate":"read"})
        self.check(self.perm(c,"resetAgent",agent=self.ag),200)
        self.assertEqual(self.check(send(a,"get",route),200)["value"],[])
        s=self.client_as(self.sa)
        self.assertEqual(len(self.check(send(s,"get",route),200)["value"][0]["columns"]),3)
    def test_permission_validation_and_stale_confirmation(self):
        c=self.client_as(self.ta);a=self.client_as(self.ag)
        self.check(send(a,"get",self.perm_route()),403)
        self.check(send(c,"get",f"teams/{self.t3.pk}/column-permissions/"),404)
        self.check(self.perm(c,"default",{str(self.computed.pk):"edit"}),400)
        self.check(self.perm(c,"agent",{str(self.c.pk):"edit"},self.other),404)
        self.check(self.perm(c,"agent",{str(self.c.pk):"edit"},self.ag),200)
        self.check(self.perm(c,"default",{str(self.c.pk):"read"},revision="0"),409)
        self.check(self.perm(c,"applyAll",{str(self.c.pk):"read"},confirmed=0),409)
        self.check(self.perm(c,"applyAll",{str(self.c.pk):"read"},confirmed=1),200)
        self.assertEqual(ColumnPermission.objects.get(agent=self.ag,column=self.c).mode,"read")
    def test_owner_bucket_and_cross_team_column(self):
        c=self.client_as(self.ta)
        other_table=DataTable.objects.create(team=self.t1,kind="dataset",name="Other")
        custom=column(self.t1,key="custom",label="Custom",owner=other_table)
        self.check(self.perm(c,"default",{str(custom.pk):"edit"}),400)
        foreign=column(self.t3,key="foreign",label="Foreign")
        self.check(self.perm(c,"default",{str(foreign.pk):"edit"}),400)
    def test_audit_scope_and_assignable_agents(self):
        c=self.client_as(self.d);a=self.client_as(self.ta)
        self.check(send(c,"patch",f"users/{self.other.pk}/",{"displayName":"RemoteSecret"}),200)
        result=self.check(send(a,"get","audit/"),200)["value"]
        self.assertTrue(all(x["teamId"]==str(self.t1.pk) for x in result))
        self.assertNotIn("RemoteSecret",json.dumps(result))
        ag=self.client_as(self.ag)
        self.check(send(ag,"get","audit/"),403)
        names=self.check(send(ag,"get",f"teams/{self.t1.pk}/agents/"),200)["value"]
        self.assertEqual({x["id"] for x in names},{str(self.ag.pk),str(self.sa.pk)})
        self.check(send(ag,"get",f"teams/{self.t3.pk}/agents/"),404)
    def test_transactional_audit_and_outbox(self):
        c=self.client_as(self.ta)
        before=AuditEvent.objects.count(),OutboxEvent.objects.count()
        self.check(send(c,"post","users/",{"role":"agent","teamId":str(self.t1.pk),"username":self.ag.username,"password":PW}),409)
        self.assertEqual((AuditEvent.objects.count(),OutboxEvent.objects.count()),before)
        self.check(self.perm(c,"default",{str(self.c.pk):"edit"}),200)
        self.assertTrue(OutboxEvent.objects.filter(team=self.t1,stream=Stream.ACCESS).exists())

    def test_idempotent_permission_and_grant_commands(self):
        from uuid import uuid4
        c=self.client_as(self.d)
        d={"view":True,"export":False,"operationId":str(uuid4())}
        route=f"users/{self.ta.pk}/historical-access/"
        self.check(send(c,"patch",route,d),200)
        n=AuditEvent.objects.filter(type="user.historicalAccess").count()
        self.check(send(c,"patch",route,d),200)
        self.assertEqual(AuditEvent.objects.filter(type="user.historicalAccess").count(),n)
        self.check(send(c,"patch",route,{**d,"export":True}),409)
        route=self.perm_route()
        rev=self.check(send(c,"get",route),200)["value"]["revision"]
        d={"action":"default","tableId":str(self.table.pk),"entries":{str(self.c.pk):"edit"},"expectedRevision":rev,"operationId":str(uuid4())}
        v=self.check(send(c,"put",route,d),200)["value"]
        self.assertEqual(self.check(send(c,"put",route,d),200)["value"]["revision"],v["revision"])
        self.check(send(c,"put",route,{**d,"entries":{str(self.c.pk):"hidden"} }),409)

    def test_drf_default_auth_requires_live_work_session(self):
        from django.test import RequestFactory
        from rest_framework.request import Request
        from rest_framework.settings import api_settings
        c=self.client_as(self.ag)
        req=RequestFactory().get("/api/v1/future/")
        req.session=c.session
        req.user=self.ag
        auth=api_settings.DEFAULT_AUTHENTICATION_CLASSES[0]()
        self.assertEqual(auth.authenticate(Request(req))[0].pk,self.ag.pk)
        WorkSession.objects.filter(actor=self.ag).update(revoked_at=timezone.now())
        self.assertIsNone(auth.authenticate(Request(req)))

class BootstrapRaceTests(TransactionTestCase):
    def test_real_password_hash_and_concurrent_first_director(self):
        OrganizationState.objects.get_or_create(pk=1)
        barrier=Barrier(2)
        def worker(n):
            try:
                barrier.wait(timeout=10)
                return bootstrap_director(f"director-{n}","Test Director",PW).pk
            except Problem as e:
                self.assertEqual(e.code,"blocked")
                return None
            finally: connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(worker,[1,2]))
        self.assertEqual(sum(x is not None for x in results),1)
        u=User.objects.get()
        self.assertEqual(identify_hasher(u.password).algorithm,"pbkdf2_sha256")
        self.assertTrue(u.check_password(PW))

    def test_two_directors_cannot_delete_each_other_concurrently(self):
        OrganizationState.objects.get_or_create(pk=1)
        directors=[bootstrap_director("dir-one","One",PW),
                   User.objects.create_user(username="dir-two",display_name="Two",role=Role.DIRECTOR,password=PW)]
        clients=[Client(enforce_csrf_checks=True),Client(enforce_csrf_checks=True)]
        for c,u in zip(clients,directors):alive(c,u)
        barrier=Barrier(2)
        def worker(i):
            try:
                barrier.wait(timeout=10)
                return send(clients[i],"post",f"users/{directors[1-i].pk}/delete/").status_code
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes=list(pool.map(worker,[0,1]))
        self.assertEqual(sorted(outcomes),[200,401])
        self.assertEqual(User.objects.filter(role=Role.DIRECTOR,is_active=True,deleted_at=None).count(),1)
