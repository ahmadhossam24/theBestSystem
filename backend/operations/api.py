"""Public liveness/readiness and shared DRF result helpers."""
from django.db import connection, DatabaseError
from django.db.migrations.recorder import MigrationRecorder
from rest_framework.decorators import api_view, permission_classes, authentication_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import exception_handler


def success(value, status=200):
    return Response({"ok": True, "value": value}, status=status)


def failure(code, message, status, errors=None):
    payload = {"ok": False, "code": code, "message": message}
    if errors is not None:
        payload["errors"] = errors
    return Response(payload, status=status)


def error_handler(exc, context):
    response = exception_handler(exc, context)
    if response is None:
        return None  # Unexpected exceptions go to Django logging/500 handler, not client internals.
    code, message = {
        400: ("invalid", "Invalid request."),
        401: ("unauthenticated", "Sign in to continue."),
        403: ("forbidden", "You are not allowed to do that."),
        404: ("not_found", "Resource not found."),
        405: ("method_not_allowed", "Method not allowed."),
        409: ("conflict", "The resource changed. Refresh and retry."),
        423: ("locked", "Finish active work first."),
        429: ("rate_limited", "Try again later."),
        503: ("unavailable", "Service temporarily unavailable."),
    }.get(response.status_code, ("error", "Request failed."))
    response.data = {"ok": False, "code": code, "message": message}
    return response


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def health(request):
    return success({"service": "operations", "stage": 25, "status": "ok"})


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def ready(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        if ("operations", "0004_customerrow_row_dataset_number_ix_and_more") not in MigrationRecorder(connection).applied_migrations():
            return failure("unavailable", "Database schema is not ready.", 503)
    except DatabaseError:
        return failure("unavailable", "Database is not ready.", 503)
    return success({"database": "ready", "schema": "stage25"})
