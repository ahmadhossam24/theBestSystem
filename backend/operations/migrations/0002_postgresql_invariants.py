"""PostgreSQL-only relational constraints and immutability guards.

Normal Django one-column FKs don't prove that the row and target share a team.
Use composite FKs backed by explicit unique constraints, including table kind.
These are schema constraints, not caller authentication or permission checks.
"""
from django.db import migrations

# child table, constraint name, child columns, target table, target columns
FKS = [
    ("user", "ops_user_team_branch_fk", "team_id, branch_id", "team", "id, branch_id"),
    ("columndefinition", "ops_column_owner_team_fk", "owner_table_id, team_id", "datatable", "id, team_id"),
    ("columnpermission", "ops_perm_table_team_fk", "table_id, team_id", "datatable", "id, team_id"),
    ("columnpermission", "ops_perm_column_team_fk", "column_id, team_id", "columndefinition", "id, team_id"),
    ("columnpermission", "ops_perm_agent_team_fk", "agent_id, team_id", "user", "id, team_id"),
    ("uploadbatch", "ops_batch_table_scope_fk", "origin_table_id, team_id, origin_kind", "datatable", "id, team_id, kind"),
    ("customerrow", "ops_row_origin_scope_fk", "origin_table_id, team_id, origin_kind", "datatable", "id, team_id, kind"),
    ("customerrow", "ops_row_batch_scope_fk", "batch_id, team_id, origin_table_id, origin_kind", "uploadbatch", "id, team_id, origin_table_id, origin_kind"),
    ("customerrow", "ops_row_general_scope_fk", "general_table_id, team_id, general_kind", "datatable", "id, team_id, kind"),
    ("customerrow", "ops_row_trash_scope_fk", "trash_previous_table_id, team_id, general_kind", "datatable", "id, team_id, kind"),
    ("rowhistory", "ops_history_row_scope_fk", "row_id, team_id", "customerrow", "id, team_id"),
    ("rowhistory", "ops_history_table_scope_fk", "table_id, team_id", "datatable", "id, team_id"),
    ("rowhistory", "ops_history_from_scope_fk", "from_table_id, team_id", "datatable", "id, team_id"),
    ("rowhistory", "ops_history_to_scope_fk", "to_table_id, team_id", "datatable", "id, team_id"),
    ("rowhistory", "ops_history_column_scope_fk", "column_id, team_id", "columndefinition", "id, team_id"),
    ("customercell", "ops_cell_row_scope_fk", "row_id, team_id", "customerrow", "id, team_id"),
    ("customercell", "ops_cell_column_scope_fk", "column_id, team_id", "columndefinition", "id, team_id"),
    ("customercell", "ops_cell_stamp_target_fk", "last_mutation_id, row_id, column_id", "rowhistory", "id, row_id, column_id"),
    ("teamview", "ops_view_table_scope_fk", "table_id, team_id", "datatable", "id, team_id"),
    ("rowwork", "ops_work_session_actor_fk", "session_id, actor_id", "worksession", "id, actor_id"),
    ("worklease", "ops_lease_work_actor_fk", "work_id, actor_id", "rowwork", "row_id, actor_id"),
    ("auditevent", "ops_audit_team_branch_fk", "team_id, branch_id", "team", "id, branch_id"),
    ("outboxevent", "ops_outbox_table_scope_fk", "table_id, team_id", "datatable", "id, team_id"),
]

CHECKS = [
    ("columndefinition", "ops_col_options_array", "jsonb_typeof(options) = 'array'"),
    ("teamview", "ops_view_definition_object", "jsonb_typeof(definition) = 'object'"),
    ("rowhistory", "ops_history_metadata_object", "jsonb_typeof(metadata) = 'object'"),
    ("auditevent", "ops_audit_details_object", "jsonb_typeof(details) = 'object'"),
    ("commandreceipt", "ops_receipt_result_object", "jsonb_typeof(result) = 'object'"),
    ("commandreceipt", "ops_receipt_digest_hex", "fingerprint ~ '^[0-9a-f]{64}$'"),
    ("worksession", "ops_session_digest_hex", "session_digest ~ '^[0-9a-f]{64}$'"),
    ("worklease", "ops_lease_digest_hex", "token_digest ~ '^[0-9a-f]{64}$'"),
]

