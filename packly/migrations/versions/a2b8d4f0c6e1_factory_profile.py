"""Phase 4, Step 4.1 (M1): factory profile columns and governorate mapping.

Adds the self-service profile columns to ``factories`` and the
``factory_values`` join table (coverage governorates and services, typed
references). Maps the free-text ``governorate`` of every existing row to a
vocabulary value by exact (code, Arabic or English label, case- and
whitespace-insensitive) or alias equality only; every original value is
archived in ``catalog_legacy_values`` with its result, unmatched rows keep a
NULL ``governorate_id`` and appear in the unmapped report. Then the text
column is dropped. Also allows the catalog audit actions (technical design
4.5).

The data step is set-based SQL, identical online and in offline (--sql)
scripts, so a generated script archives too. A guard raises before the
column is dropped if any row was not archived.

Forward-only (TD-10): the downgrade refuses (a SQL guard, so offline
scripts refuse too) once a factory or a catalog audit event exists, because
the dropped text cannot be rebuilt.

Revision ID: a2b8d4f0c6e1
Revises: f1a7c3e9b2d4
Create Date: 2026-12-08
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text

revision: str = "a2b8d4f0c6e1"
down_revision: str | Sequence[str] | None = "f1a7c3e9b2d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _load(name: str, alias: str):
    path = Path(__file__).with_name(name)
    spec = importlib.util.spec_from_file_location(alias, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_M0 = _load("f1a7c3e9b2d4_vocabulary.py", "_m0_for_profile")
_JOBS = _M0._JOBS
PREVIOUS_AUDIT_METADATA: dict[str, tuple[str, ...]] = dict(_M0.AUDIT_METADATA)
AUDIT_METADATA: dict[str, tuple[str, ...]] = {
    **PREVIOUS_AUDIT_METADATA,
    "factory.profile_created": ("source",),
    "factory.profile_updated": ("source", "fields"),
    "factory.linked": ("source",),
    "factory.unlinked": ("source",),
    "capability.created": ("source",),
    "capability.updated": ("source", "fields"),
    "capability.deleted": ("source",),
}
WORKFORCE_BANDS = ("1_10", "11_50", "51_200", "201_500", "500_plus")


def _norm(expr: str) -> str:
    """Whitespace collapsed and trimmed, lower-cased (the matching key)."""
    return f"lower(btrim(regexp_replace({expr}, '\\s+', ' ', 'g')))"


# Exact equality on code, Arabic or English label; else a unique alias; an
# ambiguous exact match is unmatched (no alias fallback). Never fuzzy.
MATCH_SQL = f"""
CREATE TEMPORARY TABLE _m1_governorate ON COMMIT DROP AS
WITH src AS (
    SELECT f.id, f.governorate AS original, {_norm("f.governorate")} AS needle
    FROM factories f
), exact AS (
    SELECT s.id, count(*) AS n, min(v.id::text)::uuid AS vid
    FROM src s JOIN vocabulary_values v ON v.list = 'governorate'
    WHERE s.needle <> '' AND s.needle IN (
        v.code, {_norm("v.label_ar")}, {_norm("coalesce(v.label_en, '')")}
    )
    GROUP BY s.id
), alias AS (
    SELECT s.id, count(*) AS n, min(v.id::text)::uuid AS vid
    FROM src s JOIN vocabulary_values v ON v.list = 'governorate'
    WHERE s.needle <> '' AND EXISTS (
        SELECT 1 FROM unnest(v.aliases) AS a(alias) WHERE {_norm("a.alias")} = s.needle
    )
    GROUP BY s.id
)
SELECT s.id, s.original,
    CASE WHEN e.n = 1 THEN e.vid WHEN e.n IS NULL AND a.n = 1 THEN a.vid END
        AS value_id,
    CASE WHEN e.n = 1 THEN 'exact' WHEN e.n IS NULL AND a.n = 1 THEN 'alias'
        ELSE 'unmatched' END AS result
FROM src s
LEFT JOIN exact e ON e.id = s.id
LEFT JOIN alias a ON a.id = s.id
"""
ARCHIVE_SQL = """
INSERT INTO catalog_legacy_values
    (id, source_table, source_column, row_id, original_text, result, matched_value_id)
SELECT gen_random_uuid(), 'factories', 'governorate', id, original, result, value_id
FROM _m1_governorate
"""
APPLY_SQL = """
UPDATE factories f SET governorate_id = m.value_id
FROM _m1_governorate m
WHERE m.id = f.id AND m.value_id IS NOT NULL
"""
GUARD_SQL = """
DO $$
BEGIN
    IF (SELECT count(*) FROM factories) <> (
        SELECT count(*) FROM catalog_legacy_values
        WHERE source_table = 'factories' AND source_column = 'governorate'
    ) THEN
        RAISE EXCEPTION 'a2b8d4f0c6e1: not every governorate was archived';
    END IF;
END $$
"""
DOWNGRADE_GUARD_SQL = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM factories) THEN
        RAISE EXCEPTION 'a2b8d4f0c6e1 downgrade refused: factories exist; '
            'their free-text governorate was archived and dropped';
    END IF;
    IF EXISTS (
        SELECT 1 FROM audit_events
        WHERE action LIKE 'factory.%' OR action LIKE 'capability.%'
    ) THEN
        RAISE EXCEPTION 'a2b8d4f0c6e1 downgrade refused: factory audit events '
            'exist; audit_events is append-only';
    END IF;
END $$
"""


