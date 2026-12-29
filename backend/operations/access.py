"""Server scope and permission helpers; callers use fresh actors under a transaction."""
from django.db.models import Q
from .models import Branch, Team, User, Role, ColumnDefinition, ColumnPermission, ColumnState, PermissionMode

ADMINS = {Role.DIRECTOR, Role.BRANCH_ADMIN, Role.TEAM_ADMIN}
RANK = {r: n for n, r in enumerate((Role.AGENT, Role.SUPER_AGENT, Role.TEAM_ADMIN, Role.BRANCH_ADMIN, Role.DIRECTOR), 1)}


def active_actor(user):
    return bool(user and user.is_active and user.deleted_at is None and (
        user.role == Role.DIRECTOR or (
            user.branch_id and Branch.objects.filter(pk=user.branch_id, deleted_at=None).exists()
            and (user.role == Role.BRANCH_ADMIN or Team.objects.filter(pk=user.team_id, branch_id=user.branch_id, deleted_at=None).exists())
        )
    ))


def teams_for(actor, *, deleted=False):
    qs = Team.objects.all()
    if actor.role == Role.BRANCH_ADMIN:
        qs = qs.filter(branch_id=actor.branch_id)
    elif actor.role != Role.DIRECTOR:
        qs = qs.filter(pk=actor.team_id)
    if deleted:
        return qs.filter(deleted_at__isnull=False)
    return qs.filter(deleted_at=None, branch__deleted_at=None)


def users_for(actor):
    if actor.role == Role.DIRECTOR:
        return User.objects.all()
    if actor.role == Role.BRANCH_ADMIN:
        return User.objects.filter(branch_id=actor.branch_id)
    if actor.role == Role.TEAM_ADMIN:
        return User.objects.filter(team_id=actor.team_id)
    return User.objects.none()


def may_place(actor, role, branch_id, team_id):
    if actor.role == Role.DIRECTOR:
        return True
    if actor.role not in ADMINS or RANK[role] >= RANK[actor.role]:
        return False
    return (branch_id == actor.branch_id if actor.role == Role.BRANCH_ADMIN else team_id == actor.team_id)


def manages(actor, target):
    return actor.pk != target.pk and may_place(actor, target.role, target.branch_id, target.team_id)


def bucket_columns(table):
    return ColumnDefinition.objects.filter(team=table.team, state=ColumnState.ACTIVE).filter(
        Q(owner_table=table) | Q(owner_table__isnull=True, applies_to__in=["all", table.kind])
    ).order_by("position", "id")


def modes_for(actor, table, columns):
    # Custom columns always use their immutable owner bucket, even in a later
    # general-table projection. Shared columns use the displayed table bucket.
    if actor.role != Role.AGENT:
        return {c.pk: PermissionMode.READ if c.read_only or c.computed else PermissionMode.EDIT for c in columns}
    buckets = {c.owner_table_id or table.pk for c in columns}
    settings = ColumnPermission.objects.filter(team=table.team, table_id__in=buckets).filter(
        Q(agent=None) | Q(agent=actor))
    lookup = {(p.table_id, p.column_id, p.agent_id): p.mode for p in settings}
    result = {}
    for c in columns:
        b = c.owner_table_id or table.pk
        mode = lookup.get((b,c.pk,actor.pk), lookup.get((b,c.pk,None), PermissionMode.READ))
        result[c.pk] = PermissionMode.READ if mode == PermissionMode.EDIT and (c.read_only or c.computed) else mode
    return result


def table_visible(actor, columns, modes):
    return actor.role != Role.AGENT or any(not c.computed and modes[c.pk] != PermissionMode.HIDDEN for c in columns)
