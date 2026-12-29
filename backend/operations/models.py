"""Operations database models. Business services use scope-checked API transactions.

PostgreSQL-specific cross-scope constraints live in migration 0002.
Use service transactions for writes; model.save() alone is not authorization.
"""
import unicodedata
import uuid

from django.contrib.auth.models import AbstractUser, UserManager
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone

P = models.PROTECT
MAX_BIGINT = 2**63 - 1


def clean_name(value):
    return " ".join(unicodedata.normalize("NFKC", value or "").split())


def username_key(value):
    return unicodedata.normalize("NFKC", value or "").strip().lower()


class Role(models.TextChoices):
    DIRECTOR = "director", "Director"
    BRANCH_ADMIN = "branchAdmin", "Branch admin"
    TEAM_ADMIN = "teamAdmin", "Team admin"
    SUPER_AGENT = "superAgent", "Super agent"
    AGENT = "agent", "Agent"


class TableKind(models.TextChoices):
    DATASET = "dataset", "Dataset"
    GENERAL = "general", "General"


class Origin(models.TextChoices):
    FIXED = "fixed", "Fixed"
    GLOBAL = "global", "Shared team column"
    CUSTOM = "custom", "Table column"


class ColumnType(models.TextChoices):
    TEXT = "text", "Text"
    DATE = "date", "Date"
    CHOICES = "choices", "Choices"


class ColumnState(models.TextChoices):
    ACTIVE = "active", "Active"
    DELETED = "deleted", "Recoverable"
    PURGED = "purged", "Purged key tombstone"


class EntrySource(models.TextChoices):
    CREATED = "created", "Direct import"
    TRANSFER = "transfer", "Transfer"
    HISTORY = "history", "Verified legacy history"
    RESTORED = "restored", "Restored membership"
    UNKNOWN = "unknown", "Unverified legacy date"


class Provenance(models.TextChoices):
    IMPORT = "import", "Import"
    LEGACY_OPERATION = "legacy-operation", "Verified legacy operation"
    INFERRED = "inferred", "Inferred legacy batch"


class PermissionMode(models.TextChoices):
    HIDDEN = "hidden", "Hidden"
    READ = "read", "Read only"
    EDIT = "edit", "Editable"


class LeaseKind(models.TextChoices):
    RESERVATION = "reservation", "Reservation"
    EDIT = "edit", "Edit lock"


class Stream(models.TextChoices):
    ROWS = "rows", "Rows"
    LEASES = "leases", "Leases"
    SCHEMA = "schema", "Schema"
    ACCESS = "access", "Access"
    VIEWS = "views", "Views"
    ORG = "org", "Organization"


class Identity(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    class Meta:
        abstract = True


class Named(Identity):
    name = models.CharField(max_length=60)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        self.name = clean_name(self.name)
        super().save(*args, **kwargs)


class Branch(Named):
    class Meta:
        constraints = [
            models.CheckConstraint(condition=~Q(name=""), name="branch_nonempty_name"),
            models.UniqueConstraint(Lower("name"), condition=Q(deleted_at__isnull=True), name="branch_active_name"),
        ]


class Team(Named):
    branch = models.ForeignKey(Branch, on_delete=P, related_name="teams")
    row_high_water = models.PositiveBigIntegerField(default=0, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=~Q(name=""), name="team_nonempty_name"),
            models.UniqueConstraint(Lower("name"), "branch", condition=Q(deleted_at__isnull=True), name="team_active_name"),
            models.UniqueConstraint(fields=["id", "branch"], name="team_id_branch_uk"),
        ]
        indexes = [models.Index(fields=["branch", "deleted_at"], name="team_branch_active_ix")]


class OperationsUserManager(UserManager):
    def get_by_natural_key(self, username):
        return self.get(username_key=username_key(username))

    def create_superuser(self, username, email=None, password=None, **extra_fields):
        # Administrative framework privilege is not automatically granted to business directors.
        # The CLI superuser, if explicitly created, must have a valid director placement.
        extra_fields.setdefault("role", Role.DIRECTOR)
        if extra_fields["role"] != Role.DIRECTOR:
            raise ValueError("A CLI superuser must have director placement.")
        return super().create_superuser(username, email, password, **extra_fields)


