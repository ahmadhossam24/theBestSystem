"""Small JSON boundary for Stage 24. CSRF middleware applies even to anonymous login."""
import json
from functools import wraps
from uuid import UUID

from django.core.exceptions import RequestDataTooBig
from django.db import IntegrityError, transaction
from django.http import JsonResponse

from .models import OrganizationState



class Problem(Exception):
    def __init__(self, code, message, status, errors=None, retry=None):
        self.code, self.message, self.status, self.errors, self.retry = code, message, status, errors, retry


def bad(message="Invalid request.", errors=None):
    raise Problem("invalid", message, 400, errors)


def forbidden():
    raise Problem("forbidden", "You are not allowed to do that.", 403)


def missing():
    raise Problem("not_found", "Resource not found.", 404)


def blocked(message):
    raise Problem("blocked", message, 409)


def conflict(message="The resource changed. Refresh and retry."):
    raise Problem("conflict", message, 409)


def unauthorized():
    raise Problem("unauthenticated", "Sign in to continue.", 401)


def problem_response(exc):
    data = {"ok": False, "code": exc.code, "message": exc.message}
    if exc.errors:
        data["errors"] = exc.errors
    r = JsonResponse(data, status=exc.status)
    if exc.retry:
        r["Retry-After"] = str(exc.retry)
    return r


def csrf_failure(request, reason=""):
    return no_store(problem_response(Problem("forbidden", "CSRF verification failed. Refresh and retry.", 403)))


def no_store(response):
    response["Cache-Control"] = "no-store, private"
    response["Vary"] = "Cookie"
    return response


def strict_pairs(pairs):
    obj={}
    for k,v in pairs:
        if k in obj:
            raise ValueError("duplicate JSON key")
        obj[k]=v
    return obj


def reject_constant(value):
    raise ValueError("Non-finite JSON constant")


def object_body(request, allowed=(), required=()):
    if request.content_type != "application/json":
        bad("Use application/json.")
    try:
        data = json.loads(request.body,object_pairs_hook=strict_pairs,parse_constant=reject_constant)
        json.dumps(data,ensure_ascii=False,allow_nan=False).encode("utf-8")
    except (ValueError, UnicodeError, RequestDataTooBig, RecursionError):
        bad("Invalid JSON.")
    if not isinstance(data, dict) or set(data)-set(allowed) or set(required)-set(data):
        bad("Invalid or missing fields.")
    return data


def uuid_value(value):
    if not isinstance(value, str):
        bad("Invalid identifier.")
    try:
        return UUID(value)
    except ValueError:
        bad("Invalid identifier.")


def str_value(value, max_length, field, *, allow_empty=False):
    if not isinstance(value,str) or len(value)>max_length or (not allow_empty and not value) or "\x00" in value or any(0xD800 <= ord(c) <= 0xDFFF for c in value):
        bad("Please fix the highlighted fields.", {field:"Invalid value."})
    return value


def bool_value(value):
    if type(value) is not bool:
        bad("Expected a boolean.")
    return value


def deleted_filter(request):
    v = request.GET.get("deleted", "false")
    if v not in ("true", "false"):
        bad("Invalid deleted filter.")
    return v == "true"


def endpoint(methods, *, authenticated=True, serial=True, team_scoped=False, read=False, actor_scoped=False, work_rate=False):
    def deco(fn):
        @wraps(fn)
        def wrapped(request,*args,**kwargs):
            if request.method not in methods:
                r=problem_response(Problem("method_not_allowed","Method not allowed.",405))
                r["Allow"]=", ".join(methods)
                return no_store(r)
            try:
                if work_rate:
                    from .stage24_auth import require_actor,rate_check
                    rate_actor=require_actor(request)
                    rate_check(request,str(rate_actor.pk),purpose="collaboration",ip_limit=90000,account_limit=1800)
                # Serialize account/org/permission mutations AND current actor checks.
                # Only a short transaction, never hold across external network calls.
                if serial:
                    with transaction.atomic():
                        from .stage26_locks import global_guard,scoped_guards
                        scoped=team_scoped or actor_scoped
                        global_guard(shared=scoped)
                        if not scoped:OrganizationState.objects.select_for_update().get(pk=1)
                        if authenticated:
                            from .stage24_auth import require_actor
                            request.actor = require_actor(request)
                            if scoped:scoped_guards(request.actor,kwargs,actor_scoped=actor_scoped,read=read or request.method=="GET")
                        result = fn(request,*args,**kwargs)
                else:
                    result=fn(request,*args,**kwargs)
                if isinstance(result,JsonResponse):
                    response=result
                else:
                    value,status=result if isinstance(result,tuple) else (result,200)
                    response=JsonResponse({"ok":True,"value":value},status=status)
            except Problem as exc:
                response=problem_response(exc)
            except IntegrityError:
                response=problem_response(Problem("conflict","The change conflicts with existing records.",409))
            return no_store(response)
        return wrapped
    return deco


def unknown_api(request, unmatched=""):
    return no_store(problem_response(Problem("not_found","Resource not found.",404)))
