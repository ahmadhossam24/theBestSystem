"""Authenticated invalidation channel. Real customer values never enter Redis.

Every outbound event and heartbeat rechecks the *current* session and team
scope in PostgreSQL. The client performs authorized HTTP refetches. A missed
notification is harmless: periodic/pong revision checks and reconnect fetches
repair gaps. WebSockets are read-only.
"""
import asyncio
import json
import time
from http.cookies import SimpleCookie,CookieError
from urllib.parse import urlsplit
from uuid import UUID
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.conf import settings
from django.contrib.auth import SESSION_KEY,HASH_SESSION_KEY
from django.contrib.sessions.backends.db import SessionStore
from django.db import transaction
from django.http.request import split_domain_port,validate_host
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from .access import active_actor,teams_for
from .models import User,WorkSession
from .stage24_auth import digest
from .stage26_work import live_marker
from .stage26_locks import global_guard,team_guard

def team_group(team_id):return "ops.team."+UUID(str(team_id)).hex
ORG_GROUP="ops.org"
HEARTBEAT=15

def origin_session(scope):
    headers=scope.get("headers",[])
    def one(name):
        values=[v.decode("latin-1") for k,v in headers if k==name]
        return values[0] if len(values)==1 else None
    host=one(b"host");origin=one(b"origin")
    if not host or not origin:return None
    try:
        domain,_=split_domain_port(host)
        url=urlsplit(origin)
        if not domain or not validate_host(domain,settings.ALLOWED_HOSTS):return None
        if url.scheme not in (("http","https") if settings.DEBUG else ("https",)) or url.netloc.lower()!=host.lower() or url.path or url.query or url.fragment or url.username:return None
        cookies=SimpleCookie();cookies.load(one(b"cookie") or "")
        morsel=cookies.get(settings.SESSION_COOKIE_NAME)
        if morsel is None:return None
        key=morsel.value
        if not (8<=len(key)<=40 and key.isalnum()):return None
        return key
    except (ValueError,TypeError,CookieError):return None

@database_sync_to_async
def authorized_revision(key,team_id):
    if not key:return None
    with transaction.atomic():
        global_guard(shared=True);team_guard(team_id,shared=True)
        session=SessionStore(session_key=key)
        data=session.load()
        if not data or not data.get(SESSION_KEY):return None
        try:u=User.objects.filter(pk=UUID(str(data[SESSION_KEY]))).first()
        except (ValueError,TypeError,CookieError):return None
        if not active_actor(u) or data.get("ops_auth_revision")!=str(u.auth_revision):return None
        if not constant_time_compare(data.get(HASH_SESSION_KEY,""),u.get_session_auth_hash()):return None
        now=timezone.now()
        if not WorkSession.objects.filter(actor=u,session_digest=digest("session",key),revoked_at=None,expires_at__gt=now).exists():return None
        team=teams_for(u).filter(pk=team_id).first()
        if not team:return None
        return live_marker(u,team,now)

class LiveConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        self.key=origin_session(self.scope)
        self.team_id=self.scope["url_route"]["kwargs"]["team_id"]
        self.joined=[];self.last_ping=0;self.watch=None
        marker=await authorized_revision(self.key,self.team_id)
        if marker is None:
            await self.close(code=4403);return
        try:
            for group in (team_group(self.team_id),ORG_GROUP):
                await asyncio.wait_for(self.channel_layer.group_add(group,self.channel_name),timeout=3)
                self.joined.append(group)
        except Exception:
            await self.discard();await self.close(code=1013);return
        # Recheck after joining, eliminating the initial fetch/subscribe gap.
        marker=await authorized_revision(self.key,self.team_id)
        if marker is None:
            await self.discard();await self.close(code=4403);return
        await self.accept()
        await self.send(text_data=json.dumps({"type":"ready","revision":marker}))
        self.watch=asyncio.create_task(self.watchdog())

    async def discard(self):
        for group in self.joined:
            try:await asyncio.wait_for(self.channel_layer.group_discard(group,self.channel_name),timeout=2)
            except Exception:pass
        self.joined=[]

    async def watchdog(self):
        # Authorization remains current even if a browser stops sending ping.
        try:
            while True:
                await asyncio.sleep(HEARTBEAT)
                marker=await authorized_revision(self.key,self.team_id)
                if marker is None:
                    await self.close(code=4403);return
                await self.send(text_data=json.dumps({"type":"pong","revision":marker}))
        except asyncio.CancelledError:raise
        except Exception:await self.close(code=1013)

    async def receive(self,text_data=None,bytes_data=None):
        if not text_data or len(text_data)>128 or bytes_data:
            await self.close(code=4400);return
        if time.monotonic()-self.last_ping<1:
            await self.close(code=4429);return
        self.last_ping=time.monotonic()
        try:message=json.loads(text_data)
        except ValueError:
            await self.close(code=4400);return
        if message!={"type":"ping"}:
            await self.close(code=4400);return
        marker=await authorized_revision(self.key,self.team_id)
        if marker is None:await self.close(code=4403);return
        await self.send(text_data=json.dumps({"type":"pong","revision":marker}))

    async def ops_invalidate(self,event):
        marker=await authorized_revision(self.key,self.team_id)
        if marker is None:await self.close(code=4403);return
        # A generic authorized team invalidation, no hidden predicate/table IDs,
        # customer values, lease tokens, operation IDs or event count.
        await self.send(text_data=json.dumps({"type":"invalidate","revision":marker}))

    async def disconnect(self,code):
        if getattr(self,"watch",None):
            self.watch.cancel()
            try:await self.watch
            except asyncio.CancelledError:pass
        await self.discard()
