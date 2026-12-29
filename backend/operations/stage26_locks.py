"""PostgreSQL transaction guards. Order: global, actor (if needed), sorted teams, rows.

The exclusive global gate covers org/auth/schema/permission changes. Ordinary
data requests share it and lock only their team; unrelated teams progress.
Use team read locks for coherent multi-statement snapshots. All guards release
on commit/rollback, including error paths. Advisory hashes may collide only by
over-serializing; never used for authorization.
"""
import hashlib
from django.db import connection
from .models import DataTable, RowWork

def guard(namespace, key, *, shared=False):
    n=int.from_bytes(hashlib.blake2b(f"operations:{namespace}:{key}".encode(),digest_size=8).digest(),"big",signed=True)
    fn="pg_advisory_xact_lock_shared" if shared else "pg_advisory_xact_lock"
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {fn}(%s)",[n])

def global_guard(*,shared=False):guard("global","v1",shared=shared)
def team_guard(team_id,*,shared=False):guard("team",team_id,shared=shared)
def actor_guard(actor_id):guard("actor",actor_id)

def scoped_guards(actor,kwargs,*,actor_scoped=False,read=False):
    teams=set()
    if actor_scoped:
        actor_guard(actor.pk)
        teams.update(RowWork.objects.filter(actor=actor).values_list("row__team_id",flat=True))
    if kwargs.get("team_id"):teams.add(kwargs["team_id"])
    elif kwargs.get("pk"):
        team=DataTable.objects.filter(pk=kwargs["pk"]).values_list("team_id",flat=True).first()
        if team:teams.add(team)
    for team in sorted(teams,key=str):team_guard(team,shared=read and not actor_scoped)