class User(AbstractUser):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    username_key = models.CharField(max_length=150, unique=True, editable=False)
    display_name = models.CharField(max_length=60)
    role = models.CharField(max_length=16, choices=Role.choices, default=Role.AGENT)
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=P, related_name="users")
    team = models.ForeignKey(Team, null=True, blank=True, on_delete=P, related_name="users")
    historical_view = models.BooleanField(default=False)
    historical_export = models.BooleanField(default=False)
    deleted_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    auth_revision = models.PositiveBigIntegerField(default=0)
    created_by = models.ForeignKey("self", null=True, blank=True, on_delete=P, related_name="created_users")
    objects = OperationsUserManager()

    def save(self, *args, **kwargs):
        self.username = unicodedata.normalize("NFKC", self.username).strip()
        self.username_key = username_key(self.username)
        if not self.display_name:
            self.display_name = self.username
        if kwargs.get("update_fields") is not None and "username" in kwargs["update_fields"]:
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {"username_key"}
        super().save(*args, **kwargs)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=~Q(username_key=""), name="user_nonempty_key"),
            models.CheckConstraint(condition=(
                Q(role=Role.DIRECTOR, branch__isnull=True, team__isnull=True)
                | Q(role=Role.BRANCH_ADMIN, branch__isnull=False, team__isnull=True)
                | Q(role__in=[Role.TEAM_ADMIN, Role.SUPER_AGENT, Role.AGENT], branch__isnull=False, team__isnull=False)
            ), name="user_role_placement"),
            models.CheckConstraint(condition=Q(historical_export=False) | Q(historical_view=True), name="user_export_needs_view"),
            models.CheckConstraint(condition=Q(role__in=[Role.BRANCH_ADMIN, Role.TEAM_ADMIN]) | Q(historical_view=False, historical_export=False), name="user_historical_grant_role"),
            models.CheckConstraint(condition=Q(deleted_at__isnull=True) | Q(is_active=False), name="user_deleted_inactive"),
            models.UniqueConstraint(fields=["id", "team"], name="user_id_team_uk"),
        ]
        indexes = [
            models.Index(fields=["branch", "role", "deleted_at"], name="user_branch_role_ix"),
            models.Index(fields=["team", "role", "deleted_at"], name="user_team_role_ix"),
        ]


class OrganizationState(models.Model):
    """Singleton lock/revision row for bootstrap and rank/last-director changes."""
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    revision = models.PositiveBigIntegerField(default=0)
    class Meta:
        constraints = [models.CheckConstraint(condition=Q(id=1), name="org_singleton")]


class DataTable(Named):
    team = models.ForeignKey(Team, on_delete=P, related_name="tables")
    kind = models.CharField(max_length=8, choices=TableKind.choices)
    schema_revision = models.PositiveBigIntegerField(default=0)
    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=TableKind.values), name="table_kind_valid"),
            models.CheckConstraint(condition=~Q(name=""), name="table_nonempty_name"),
            models.UniqueConstraint(Lower("name"), "team", condition=Q(deleted_at__isnull=True), name="table_active_name"),
            models.UniqueConstraint(fields=["id", "team"], name="table_id_team_uk"),
            models.UniqueConstraint(fields=["id", "team", "kind"], name="table_id_team_kind_uk"),
        ]
        indexes = [models.Index(fields=["team", "kind", "deleted_at"], name="table_team_kind_ix")]


