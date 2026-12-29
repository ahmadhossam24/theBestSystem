"""Django session security. Account identity never comes from JSON or localStorage."""
from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import authenticate, login as django_login, logout as django_logout
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.middleware.csrf import get_token
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .access import active_actor
from .foundation import historical_capabilities, record_invalidation
from .models import AuditEvent, LoginRateBucket, OrganizationState, Role, Stream, User, WorkSession, username_key
from .stage24_http import endpoint, object_body, str_value, Problem, bad, unauthorized, blocked, problem_response

WINDOW = 900
SESSION_AGE = settings.SESSION_COOKIE_AGE


def digest(kind, value):
    return salted_hmac("operations.stage24."+kind, value, algorithm="sha256").hexdigest()


def rate_check(request, username=None, *, purpose="login", ip_limit=60, account_limit=10):
    # Own transaction: an unsuccessful credential check must NOT roll back counters.
    now=timezone.now()
    keys=[(digest(purpose+":ip", request.META.get("REMOTE_ADDR","unknown")),ip_limit)]
    if username is not None:
        keys.append((digest(purpose+":account",username_key(username)),account_limit))
    denied=False
    with transaction.atomic():
        # IP first: requests rejected by the IP limit cannot create new account
        # buckets indefinitely. All callers use this same lock ordering.
        for key,limit in keys:
            bucket,_=LoginRateBucket.objects.select_for_update().get_or_create(key=key,defaults={"window_start":now})
            if bucket.window_start <= now-timedelta(seconds=WINDOW):
                bucket.window_start=now
                bucket.count=0
            if bucket.count>=limit:
                denied=True
                break
            bucket.count+=1
            bucket.save(update_fields=["window_start","count"])
    if denied:
        raise Problem("rate_limited","Too many attempts. Try again later.",429,retry=WINDOW)


def public_user(u):
    return {"id":str(u.pk),"username":u.username,"displayName":u.display_name,"name":u.display_name,
            "role":u.role,"branchId":str(u.branch_id) if u.branch_id else None,
            "teamId":str(u.team_id) if u.team_id else None,"createdAt":u.date_joined.isoformat(),
            "updatedAt":u.updated_at.isoformat(),"deletedAt":u.deleted_at.isoformat() if u.deleted_at else None,
            "historicalAccess":historical_capabilities(u),"authRevision":str(u.auth_revision)}


def audit(actor, kind, target_type, target_id, *, branch_id=None, team_id=None, details=None, op=None):
    return AuditEvent.objects.create(actor=actor,actor_name=actor.display_name if actor else "",
        type=kind,target_type=target_type,target_id=target_id,branch_id=branch_id,team_id=team_id,
        details=details or {},operation_id=op or uuid4())


def revoke_user(user):
    WorkSession.objects.filter(actor=user,revoked_at=None).update(revoked_at=timezone.now())
    user.auth_revision+=1
    from .stage26_work import release_session_work
    release_session_work(actor_id=user.pk)


def session_actor(request):
    if not request.user.is_authenticated or not request.session.session_key:
        return None
    u=User.objects.filter(pk=request.user.pk).first()
    if not active_actor(u) or request.session.get("ops_auth_revision")!=str(u.auth_revision):
        return None
    if not WorkSession.objects.filter(actor=u,session_digest=digest("session",request.session.session_key),
            revoked_at=None,expires_at__gt=timezone.now()).exists():
        return None
    return u


def require_actor(request):
    u=session_actor(request)
    if not u:
        unauthorized()
    return u


def password_valid(password, user):
    password=str_value(password,128,"password")
    try:
        validate_password(password,user=user)
    except ValidationError as e:
        bad("Please choose a stronger password.", {"password":" ".join(e.messages)})
    return password


def bootstrap_director(username,display_name,password):
    from .stage24_org import validated_username, display_name_value
    with transaction.atomic():
        from .stage26_locks import global_guard
        global_guard()
        OrganizationState.objects.select_for_update().get(pk=1)
        if User.objects.exists():
            blocked("The system is already set up.")
        u=User(username=validated_username(username),display_name=display_name_value(display_name,username),role=Role.DIRECTOR)
        u.set_password(password_valid(password,u))
        u.save()
        audit(u,"user.create","user",u.pk,details={"firstDirector":True})
        record_invalidation(stream=Stream.ORG)
        return u


@endpoint(["GET"],authenticated=False,serial=False)
def bootstrap_status(request):
    rate_check(request,purpose="bootstrap-status",ip_limit=120)
    return {"needsFirstRun":not User.objects.exists(),"method":"management-command"}


@endpoint(["GET"],authenticated=False,serial=False)
def csrf(request):
    return {"csrfToken":get_token(request)}


@endpoint(["POST"],authenticated=False,serial=False)
def login(request):
    d=object_body(request,["username","password"],["username","password"])
    username=str_value(d["username"],150,"username")
    password=str_value(d["password"],128,"password")
    rate_check(request,username)
    with transaction.atomic():
        from .stage26_locks import global_guard
        global_guard()
        OrganizationState.objects.select_for_update().get(pk=1)
        u=authenticate(request,username=username,password=password)
        if not active_actor(u):
            return problem_response(Problem("unauthenticated","Wrong username or password.",401))
        if request.session.session_key:
            old_digest=digest("session",request.session.session_key)
            WorkSession.objects.filter(session_digest=old_digest,revoked_at=None).update(revoked_at=timezone.now())
            from .stage26_work import release_session_work
            release_session_work(session_digest=old_digest)
        request.session.flush()
        django_login(request,u)
        request.session.set_expiry(SESSION_AGE)
        request.session["ops_auth_revision"]=str(u.auth_revision)
        now=timezone.now()
        WorkSession.objects.create(actor=u,session_digest=digest("session",request.session.session_key),
            created_at=now,expires_at=now+timedelta(seconds=SESSION_AGE))
        audit(u,"auth.login","user",u.pk,branch_id=u.branch_id,team_id=u.team_id)
        return public_user(u)


@endpoint(["GET"])
def me(request):
    return public_user(request.actor)


@endpoint(["POST"],authenticated=False)
def logout(request):
    object_body(request)
    u=session_actor(request)
    if request.session.session_key:
        old_digest=digest("session",request.session.session_key)
        WorkSession.objects.filter(session_digest=old_digest,revoked_at=None).update(revoked_at=timezone.now())
        from .stage26_work import release_session_work
        release_session_work(session_digest=old_digest)
    if u:
        audit(u,"auth.logout","user",u.pk,branch_id=u.branch_id,team_id=u.team_id)
    django_logout(request)
    return {"signedOut":True}
