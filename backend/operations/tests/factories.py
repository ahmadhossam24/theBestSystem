"""Synthetic fixtures only; no production credentials or customer records."""
from datetime import datetime, timezone
from django.db import transaction

from operations.foundation import allocate_row_numbers
from operations.models import (
    Branch, CustomerRow, DataTable, EntrySource, Role, TableKind, Team, UploadBatch,
    User, Provenance, ColumnDefinition, Origin, ColumnType,
)


AT = datetime(2026, 12, 15, 12, tzinfo=timezone.utc)


def organization(suffix="A"):
    branch = Branch.objects.create(name=f"Branch {suffix}")
    team = Team.objects.create(name=f"Team {suffix}", branch=branch)
    director = User.objects.create_user(username=f"director-{suffix}", display_name="Synthetic Director", role=Role.DIRECTOR)
    agent = User.objects.create_user(username=f"agent-{suffix}", display_name="Synthetic Agent", role=Role.AGENT, branch=branch, team=team)
    admin = User.objects.create_user(username=f"admin-{suffix}", display_name="Synthetic Team Admin", role=Role.TEAM_ADMIN, branch=branch, team=team)
    dataset = DataTable.objects.create(team=team, kind=TableKind.DATASET, name="Leads")
    general = DataTable.objects.create(team=team, kind=TableKind.GENERAL, name="Accepted")
    return branch, team, director, agent, admin, dataset, general


def upload(table, actor, at=AT, count=1, provenance=Provenance.IMPORT):
    with transaction.atomic():
        numbers = allocate_row_numbers(table.team_id, count)
        batch = UploadBatch.objects.create(
            team=table.team, origin_table=table, origin_kind=table.kind,
            filename="synthetic.xlsx", uploaded_at=at, uploader=actor,
            uploader_name=actor.display_name, initial_count=count, provenance=provenance,
        )
        rows = [
            CustomerRow.objects.create(
                team=table.team, batch=batch, origin_table=table, origin_kind=table.kind,
                row_number=number, created_at=at,
                general_table=table if table.kind == TableKind.GENERAL else None,
                general_entered_at=at if table.kind == TableKind.GENERAL else None,
                general_entry_source=(EntrySource.CREATED if at else EntrySource.UNKNOWN) if table.kind == TableKind.GENERAL else "",
            )
            for number in numbers
        ]
    return batch, rows


def column(team, key="contactPhone", label="Contact phone", owner=None, **kwargs):
    return ColumnDefinition.objects.create(
        team=team, key=key, label=label, owner_table=owner,
        origin=Origin.CUSTOM if owner else Origin.GLOBAL, value_type=ColumnType.TEXT, **kwargs,
    )