class ColumnDefinition(Identity):
    team = models.ForeignKey(Team, on_delete=P)
    owner_table = models.ForeignKey(DataTable, null=True, blank=True, on_delete=P)
    key = models.CharField(max_length=120)
    label = models.CharField(max_length=120)
    origin = models.CharField(max_length=8, choices=Origin.choices)
    value_type = models.CharField(max_length=8, choices=ColumnType.choices)
    options = models.JSONField(default=list)
    position = models.PositiveIntegerField(default=0)
    # Computed system columns (datasetType, @currentDestination, uploadDate) are projected,
    # never arbitrary editable/persisted customer cell values.
    read_only = models.BooleanField(default=False)
    computed = models.BooleanField(default=False)
    applies_to = models.CharField(max_length=8, choices=[("all", "All"), *TableKind.choices], default="all")
    state = models.CharField(max_length=8, choices=ColumnState.choices, default=ColumnState.ACTIVE)
    deleted_at = models.DateTimeField(null=True, blank=True)
    purged_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=(Q(origin__in=[Origin.FIXED, Origin.GLOBAL], owner_table__isnull=True) | Q(origin=Origin.CUSTOM, owner_table__isnull=False)), name="column_owner_origin"),
            models.CheckConstraint(condition=Q(value_type__in=ColumnType.values), name="column_type_valid"),
            models.CheckConstraint(condition=Q(applies_to__in=["all", *TableKind.values]), name="column_applies_valid"),
            models.CheckConstraint(condition=Q(computed=False) | Q(origin=Origin.FIXED, read_only=True), name="computed_fixed_readonly"),
            models.CheckConstraint(condition=~Q(key="") & ~Q(label=""), name="column_key_label_nonempty"),
            models.CheckConstraint(condition=(
                Q(state=ColumnState.ACTIVE, deleted_at__isnull=True, purged_at__isnull=True)
                | Q(state=ColumnState.DELETED, deleted_at__isnull=False, purged_at__isnull=True)
                | Q(state=ColumnState.PURGED, deleted_at__isnull=False, purged_at__isnull=False)
            ), name="column_lifecycle_valid"),
            models.CheckConstraint(condition=~Q(origin=Origin.FIXED) | Q(state=ColumnState.ACTIVE), name="column_fixed_not_deleted"),
            models.UniqueConstraint(fields=["team", "key"], condition=Q(owner_table__isnull=True), name="column_shared_key_uk"),
            models.UniqueConstraint(fields=["owner_table", "key"], condition=Q(owner_table__isnull=False), name="column_custom_key_uk"),
            models.UniqueConstraint(Lower("label"), "team", condition=Q(owner_table__isnull=True, state=ColumnState.ACTIVE), name="column_shared_label_uk"),
            models.UniqueConstraint(Lower("label"), "owner_table", condition=Q(owner_table__isnull=False, state=ColumnState.ACTIVE), name="column_custom_label_uk"),
            models.UniqueConstraint(fields=["id", "team"], name="column_id_team_uk"),
        ]
        indexes = [models.Index(fields=["team", "owner_table", "state", "position"], name="column_order_ix")]


class ColumnPermission(Identity):
    """Null agent = team default; agent-specific setting wins, else default read."""
    team = models.ForeignKey(Team, on_delete=P)
    table = models.ForeignKey(DataTable, on_delete=P)
    column = models.ForeignKey(ColumnDefinition, on_delete=P)
    agent = models.ForeignKey(User, null=True, blank=True, on_delete=P)
    mode = models.CharField(max_length=6, choices=PermissionMode.choices)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(mode__in=PermissionMode.values), name="column_perm_mode_valid"),
            models.UniqueConstraint(fields=["team", "table", "column"], condition=Q(agent__isnull=True), name="column_perm_default_uk"),
            models.UniqueConstraint(fields=["agent", "table", "column"], condition=Q(agent__isnull=False), name="column_perm_agent_uk"),
        ]


class UploadBatch(Identity):
    team = models.ForeignKey(Team, on_delete=P)
    origin_table = models.ForeignKey(DataTable, on_delete=P, related_name="upload_batches")
    origin_kind = models.CharField(max_length=8, choices=TableKind.choices)
    filename = models.CharField(max_length=255, blank=True)
    uploaded_at = models.DateTimeField(null=True, blank=True)
    recorded_at = models.DateTimeField(default=timezone.now)
    uploader = models.ForeignKey(User, null=True, blank=True, on_delete=P)
    uploader_name = models.CharField(max_length=150, blank=True)
    initial_count = models.PositiveIntegerField()
    provenance = models.CharField(max_length=16, choices=Provenance.choices)
    archived_at = models.DateTimeField(null=True, blank=True)
    archived_by = models.ForeignKey(User, null=True, blank=True, on_delete=P, related_name="archived_batches")
    # A direct general-table import has no dataset-archive lifecycle.
    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(origin_kind__in=TableKind.values), name="batch_kind_valid"),
            models.CheckConstraint(condition=Q(provenance__in=Provenance.values), name="batch_provenance_valid"),
            models.CheckConstraint(condition=~Q(provenance=Provenance.IMPORT) | Q(uploaded_at__isnull=False, uploader__isnull=False), name="batch_import_evidence"),
            models.CheckConstraint(condition=Q(initial_count__gt=0), name="batch_count_positive"),
            models.CheckConstraint(condition=(Q(archived_at__isnull=True, archived_by__isnull=True) | Q(origin_kind=TableKind.DATASET, archived_at__isnull=False, archived_by__isnull=False)), name="batch_dataset_archive_only"),
            models.UniqueConstraint(fields=["id", "team", "origin_table", "origin_kind"], name="batch_scope_origin_uk"),
        ]
        indexes = [models.Index(fields=["team", "origin_table", "uploaded_at"], name="batch_scope_date_ix")]