# PostgreSQL's ordinary FK semantics skip NULL references. Non-null team,
# discriminators and check constraints on each required relationship avoid
# accidentally bypassing the composite FK; optional references may be NULL.
FORWARD = [
    f"ALTER TABLE operations_{child} ADD CONSTRAINT {name} FOREIGN KEY ({fields}) REFERENCES operations_{target} ({keys})"
    for child, name, fields, target, keys in FKS
] + [
    f"ALTER TABLE operations_{table} ADD CONSTRAINT {name} CHECK ({expression})"
    for table, name, expression in CHECKS
]

FUNCTIONS = {
    "ops_guard_team": """
        IF NEW.branch_id IS DISTINCT FROM OLD.branch_id OR NEW.row_high_water < OLD.row_high_water THEN
            RAISE EXCEPTION 'Team placement and row sequence cannot move backwards' USING ERRCODE='23514';
        END IF;
        RETURN NEW;
    """,
    "ops_guard_table": """
        IF NEW.team_id IS DISTINCT FROM OLD.team_id THEN
            RAISE EXCEPTION 'Table team is immutable' USING ERRCODE='23514';
        END IF;
        IF NEW.schema_revision < OLD.schema_revision THEN
            RAISE EXCEPTION 'Schema revision cannot move backwards' USING ERRCODE='23514';
        END IF;
        IF OLD.deleted_at IS NULL AND NEW.deleted_at IS NOT NULL AND EXISTS(
            SELECT 1 FROM operations_customerrow
            WHERE origin_table_id=NEW.id OR general_table_id=NEW.id OR trash_previous_table_id=NEW.id
        ) THEN
            RAISE EXCEPTION 'Table still has retained customer memberships' USING ERRCODE='23514';
        END IF;
        RETURN NEW;
    """,
    "ops_guard_user_placement": """
        IF (NEW.role, NEW.branch_id, NEW.team_id) IS DISTINCT FROM (OLD.role, OLD.branch_id, OLD.team_id)
           AND (NEW.historical_view OR NEW.historical_export) THEN
            RAISE EXCEPTION 'Placement change must clear historical grants' USING ERRCODE='23514';
        END IF;
        IF NEW.auth_revision < OLD.auth_revision THEN
            RAISE EXCEPTION 'Auth revision cannot move backwards' USING ERRCODE='23514';
        END IF;
        RETURN NEW;
    """,
    "ops_guard_batch": """
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'Upload batches are retained; archive instead' USING ERRCODE='23514';
        END IF;
        IF (NEW.team_id, NEW.origin_table_id, NEW.origin_kind, NEW.uploaded_at, NEW.initial_count, NEW.provenance)
           IS DISTINCT FROM (OLD.team_id, OLD.origin_table_id, OLD.origin_kind, OLD.uploaded_at, OLD.initial_count, OLD.provenance) THEN
            RAISE EXCEPTION 'Upload batch identity/provenance is immutable' USING ERRCODE='23514';
        END IF;
        RETURN NEW;
    """,
    "ops_guard_row": """
        DECLARE high_water bigint; provenance text; upload_time timestamptz;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Permanent customer row deletion is not supported' USING ERRCODE='23514';
            END IF;
            IF TG_OP = 'UPDATE' THEN
                IF (NEW.team_id, NEW.row_number, NEW.origin_table_id, NEW.origin_kind, NEW.batch_id, NEW.created_at)
                   IS DISTINCT FROM (OLD.team_id, OLD.row_number, OLD.origin_table_id, OLD.origin_kind, OLD.batch_id, OLD.created_at) THEN
                    RAISE EXCEPTION 'Row identity, upload origin and upload date are immutable' USING ERRCODE='23514';
                END IF;
                IF NEW.version < OLD.version OR NEW.lease_generation < OLD.lease_generation THEN
                    RAISE EXCEPTION 'Row revision/fencing cannot move backwards' USING ERRCODE='23514';
                END IF;
                RETURN NEW;
            END IF;
            SELECT row_high_water INTO high_water FROM operations_team WHERE id=NEW.team_id FOR UPDATE;
            IF high_water IS NULL OR NEW.row_number > high_water THEN
                RAISE EXCEPTION 'Allocate a team row number first' USING ERRCODE='23514';
            END IF;
            SELECT b.provenance, b.uploaded_at INTO provenance, upload_time FROM operations_uploadbatch b WHERE id=NEW.batch_id;
            IF provenance='import' AND NEW.created_at IS DISTINCT FROM upload_time THEN
                RAISE EXCEPTION 'Imported row must use its batch upload timestamp' USING ERRCODE='23514';
            END IF;
            IF provenance='import' AND NEW.origin_kind='general'
               AND (NEW.general_table_id IS DISTINCT FROM NEW.origin_table_id
                    OR NEW.general_entered_at IS DISTINCT FROM upload_time OR NEW.general_entry_source<>'created') THEN
                RAISE EXCEPTION 'Direct general import starts in its origin table' USING ERRCODE='23514';
            END IF;
            IF provenance='import' AND NEW.origin_kind='dataset' AND (NEW.general_table_id IS NOT NULL OR NEW.trash_at IS NOT NULL) THEN
                RAISE EXCEPTION 'Dataset import starts without general membership' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END;
    """,
    "ops_guard_column": """
        IF TG_OP='DELETE' THEN
            RAISE EXCEPTION 'Column key tombstones are retained' USING ERRCODE='23514';
        END IF;
        IF (NEW.team_id, NEW.owner_table_id, NEW.key, NEW.origin) IS DISTINCT FROM
           (OLD.team_id, OLD.owner_table_id, OLD.key, OLD.origin) THEN
            RAISE EXCEPTION 'Column identity is immutable' USING ERRCODE='23514';
        END IF;
        IF OLD.state='purged' AND NEW.state<>'purged' THEN
            RAISE EXCEPTION 'Purged keys cannot be restored' USING ERRCODE='23514';
        END IF;
        IF OLD.state<>'purged' AND NEW.state='purged' THEN
            IF EXISTS (SELECT 1 FROM operations_customercell WHERE column_id=NEW.id)
               OR EXISTS (SELECT 1 FROM operations_rowhistory WHERE column_id=NEW.id AND NOT redacted) THEN
                RAISE EXCEPTION 'Purge values and redact history before retiring key' USING ERRCODE='23514';
            END IF;
        END IF;
        RETURN NEW;
    """,
    "ops_guard_cell": """
        DECLARE c record; r record; owner_kind text;
        BEGIN
            IF TG_OP='UPDATE' AND (NEW.team_id, NEW.row_id, NEW.column_id) IS DISTINCT FROM
                                  (OLD.team_id, OLD.row_id, OLD.column_id) THEN
                RAISE EXCEPTION 'Cell identity is immutable' USING ERRCODE='23514';
            END IF;
            -- The schema row lock serializes writes with purge/state changes.
            SELECT * INTO c FROM operations_columndefinition WHERE id=NEW.column_id FOR SHARE;
            SELECT origin_table_id, origin_kind INTO r FROM operations_customerrow WHERE id=NEW.row_id;
            IF c.state<>'active' OR c.computed OR c.read_only THEN
                RAISE EXCEPTION 'Column cannot hold an editable cell' USING ERRCODE='23514';
            END IF;
            IF c.owner_table_id IS NOT NULL THEN
                SELECT kind INTO owner_kind FROM operations_datatable WHERE id=c.owner_table_id;
                IF owner_kind='dataset' AND (r.origin_kind<>'dataset' OR r.origin_table_id<>c.owner_table_id) THEN
                    RAISE EXCEPTION 'Dataset custom cell belongs to a different origin' USING ERRCODE='23514';
                END IF;
            END IF;
            RETURN NEW;
        END;
    """,
    "ops_guard_permission": """
        DECLARE owner_id uuid; agent_role text;
        BEGIN
            SELECT owner_table_id INTO owner_id FROM operations_columndefinition WHERE id=NEW.column_id;
            IF owner_id IS NOT NULL AND owner_id<>NEW.table_id THEN
                RAISE EXCEPTION 'Custom column permission belongs to its owner table' USING ERRCODE='23514';
            END IF;
            IF NEW.agent_id IS NOT NULL THEN
                SELECT role INTO agent_role FROM operations_user WHERE id=NEW.agent_id;
                IF agent_role<>'agent' THEN
                    RAISE EXCEPTION 'Explicit column permission requires an agent' USING ERRCODE='23514';
                END IF;
            END IF;
            RETURN NEW;
        END;
    """,
    "ops_guard_history": """
        DECLARE current_state text;
        BEGIN
            IF TG_OP='DELETE' THEN
                RAISE EXCEPTION 'Row history is retained' USING ERRCODE='23514';
            END IF;
            IF TG_OP='UPDATE' THEN
                IF (to_jsonb(NEW) - ARRAY['before','after','redacted']) IS DISTINCT FROM
                   (to_jsonb(OLD) - ARRAY['before','after','redacted'])
                   OR NOT NEW.redacted OR NEW.before IS NOT NULL OR NEW.after IS NOT NULL THEN
                    RAISE EXCEPTION 'Only value redaction may modify row history' USING ERRCODE='23514';
                END IF;
            END IF;
            IF NEW.column_id IS NOT NULL THEN
                SELECT state INTO current_state FROM operations_columndefinition WHERE id=NEW.column_id FOR SHARE;
                IF current_state='purged' AND NOT NEW.redacted THEN
                    RAISE EXCEPTION 'Purged column history must be redacted' USING ERRCODE='23514';
                END IF;
            END IF;
            RETURN NEW;
        END;
    """,
    "ops_guard_audit": """
        RAISE EXCEPTION 'Organization audit is append-only' USING ERRCODE='23514';
    """,
    "ops_guard_view": """
        IF (NEW.team_id, NEW.table_id) IS DISTINCT FROM (OLD.team_id, OLD.table_id)
           OR NEW.revision < OLD.revision THEN
            RAISE EXCEPTION 'View identity/revision cannot change backwards' USING ERRCODE='23514';
        END IF;
        RETURN NEW;
    """,
    "ops_guard_work": """
        IF (NEW.row_id, NEW.actor_id, NEW.session_id) IS DISTINCT FROM (OLD.row_id, OLD.actor_id, OLD.session_id) THEN
            RAISE EXCEPTION 'Replace expired work anchor; never transfer its ownership' USING ERRCODE='23514';
        END IF;
        RETURN NEW;
    """,
    "ops_guard_lease": """
        DECLARE row_generation bigint;
        BEGIN
            IF TG_OP='UPDATE' THEN
                IF (NEW.work_id, NEW.actor_id, NEW.kind, NEW.token_digest, NEW.generation, NEW.acquired_at)
                   IS DISTINCT FROM (OLD.work_id, OLD.actor_id, OLD.kind, OLD.token_digest, OLD.generation, OLD.acquired_at) THEN
                    RAISE EXCEPTION 'Lease ownership and fencing token are immutable' USING ERRCODE='23514';
                END IF;
            ELSE
                SELECT lease_generation INTO row_generation FROM operations_customerrow WHERE id=NEW.work_id FOR UPDATE;
                IF row_generation IS NULL OR NEW.generation<>row_generation THEN
                    RAISE EXCEPTION 'Allocate a new row lease generation first' USING ERRCODE='23514';
                END IF;
            END IF;
            RETURN NEW;
        END;
    """,
    "ops_guard_session": """
        IF (NEW.actor_id, NEW.session_digest) IS DISTINCT FROM (OLD.actor_id, OLD.session_digest) THEN
            RAISE EXCEPTION 'Work session identity is immutable' USING ERRCODE='23514';
        END IF;
        RETURN NEW;
    """,
    "ops_guard_team_revision": """
        IF NEW.team_id IS DISTINCT FROM OLD.team_id OR NEW.rows<OLD.rows OR NEW.leases<OLD.leases
           OR NEW.schema<OLD.schema OR NEW.access<OLD.access OR NEW.views<OLD.views THEN
            RAISE EXCEPTION 'Team revision cannot move backwards' USING ERRCODE='23514';
        END IF;
        RETURN NEW;
    """,
}
TRIGGERS = [
    ("team", "ops_guard_team", "UPDATE"),
    ("datatable", "ops_guard_table", "UPDATE"),
    ("user", "ops_guard_user_placement", "UPDATE"),
    ("uploadbatch", "ops_guard_batch", "UPDATE OR DELETE"),
    ("customerrow", "ops_guard_row", "INSERT OR UPDATE OR DELETE"),
    ("columndefinition", "ops_guard_column", "UPDATE OR DELETE"),
    ("customercell", "ops_guard_cell", "INSERT OR UPDATE"),
    ("columnpermission", "ops_guard_permission", "INSERT OR UPDATE"),
    ("rowhistory", "ops_guard_history", "INSERT OR UPDATE OR DELETE"),
    ("auditevent", "ops_guard_audit", "UPDATE OR DELETE"),
    ("teamview", "ops_guard_view", "UPDATE"),
    ("rowwork", "ops_guard_work", "UPDATE"),
    ("worklease", "ops_guard_lease", "INSERT OR UPDATE"),
    ("worksession", "ops_guard_session", "UPDATE"),
    ("teamrevision", "ops_guard_team_revision", "UPDATE"),
]
for function, body in FUNCTIONS.items():
    normalized = body.strip()
    if not normalized.startswith("DECLARE"):
        normalized = "BEGIN\n" + normalized + "\nEND;"
    FORWARD.append(f"CREATE FUNCTION {function}() RETURNS trigger LANGUAGE plpgsql AS $$ {normalized} $$")
