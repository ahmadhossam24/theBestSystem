"""Small transactional primitives used by future command services, not public APIs."""
import hashlib
import json

from django.db import connection, transaction
from django.db.models import F

from .clock import cairo_window
from .models import (
    CustomerRow, MAX_BIGINT, OrganizationState, OutboxEvent, Role, Stream,
    TableKind, Team, TeamRevision,
)

RESERVATION_TTL_SECONDS = 300
EDIT_TTL_SECONDS = 60


def require_transaction():
    if not connection.in_atomic_block:
        raise RuntimeError("Use this primitive inside the command's outer transaction.")


def allocate_row_numbers(team_id, count):
    """Return one contiguous range; callers insert rows/batch/history in the same atomic block.

    The lock is retained by the outer transaction. A failed import rolls back the
    counter too; previously committed references are never renumbered/reused.
    """
    require_transaction()
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise ValueError("Count must be a positive integer.")
    team = Team.objects.select_for_update().get(pk=team_id, deleted_at__isnull=True)
    last = team.row_high_water
    if count > MAX_BIGINT - last:
        raise OverflowError("Team row-number capacity exhausted.")
    Team.objects.filter(pk=team.pk).update(row_high_water=F("row_high_water") + count)
    return range(last + 1, last + count + 1)


def record_invalidation(*, stream, team_id=None, table_id=None, operation_id=None):
    """Advance one stream and insert the outbox row atomically.

    Stage 26 will publish these durable invalidations after commit. No network
    send happens here. Acquire org/team locks before narrower locks in callers.
    """
    require_transaction()
    if stream == Stream.ORG:
        if team_id is not None or table_id is not None:
            raise ValueError("Org invalidation is unscoped metadata.")
        state = OrganizationState.objects.select_for_update().get(pk=1)
        OrganizationState.objects.filter(pk=1).update(revision=F("revision") + 1)
        next_revision = state.revision + 1
    else:
        if stream not in {Stream.ROWS, Stream.LEASES, Stream.SCHEMA, Stream.ACCESS, Stream.VIEWS} or team_id is None:
            raise ValueError("A valid team revision stream is required.")
        Team.objects.select_for_update().get(pk=team_id)
        state, _ = TeamRevision.objects.get_or_create(team_id=team_id)
        next_revision = getattr(state, stream) + 1
        TeamRevision.objects.filter(team_id=team_id).update(**{stream: F(stream) + 1})
    return OutboxEvent.objects.create(stream=stream, team_id=team_id, table_id=table_id, revision=next_revision, operation_id=operation_id)


def command_fingerprint(validated_command):
    """Hash canonical validated intent; scope, command name, expected versions and values
    must be included by callers. Never fingerprint raw auth/session tokens."""
    encoded = json.dumps(validated_command, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def historical_capabilities(user):
    """Capability only; actual role/scope and active organization checks still required."""
    if not user.is_active or user.deleted_at is not None:
        return {"view": False, "export": False}
    if user.role == Role.DIRECTOR:
        return {"view": True, "export": True}
    if user.role not in {Role.BRANCH_ADMIN, Role.TEAM_ADMIN}:
        return {"view": False, "export": False}
    return {"view": user.historical_view, "export": user.historical_view and user.historical_export}


def active_membership_queryset(table, now):
    """Internal unprojected queryset, NOT an authorized public query service."""
    start, until = cairo_window(now)
    qs = CustomerRow.objects.filter(team_id=table.team_id)
    if table.kind == TableKind.DATASET:
        return qs.filter(
            origin_table_id=table.pk, origin_kind=TableKind.DATASET,
            batch__archived_at__isnull=True, dataset_excluded_at__isnull=True,
            created_at__gte=start, created_at__lt=until,
        )
    return qs.filter(
        general_table_id=table.pk, trash_at__isnull=True,
        general_entered_at__gte=start, general_entered_at__lt=until,
    )


def active_trash_queryset(team_id, now):
    """Both dates must be active; recent Trash can't reveal an old membership."""
    start, until = cairo_window(now)
    return CustomerRow.objects.filter(
        team_id=team_id, trash_at__gte=start, trash_at__lt=until,
        trash_previous_entered_at__gte=start, trash_previous_entered_at__lt=until,
    )