class CustomerRow(Identity):
    """Single identity; dataset membership derives from immutable upload origin."""
    team = models.ForeignKey(Team, on_delete=P)
    batch = models.ForeignKey(UploadBatch, on_delete=P, related_name="rows")
    origin_table = models.ForeignKey(DataTable, on_delete=P, related_name="origin_rows")
    origin_kind = models.CharField(max_length=8, choices=TableKind.choices)
    row_number = models.PositiveBigIntegerField(editable=False)
    # Business upload timestamp may be unknown only for reviewed legacy provenance.
    created_at = models.DateTimeField(null=True, blank=True)
    recorded_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)
    version = models.PositiveBigIntegerField(default=1)
    lease_generation = models.PositiveBigIntegerField(default=0)
    dataset_excluded_at = models.DateTimeField(null=True, blank=True)
    dataset_excluded_by = models.ForeignKey(User, null=True, blank=True, on_delete=P, related_name="excluded_rows")
    # A constant discriminator makes composite foreign keys enforce general kind.
    general_kind = models.CharField(max_length=8, default=TableKind.GENERAL, editable=False)
    general_table = models.ForeignKey(DataTable, null=True, blank=True, on_delete=P, related_name="general_rows")
    general_entered_at = models.DateTimeField(null=True, blank=True)
    general_entry_source = models.CharField(max_length=8, choices=EntrySource.choices, blank=True, default="")
    trash_previous_table = models.ForeignKey(DataTable, null=True, blank=True, on_delete=P, related_name="trashed_rows")
    trash_previous_name = models.CharField(max_length=60, blank=True, default="")
    trash_previous_entered_at = models.DateTimeField(null=True, blank=True)
    trash_previous_entry_source = models.CharField(max_length=8, choices=EntrySource.choices, blank=True, default="")
    trash_at = models.DateTimeField(null=True, blank=True)
    trash_by = models.ForeignKey(User, null=True, blank=True, on_delete=P, related_name="trashed_rows")
    trash_by_name = models.CharField(max_length=150, blank=True, default="")

    @property
    def dataset_table_id(self):
        return self.origin_table_id if self.origin_kind == TableKind.DATASET else None

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(origin_kind__in=TableKind.values, general_kind=TableKind.GENERAL), name="row_kind_valid"),
            models.CheckConstraint(condition=Q(row_number__gt=0, version__gt=0), name="row_number_version_positive"),
            models.CheckConstraint(condition=Q(origin_kind=TableKind.DATASET) | Q(general_table__isnull=False) | Q(trash_at__isnull=False), name="row_direct_general_membership"),
            models.CheckConstraint(condition=(Q(dataset_excluded_at__isnull=True, dataset_excluded_by__isnull=True) | Q(origin_kind=TableKind.DATASET, dataset_excluded_at__isnull=False, dataset_excluded_by__isnull=False)), name="row_dataset_exclude_only"),
            models.CheckConstraint(condition=(
                Q(general_table__isnull=True, general_entered_at__isnull=True, general_entry_source="")
                | (Q(general_table__isnull=False, trash_at__isnull=True) & (
                    Q(general_entered_at__isnull=True, general_entry_source=EntrySource.UNKNOWN)
                    | Q(general_entered_at__isnull=False, general_entry_source__in=[EntrySource.CREATED, EntrySource.TRANSFER, EntrySource.HISTORY, EntrySource.RESTORED])
                ))
            ), name="row_general_entry_valid"),
            models.CheckConstraint(condition=(
                Q(trash_at__isnull=True, trash_previous_table__isnull=True, trash_previous_entered_at__isnull=True, trash_previous_entry_source="", trash_by__isnull=True, trash_previous_name="", trash_by_name="")
                | (
                    Q(trash_at__isnull=False, trash_previous_table__isnull=False, general_table__isnull=True, trash_by__isnull=False)
                    & (Q(trash_previous_entered_at__isnull=True, trash_previous_entry_source=EntrySource.UNKNOWN)
                       | Q(trash_previous_entered_at__isnull=False, trash_previous_entry_source__in=[EntrySource.CREATED, EntrySource.TRANSFER, EntrySource.HISTORY, EntrySource.RESTORED]))
                )
            ), name="row_trash_exclusive_valid"),
            models.UniqueConstraint(fields=["team", "row_number"], name="row_team_number_uk"),
            models.UniqueConstraint(fields=["id", "team"], name="row_id_team_uk"),
        ]
        indexes = [
            models.Index(fields=["team", "origin_table", "created_at", "row_number"], name="row_dataset_date_ix"),
            models.Index(fields=["team", "general_table", "general_entered_at", "row_number"], name="row_general_date_ix"),
            models.Index(fields=["team", "trash_previous_table", "trash_at"], name="row_trash_date_ix"),
            models.Index(fields=["team", "batch"], name="row_batch_ix"),
            models.Index(fields=["team","origin_table","row_number"], name="row_dataset_number_ix"),
            models.Index(fields=["team","general_table","row_number"], name="row_general_number_ix"),
        ]


