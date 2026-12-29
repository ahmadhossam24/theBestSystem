"""Authenticated organization commands; lock ordering begins with OrganizationState."""
import unicodedata
from uuid import uuid4

from django.db.models import Q
from django.utils import timezone

from .access import ADMINS,RANK,teams_for,users_for,may_place,manages
from .foundation import record_invalidation, command_fingerprint
from .models import (Branch, Team, User, Role, Stream, ColumnPermission, CustomerRow,
                     CustomerCell, DataTable, UploadBatch, CommandReceipt)
from .stage24_auth import audit,public_user,password_valid,revoke_user,rate_check
from .stage24_http import (endpoint,object_body,uuid_value,str_value,bool_value,deleted_filter,
                           bad,blocked,conflict,forbidden,missing,Problem,problem_response)


def valid_text(s):
    return not any(unicodedata.category(c) in {"Cs","Cc"} for c in s)


def validated_username(value):
    s=unicodedata.normalize("NFKC",str_value(value,150,"username")).strip()
    if not 3<=len(s)<=32 or not all(c in "._-" or unicodedata.category(c)[0] in "LN" for c in s):
        bad("Please fix the highlighted fields.",{"username":"Use 3–32 letters, numbers, dots, dashes or underscores."})
    return s


def name_value(value):
    s=" ".join(unicodedata.normalize("NFKC",str_value(value,180,"name")).split())
    if not 1<=len(s)<=60 or not valid_text(s):
        bad("Please fix the highlighted fields.",{"name":"Use 1–60 characters."})
    return s


def display_name_value(value, fallback):
    s=" ".join(unicodedata.normalize("NFKC",str_value(value,180,"displayName",allow_empty=True)).split())
    if len(s)>60 or not valid_text(s):
        bad("Please fix the highlighted fields.",{"displayName":"Use at most 60 characters."})
    return s or fallback


def user_team_ids(user):
    if user.role==Role.BRANCH_ADMIN:
        return list(Team.objects.filter(branch_id=user.branch_id,deleted_at=None).values_list("pk",flat=True))
    return [user.team_id]


def replay_receipt(actor, op, command, intent):
    fp=command_fingerprint(intent)
    r=CommandReceipt.objects.filter(actor=actor,operation_id=op).first()
    if r and (r.command!=command or r.fingerprint!=fp):
        conflict("Operation ID was already used for different intent.")
    return r,fp


def save_receipt(actor, op, command, fingerprint, team_id=None):
    CommandReceipt.objects.create(actor=actor,operation_id=op,command=command,fingerprint=fingerprint,team_id=team_id)


def change(actor, kind, obj, *, details=None, teams=(), op=None):
    op=op or uuid4()
    branch_id=obj.pk if isinstance(obj,Branch) else obj.branch_id
    team_id=obj.pk if isinstance(obj,Team) else getattr(obj,"team_id",None)
    audit(actor,kind, "branch" if isinstance(obj,Branch) else "team" if isinstance(obj,Team) else "user",
        obj.pk,branch_id=branch_id,team_id=team_id,details=details,op=op)
    record_invalidation(stream=Stream.ORG,operation_id=op)
    for tid in sorted(set(t for t in teams if t),key=str):
        record_invalidation(stream=Stream.ACCESS,team_id=tid,operation_id=op)


def named_dto(obj):
    v={"id":str(obj.pk),"name":obj.name,"createdAt":obj.created_at.isoformat(),
       "updatedAt":obj.updated_at.isoformat(),"deletedAt":obj.deleted_at.isoformat() if obj.deleted_at else None}
    if isinstance(obj,Team):
        v.update(branchId=str(obj.branch_id),branchName=obj.branch.name)
    return v


def lookup(qs,pk):
    obj=qs.filter(pk=pk).first()
    if obj is None:
        missing()
    return obj


def check_lifecycle(obj,restore):
    if (obj.deleted_at is not None)!=restore:
        missing()


def active_name_conflict(qs,obj,name):
    if qs.filter(deleted_at=None,name__iexact=name).exclude(pk=obj.pk).exists():
        conflict("An active record already uses this name.")


def admin(actor):
    if actor.role not in ADMINS:
        forbidden()


def director(actor):
    if actor.role!=Role.DIRECTOR:
        forbidden()