def _replace(actions: dict[str, tuple[str, ...]]) -> None:
    _M0._replace(actions)


def upgrade() -> None:
    op.add_column("factories", sa.Column("governorate_id", sa.Uuid(), nullable=True))
    op.add_column(
        "factories",
        sa.Column(
            "governorate_list",
            sa.String(20),
            server_default=sa.text("'governorate'"),
            nullable=False,
        ),
    )
    op.add_column("factories", sa.Column("city", sa.String(80), nullable=True))
    op.add_column("factories", sa.Column("address", sa.String(200), nullable=True))
    op.add_column("factories", sa.Column("description", sa.String(2000), nullable=True))
    op.add_column("factories", sa.Column("established_year", sa.SmallInteger(), nullable=True))
    op.add_column("factories", sa.Column("workforce_band", sa.String(20), nullable=True))
    op.add_column(
        "factories",
        sa.Column("coverage_all", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column(
        "factories",
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
    )
    op.add_column("factories", sa.Column("updated_by", sa.Uuid(), nullable=True))
    op.create_check_constraint(
        op.f("ck_factories_governorate_list_fixed"),
        "factories",
        "governorate_list = 'governorate'",
    )
    op.create_check_constraint(
        op.f("ck_factories_established_year_range"),
        "factories",
        "established_year IS NULL OR established_year BETWEEN 1800 AND 2100",
    )
    bands = ", ".join(f"'{b}'" for b in WORKFORCE_BANDS)
    op.create_check_constraint(
        op.f("ck_factories_workforce_band_known"),
        "factories",
        f"workforce_band IS NULL OR workforce_band IN ({bands})",
    )
    op.create_check_constraint(
        op.f("ck_factories_version_positive"), "factories", "version > 0"
    )
    op.create_foreign_key(
        "fk_factories_governorate",
        "factories",
        "vocabulary_values",
        ["governorate_id", "governorate_list"],
        ["id", "list"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_factories_updated_by_users"),
        "factories",
        "users",
        ["updated_by"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_factories_governorate_id", "factories", ["governorate_id"])
    op.create_table(
        "factory_values",
        sa.Column("factory_id", sa.Uuid(), nullable=False),
        sa.Column("value_id", sa.Uuid(), nullable=False),
        sa.Column("list", sa.String(20), nullable=False),
        sa.CheckConstraint(
            "list IN ('governorate', 'service')", name=op.f("ck_factory_values_list_allowed")
        ),
        sa.ForeignKeyConstraint(
            ["factory_id"],
            ["factories.id"],
            name=op.f("fk_factory_values_factory_id_factories"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["value_id", "list"],
            ["vocabulary_values.id", "vocabulary_values.list"],
            name="fk_factory_values_value",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("factory_id", "value_id", name=op.f("pk_factory_values")),
    )
    op.create_index("ix_factory_values_value_id", "factory_values", ["value_id"])

    op.execute(MATCH_SQL)
    op.execute(ARCHIVE_SQL)
    op.execute(APPLY_SQL)
    op.execute("DROP TABLE _m1_governorate")
    op.execute(GUARD_SQL)
    op.drop_index("ix_factories_governorate", table_name="factories")
    op.drop_column("factories", "governorate")
    _replace(AUDIT_METADATA)


def _blocked() -> str | None:
    bind = op.get_bind()
    if bind.execute(text("SELECT count(*) FROM factories")).scalar():
        return "factories exist; their free-text governorate was archived and dropped"
    if bind.execute(
        text(
            "SELECT count(*) FROM audit_events "
            "WHERE action LIKE 'factory.%' OR action LIKE 'capability.%'"
        )
    ).scalar():
        return "factory audit events exist; audit_events is append-only"
    return None


def downgrade() -> None:
    if not op.get_context().as_sql:
        reason = _blocked()  # a readable error online
        if reason:
            raise _JOBS._BASE.MigrationBlockedError(reason)
    op.execute(DOWNGRADE_GUARD_SQL)  # and a guard inside offline scripts
    _replace(PREVIOUS_AUDIT_METADATA)
    op.add_column(
        "factories",
        sa.Column("governorate", sa.String(50), server_default="", nullable=False),
    )
    op.alter_column("factories", "governorate", server_default=None)
    op.create_index("ix_factories_governorate", "factories", ["governorate"])
    op.drop_index("ix_factory_values_value_id", table_name="factory_values")
    op.drop_table("factory_values")
    op.drop_index("ix_factories_governorate_id", table_name="factories")
    op.drop_constraint(op.f("fk_factories_updated_by_users"), "factories", type_="foreignkey")
    op.drop_constraint("fk_factories_governorate", "factories", type_="foreignkey")
    for name in (
        "ck_factories_version_positive",
        "ck_factories_workforce_band_known",
        "ck_factories_established_year_range",
        "ck_factories_governorate_list_fixed",
    ):
        op.drop_constraint(op.f(name), "factories", type_="check")
    for column in (
        "updated_by",
        "version",
        "coverage_all",
        "workforce_band",
        "established_year",
        "description",
        "address",
        "city",
        "governorate_list",
        "governorate_id",
    ):
        op.drop_column("factories", column)