class RowHistory(Identity):
    team = models.ForeignKey(Team, on_delete=P)
    row = models.ForeignKey(CustomerRow, on_delete=P, related_name="history")
    actor = models.ForeignKey(User, null=True, blank=True, on_delete=P)
    actor_name = models.CharField(max_length=150, blank=True)
    type = models.CharField(max_length=40)
    at = models.DateTimeField(default=timezone.now)
    operation_id = models.UUIDField()
    row_version = models.PositiveBigIntegerField()
    table = models.ForeignKey(DataTable, null=True, blank=True, on_delete=P, related_name="+")
    column = models.ForeignKey(ColumnDefinition, null=True, blank=True, on_delete=P)
    column_label = models.CharField(max_length=120, blank=True)
    from_table = models.ForeignKey(DataTable, null=True, blank=True, on_delete=P, related_name="+")
    to_table = models.ForeignKey(DataTable, null=True, blank=True, on_delete=P, related_name="+")
    from_table_name = models.CharField(max_length=60, blank=True)
    to_table_name = models.CharField(max_length=60, blank=True)
    before = models.TextField(null=True, blank=True)
    after = models.TextField(null=True, blank=True)
    redacted = models.BooleanField(default=False)
    metadata = models.JSONField(default=dict)
    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(row_version__gt=0) & ~Q(type=""), name="history_type_version_valid"),
            models.CheckConstraint(condition=Q(redacted=False) | Q(before__isnull=True, after__isnull=True), name="history_redaction_valid"),
            models.UniqueConstraint(fields=["id", "row", "column"], name="history_stamp_target_uk"),
        ]
        indexes = [
            models.Index(fields=["row", "row_version", "at"], name="history_row_version_ix"),
            models.Index(fields=["team", "at"], name="history_team_date_ix"),
            models.Index(fields=["operation_id"], name="history_operation_ix"),
        ]


class CustomerCell(Identity):
    """Text preserves leading zeros, options and dates; services validate declared type."""
    team = models.ForeignKey(Team, on_delete=P)
    row = models.ForeignKey(CustomerRow, on_delete=P, related_name="cells")
    column = models.ForeignKey(ColumnDefinition, on_delete=P)
    value = models.TextField(blank=True, default="")
    last_mutation = models.ForeignKey(RowHistory, null=True, blank=True, on_delete=P, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["row", "column"], name="cell_row_column_uk")]
        indexes = [models.Index(fields=["team", "column", "row"], name="cell_column_row_ix")]


class TeamView(Identity):
    """One record per table. Clear increments revision instead of deleting the record."""
    team = models.ForeignKey(Team, on_delete=P)
    table = models.OneToOneField(DataTable, on_delete=P, related_name="team_view")
    revision = models.PositiveBigIntegerField(default=0)
    active = models.BooleanField(default=False)
    mode = models.CharField(max_length=10, choices=[("prioritize", "Prioritize"), ("focus", "Focus")], blank=True, default="")
    name = models.CharField(max_length=120, blank=True, default="")
    instructions = models.TextField(blank=True, default="")
    definition = models.JSONField(default=dict)
    published_by = models.ForeignKey(User, null=True, blank=True, on_delete=P)
    published_at = models.DateTimeField(null=True, blank=True)
    class Meta:
        constraints = [models.CheckConstraint(condition=(
            Q(active=False, mode="") | Q(active=True, mode__in=["prioritize", "focus"], revision__gt=0, published_by__isnull=False, published_at__isnull=False)
        ), name="team_view_mode_valid")]


class WorkSession(Identity):
    """Server-created identity, bound to a Django-session digest, not a client tab ID."""
    actor = models.ForeignKey(User, on_delete=P)
    session_digest = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(expires_at__gt=models.F("created_at")), name="work_session_expiry"),
            models.UniqueConstraint(fields=["id", "actor"], name="session_id_actor_uk"),
        ]