def branch_scope(actor):
    if actor.role==Role.DIRECTOR:
        return Branch.objects.all()
    if actor.role==Role.BRANCH_ADMIN:
        return Branch.objects.filter(pk=actor.branch_id)
    return Branch.objects.none()


def team_manage_scope(actor):
    if actor.role==Role.DIRECTOR:
        return Team.objects.all()
    if actor.role==Role.BRANCH_ADMIN:
        return Team.objects.filter(branch_id=actor.branch_id)
    forbidden()


@endpoint(["GET","POST"])
def branches(request):
    a=request.actor
    if request.method=="GET":
        return [named_dto(b) for b in branch_scope(a).filter(deleted_at__isnull=not deleted_filter(request)).order_by("name","pk")]
    director(a)
    d=object_body(request,["name"],["name"])
    b=Branch(name=name_value(d["name"]))
    active_name_conflict(Branch.objects.all(),b,b.name)
    b.save()
    change(a,"branch.create",b)
    return named_dto(b),201


@endpoint(["PATCH"])
def branch_detail(request,pk):
    a=request.actor
    director(a)
    b=lookup(Branch.objects.filter(deleted_at=None),pk)
    d=object_body(request,["name"],["name"])
    b.name=name_value(d["name"])
    active_name_conflict(Branch.objects.all(),b,b.name)
    b.save()
    change(a,"branch.edit",b)
    return named_dto(b)


@endpoint(["POST"])
def branch_lifecycle(request,pk,action):
    director(request.actor)
    object_body(request)
    b=lookup(Branch.objects.all(),pk); restore=action=="restore"
    check_lifecycle(b,restore)
    if restore:
        active_name_conflict(Branch.objects.all(),b,b.name)
        b.deleted_at=None
    else:
        if Team.objects.filter(branch=b,deleted_at=None).exists() or User.objects.filter(branch=b,deleted_at=None).exists():
            blocked("This branch still has active teams or users.")
        b.deleted_at=timezone.now()
    b.save()
    change(request.actor,"branch."+action,b)
    return named_dto(b)


@endpoint(["GET","POST"])
def teams(request):
    a=request.actor
    if request.method=="GET":
        qs=teams_for(a,deleted=deleted_filter(request))
        if "branchId" in request.GET:
            qs=qs.filter(branch_id=uuid_value(request.GET["branchId"]))
        return [named_dto(t) for t in qs.select_related("branch").order_by("name","pk")]
    if a.role not in {Role.DIRECTOR,Role.BRANCH_ADMIN}:
        forbidden()
    d=object_body(request,["name","branchId"],["name","branchId"])
    b=lookup(branch_scope(a).filter(deleted_at=None),uuid_value(d["branchId"]))
    t=Team(branch=b,name=name_value(d["name"]))
    active_name_conflict(Team.objects.filter(branch=b),t,t.name)
    t.save()
    change(a,"team.create",t,teams=[t.pk])
    return named_dto(t),201


@endpoint(["PATCH"])
def team_detail(request,pk):
    a=request.actor
    t=lookup(team_manage_scope(a).filter(deleted_at=None,branch__deleted_at=None),pk)
    d=object_body(request,["name"],["name"])
    t.name=name_value(d["name"])
    active_name_conflict(Team.objects.filter(branch=t.branch),t,t.name)
    t.save()
    change(a,"team.edit",t)
    return named_dto(t)


@endpoint(["POST"])
def team_lifecycle(request,pk,action):
    a=request.actor
    t=lookup(team_manage_scope(a),pk)
    object_body(request)
    restore=action=="restore"
    check_lifecycle(t,restore)
    if restore:
        if t.branch.deleted_at:
            blocked("Restore the branch first.")
        active_name_conflict(Team.objects.filter(branch=t.branch),t,t.name)
        t.deleted_at=None
    else:
        if User.objects.filter(team=t,deleted_at=None).exists():
            blocked("This team still has active users.")
        if CustomerRow.objects.filter(team=t).exists() or UploadBatch.objects.filter(team=t).exists():
            blocked("This team still has retained data, including archived records.")
        t.deleted_at=timezone.now()
    t.save()
    change(a,"team."+action,t,teams=[t.pk])
    return named_dto(t)


def role_value(v):
    if not isinstance(v,str) or v not in Role.values:
        bad("Choose a role.",{"role":"Invalid role."})
    return v


