"""At-least-once post-commit invalidation dispatcher and expiry sweep.

Only committed rows are visible; an outbox-only lock prevents competing
dispatchers publishing the same entry concurrently. A crash after send but
before acknowledgement may duplicate neutral invalidation; clients reconcile
by opaque revision. Redis failures never roll back business commands.
"""
import asyncio
from datetime import timedelta
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from .models import OutboxEvent,Stream,WorkLease
from .stage26_live import team_group,ORG_GROUP
from .stage26_locks import global_guard,team_guard
from .stage26_work import clean_expired

async def send_group(layer,group):
    await asyncio.wait_for(layer.group_send(group,{"type":"ops.invalidate"}),timeout=3)

def publish_one():
    now=timezone.now()
    with transaction.atomic():
        event=OutboxEvent.objects.select_for_update(skip_locked=True).filter(published_at=None,available_at__lte=now).order_by("created_at","pk").first()
        if not event:return None
        try:
            group=ORG_GROUP if event.stream==Stream.ORG else team_group(event.team_id)
            async_to_sync(send_group)(get_channel_layer(),group)
        except Exception:
            event.attempts+=1
            event.available_at=now+timedelta(seconds=min(60,2**min(event.attempts,6)))
            event.save(update_fields=["attempts","available_at"])
            return False
        event.published_at=timezone.now();event.attempts+=1
        event.save(update_fields=["published_at","attempts"])
        return True

def sweep():
    now=timezone.now()
    teams=set(WorkLease.objects.filter(Q(expires_at__lte=now)|Q(work__session__revoked_at__isnull=False)|Q(work__session__expires_at__lte=now))
              .values_list("work__row__team_id",flat=True))
    for team in sorted(teams,key=str):
        with transaction.atomic():
            global_guard(shared=True);team_guard(team)
            clean_expired(timezone.now(),team_ids=[team])
    return len(teams)