class RowWork(models.Model):
    """One ownership anchor per row: both edit and reservation slots share owner/session."""
    row = models.OneToOneField(CustomerRow, on_delete=P, primary_key=True, related_name="work")
    actor = models.ForeignKey(User, on_delete=P)
    session = models.ForeignKey(WorkSession, on_delete=P)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["row", "actor"], name="row_work_actor_uk")]


class WorkLease(Identity):
    work = models.ForeignKey(RowWork, on_delete=P, related_name="leases")
    actor = models.ForeignKey(User, on_delete=P)
    kind = models.CharField(max_length=12, choices=LeaseKind.choices)
    token_digest = models.CharField(max_length=64, unique=True)
    generation = models.PositiveBigIntegerField()
    acquired_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=LeaseKind.values, expires_at__gt=models.F("acquired_at"), generation__gt=0), name="lease_kind_expiry_generation"),
            models.UniqueConstraint(fields=["work", "kind"], name="lease_one_kind_per_row"),
            # Expired slots still occupy uniqueness; Stage 26 removes expired conflicts
            # under actor/row locks before acquisition. No time-dependent partial index.
            models.UniqueConstraint(fields=["actor"], condition=Q(kind=LeaseKind.RESERVATION), name="lease_one_reservation_per_actor"),
        ]
        indexes = [models.Index(fields=["expires_at"], name="lease_expiry_ix")]


class CommandReceipt(Identity):
    """Persist completed successful command result only in the command transaction."""
    actor = models.ForeignKey(User, on_delete=P)
    team = models.ForeignKey(Team, null=True, blank=True, on_delete=P)
    operation_id = models.UUIDField()
    command = models.CharField(max_length=60)
    fingerprint = models.CharField(max_length=64)
    result = models.JSONField(default=dict)
    completed_at = models.DateTimeField(default=timezone.now)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["actor", "operation_id"], name="receipt_actor_operation_uk")]


class AuditEvent(Identity):
    actor = models.ForeignKey(User, null=True, blank=True, on_delete=P)
    actor_name = models.CharField(max_length=150, blank=True)
    team = models.ForeignKey(Team, null=True, blank=True, on_delete=P)
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=P)
    type = models.CharField(max_length=60)
    target_type = models.CharField(max_length=40)
    target_id = models.UUIDField(null=True, blank=True)
    operation_id = models.UUIDField()
    at = models.DateTimeField(default=timezone.now)
    details = models.JSONField(default=dict)
    class Meta:
        indexes = [models.Index(fields=["team", "at"], name="audit_team_at_ix"), models.Index(fields=["branch", "at"], name="audit_branch_at_ix")]


class TeamRevision(models.Model):
    team = models.OneToOneField(Team, on_delete=P, primary_key=True, related_name="revisions")
    rows = models.PositiveBigIntegerField(default=0)
    leases = models.PositiveBigIntegerField(default=0)
    schema = models.PositiveBigIntegerField(default=0)
    access = models.PositiveBigIntegerField(default=0)
    views = models.PositiveBigIntegerField(default=0)


class OutboxEvent(Identity):
    """Durable invalidation only. No customer values, tokens or filter data."""
    team = models.ForeignKey(Team, null=True, blank=True, on_delete=P)
    table = models.ForeignKey(DataTable, null=True, blank=True, on_delete=P)
    stream = models.CharField(max_length=8, choices=Stream.choices)
    revision = models.PositiveBigIntegerField()
    operation_id = models.UUIDField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    published_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    available_at = models.DateTimeField(default=timezone.now)
    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(revision__gt=0) & (Q(stream=Stream.ORG, team__isnull=True, table__isnull=True) | Q(stream__in=[Stream.ROWS, Stream.LEASES, Stream.SCHEMA, Stream.ACCESS, Stream.VIEWS], team__isnull=False)), name="outbox_scope_stream_valid"),
            models.UniqueConstraint(fields=["team", "stream", "revision"], condition=Q(team__isnull=False), name="outbox_team_revision_uk"),
            models.UniqueConstraint(fields=["stream", "revision"], condition=Q(team__isnull=True), name="outbox_org_revision_uk"),
        ]
        indexes = [models.Index(fields=["available_at", "created_at"], condition=Q(published_at__isnull=True), name="outbox_pending_ix")]


class LoginRateBucket(models.Model):
    """Shared, expiring fixed-window counters; never store raw usernames/IPs."""
    key = models.CharField(max_length=64, primary_key=True)
    window_start = models.DateTimeField(db_index=True)
    count = models.PositiveIntegerField(default=0)