def placement(actor,role,d,old=None):
    branch_id=d.get("branchId",str(old.branch_id) if old and old.branch_id else None)
    team_id=d.get("teamId",str(old.team_id) if old and old.team_id else None)
    if role==Role.DIRECTOR:
        b,t=None,None
    elif role==Role.BRANCH_ADMIN:
        if actor.role!=Role.DIRECTOR:
            forbidden()
        b=lookup(Branch.objects.filter(deleted_at=None),uuid_value(branch_id))
        t=None
    else:
        t=lookup(teams_for(actor),uuid_value(team_id))
        b=t.branch
        if "branchId" in d and d["branchId"] is not None and uuid_value(d["branchId"])!=b.pk:
            bad("Team and branch do not match.")
    if not may_place(actor,role,b.pk if b else None,t.pk if t else None):
        forbidden()
    return b,t


def check_username_available(u,username):
    from .models import username_key
    if User.objects.filter(username_key=username_key(username)).exclude(pk=u.pk).exists():
        conflict("That username is already taken, including deleted users.")


def user_target(actor,pk,*,deleted=False,own=False):
    admin(actor)
    u=lookup(users_for(actor).filter(deleted_at__isnull=not deleted),pk)
    if not manages(actor,u) and not (own and actor.role==Role.DIRECTOR and actor.pk==u.pk):
        forbidden()
    return u


@endpoint(["GET","POST"])
def users(request):
    a=request.actor
    admin(a)
    if request.method=="GET":
        qs=users_for(a).filter(deleted_at__isnull=not deleted_filter(request))
        for param,field in (("branchId","branch_id"),("teamId","team_id")):
            if param in request.GET:
                qs=qs.filter(**{field:uuid_value(request.GET[param])})
        if "role" in request.GET:
            qs=qs.filter(role=role_value(request.GET["role"]))
        return [public_user(u) for u in sorted(qs,key=lambda u:(-RANK[u.role],u.display_name.lower(),str(u.pk)))]
    d=object_body(request,["username","displayName","password","role","branchId","teamId"],["username","password","role"])
    role=role_value(d["role"])
    if a.role!=Role.DIRECTOR and RANK[role]>=RANK[a.role]:
        forbidden()
    b,t=placement(a,role,d)
    username=validated_username(d["username"])
    u=User(username=username,display_name=display_name_value(d.get("displayName",""),username),role=role,branch=b,team=t,created_by=a)
    check_username_available(u,username)
    u.set_password(password_valid(d["password"],u))
    u.save()
    change(a,"user.create",u,teams=user_team_ids(u))
    return public_user(u),201


@endpoint(["PATCH"])
def user_detail(request,pk):
    a=request.actor
    u=user_target(a,pk,own=True)
    d=object_body(request,["username","displayName","role","branchId","teamId"])
    edit_op=uuid4()
    previous=(u.role,u.branch_id,u.team_id)
    previous_teams=user_team_ids(u)
    role=role_value(d.get("role",u.role))
    if u.pk==a.pk and role!=u.role:
        forbidden()
    if set(d)&{"role","branchId","teamId"}:
        b,t=placement(a,role,d,u)
        u.role,u.branch,u.team=role,b,t
    if "username" in d:
        username=validated_username(d["username"])
        check_username_available(u,username)
        # Preserve all retained fixed Agent assignments atomically. The helper
        # refuses cross-scope, old unauthorized, or actively leased records.
        from .stage25_lifecycle import rename_assignments
        rename_assignments(a,u.username,username,edit_op)
        u.username=username
    if "displayName" in d:
        u.display_name=display_name_value(d["displayName"],u.username)
    moved=previous!=(u.role,u.branch_id,u.team_id)
    if moved:
        if previous[0]==Role.DIRECTOR and u.role!=Role.DIRECTOR and User.objects.filter(role=Role.DIRECTOR,is_active=True,deleted_at=None).count()<=1:
            blocked("There must always be a director.")
        ColumnPermission.objects.filter(agent=u).delete()
        u.historical_view=u.historical_export=False
        revoke_user(u)
    u.save()
    change(a,"user.edit",u,details={"placementChanged":moved},teams=previous_teams+user_team_ids(u),op=edit_op)
    return public_user(u)