for table, function, trigger_ops in TRIGGERS:
    FORWARD.append(f"CREATE TRIGGER {function} BEFORE {trigger_ops} ON operations_{table} FOR EACH ROW EXECUTE FUNCTION {function}()")

REVERSE = [
    f"DROP TRIGGER {function} ON operations_{table}" for table, function, _ in reversed(TRIGGERS)
] + [f"DROP FUNCTION {name}()" for name in reversed(FUNCTIONS)] + [
    f"ALTER TABLE operations_{table} DROP CONSTRAINT {name}" for table, name, _ in reversed(CHECKS)
] + [
    f"ALTER TABLE operations_{child} DROP CONSTRAINT {name}" for child, name, *_ in reversed(FKS)
]


def seed_singleton(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        raise RuntimeError("Stage 23 requires PostgreSQL.")
    apps.get_model("operations", "OrganizationState").objects.using(schema_editor.connection.alias).get_or_create(pk=1)


def unseed_singleton(apps, schema_editor):
    # This row is initialized by the migration, but may later hold a real
    # revision. Retain it when reversing only the guard migration.
    pass


class Migration(migrations.Migration):
    dependencies = [("operations", "0001_initial")]
    operations = [
        migrations.RunSQL(sql=FORWARD, reverse_sql=REVERSE),
        migrations.RunPython(seed_singleton, unseed_singleton),
    ]