@endpoint(["POST"])
def user_lifecycle(request,pk,action):
    a=request.actor
    object_body(request)
    restore=action=="restore"
    u=user_target(a,pk,deleted=restore)
    if restore:
        if u.branch_id and u.branch.deleted_at or u.team_id and u.team.deleted_at:
            blocked("Restore the user's branch and team first.")
        u.deleted_at=None
        u.is_active=True
    else:
        if u.role==Role.DIRECTOR and User.objects.filter(role=Role.DIRECTOR,is_active=True,deleted_at=None).count()<=1:
            blocked("There must always be a director.")
        u.deleted_at=timezone.now()
        u.is_active=False
    revoke_user(u)
    u.save()
    change(a,"user."+action,u,teams=user_team_ids(u))
    return public_user(u)


@endpoint(["POST"])
def password(request,pk):
    a=request.actor
    u=user_target(a,pk,own=True)
    d=object_body(request,["password","currentPassword"],["password","currentPassword"])
    current=str_value(d["currentPassword"],128,"currentPassword")
    # Counts committed on an incorrect reauthentication; no password in audit.
    rate_check(request,a.username,purpose="password-reset")
    if not a.check_password(current):
        return problem_response(Problem("forbidden","Current password is incorrect.",403))
    u.set_password(password_valid(d["password"],u))
    revoke_user(u)
    u.save()
    change(a,"user.resetPassword",u,teams=user_team_ids(u))
    return public_user(u)


@endpoint(["PATCH"])
def historical(request,pk):
    a=request.actor
    director(a)
    u=user_target(a,pk)
    if u.role not in {Role.BRANCH_ADMIN,Role.TEAM_ADMIN}:
        bad("Only branch and team admins receive historical grants.")
    d=object_body(request,["view","export","operationId"],["view","export"])
    view,export=bool_value(d["view"]),bool_value(d["export"])
    if export and not view:
        bad("Historical export requires historical viewing.")
    op=uuid_value(d["operationId"]) if "operationId" in d else uuid4()
    receipt,fp=replay_receipt(a,op,"user.historicalAccess",{"user":str(u.pk),"view":view,"export":export})
    if receipt:
        if (u.historical_view,u.historical_export)!=(view,export):
            conflict("The historical grants changed after the original command.")
        return public_user(u)
    u.historical_view,u.historical_export=view,export
    u.save()
    change(a,"user.historicalAccess",u,details={"view":view,"export":export},teams=user_team_ids(u),op=op)
    save_receipt(a,op,"user.historicalAccess",fp,u.team_id)
    return public_user(u)


@endpoint(["GET"])
def agents(request,team_id):
    t=lookup(teams_for(request.actor),team_id)
    return [{"id":str(u.pk),"name":u.display_name,"username":u.username,"role":u.role}
            for u in User.objects.filter(team=t,role__in=[Role.AGENT,Role.SUPER_AGENT],deleted_at=None,is_active=True).order_by("display_name","pk")]


@endpoint(["GET"])
def audit_list(request):
    a=request.actor
    admin(a)
    from .models import AuditEvent
    qs=AuditEvent.objects.filter(type__in=[
        "auth.login","auth.logout","branch.create","branch.edit","branch.delete","branch.restore",
        "team.create","team.edit","team.delete","team.restore","user.create","user.edit","user.delete",
        "user.restore","user.resetPassword","user.historicalAccess","permissions.update",
        "table.create","table.update","table.delete","table.restore","column.create","column.update","column.delete","column.restore","column.purge",
        "row.undo","rows.import","rows.transfer","rows.trash","rows.bulk","dataset.archiveRows","dataset.restoreRows","dataset.archiveBatches","dataset.restoreBatches","trash.restore","view.publish","view.clear"])
    if a.role==Role.BRANCH_ADMIN:
        qs=qs.filter(branch_id=a.branch_id)
    elif a.role==Role.TEAM_ADMIN:
        qs=qs.filter(team_id=a.team_id)
    try:
        limit=int(request.GET.get("limit",200))
    except ValueError:
        bad("Invalid limit.")
    if not 1<=limit<=200:
        bad("Limit must be 1–200.")
    return [{"id":str(e.pk),"at":e.at.isoformat(),"byId":str(e.actor_id) if e.actor_id else None,
             "byName":e.actor_name,"type":e.type,"targetType":e.target_type,"targetId":str(e.target_id) if e.target_id else None,
             "branchId":str(e.branch_id) if e.branch_id else None,"teamId":str(e.team_id) if e.team_id else None}
            for e in qs.order_by("-at","-pk")[:limit]]
