"""Phase 4, Step 4.2 (M2): coded capabilities and their legacy mapping.

Adds the coded capability columns (technical design 3.2): the offering
(PD-1), typed references to the packaging type and (optionally) the product
type of that packaging type, MOQ and lead-time units (TD-3, PD-12), an
optional size range, ``sort_order``, ``version`` (TD-4),
``content_updated_at`` and ``needs_mapping``; and the ``capability_values``
join table (materials, printing methods, finishes; typed references).

Maps the free text of every existing row by exact (code, Arabic or English
label, case- and whitespace-insensitive) or alias equality only, never
fuzzy, the same rule as M1:

- ``product_type`` against the packaging types and product types together:
  a packaging type sets ``packaging_type_id``; a product type sets
  ``product_type_id`` and its packaging type. Unmatched: both stay NULL;
- every element of ``materials`` against the materials and of ``printing``
  against the printing methods; matched elements become join rows (once per
  value), each unmatched element is archived on its own.

Every original value (each array element, duplicates included) is archived
in ``catalog_legacy_values`` with its result; a row with any unmatched value
gets ``needs_mapping = true`` and appears in the unmapped report. Guards
raise before the text columns are dropped if anything was not archived.

The data step is set-based SQL, identical online and in offline (--sql)
scripts. Forward-only (TD-10): the downgrade refuses, also offline, once a
capability exists, because the dropped text cannot be rebuilt.

Revision ID: b3c9e5a1d7f2
Revises: a2b8d4f0c6e1
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text

revision: str = "b3c9e5a1d7f2"
down_revision: str | Sequence[str] | None = "a2b8d4f0c6e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MOQ_UNITS = ("piece", "sheet", "kg", "carton")
LEAD_TIME_UNITS = ("day", "week")
CAPABILITY_VALUE_LISTS = ("material", "printing_method", "finish")


class MigrationBlockedError(RuntimeError):
    pass


def _norm(expr: str) -> str:
    """Whitespace collapsed and trimmed, lower-cased (the matching key)."""
    return f"lower(btrim(regexp_replace({expr}, '\\s+', ' ', 'g')))"


def _match_sql(table: str, source: str, lists: tuple[str, ...]) -> str:
    """A temp table of (row_id, ord, original, value_id, result).

    ``source`` selects (row_id, ord, original). Exact equality first, then a
    unique alias; two candidates at one level are unmatched.
    """
    in_lists = ", ".join(f"'{name}'" for name in lists)
    return f"""
CREATE TEMPORARY TABLE {table} ON COMMIT DROP AS
WITH src AS (
    SELECT row_id, ord, original, {_norm("original")} AS needle FROM ({source}) s
), exact AS (
    SELECT s.row_id, s.ord, count(*) AS n, min(v.id::text)::uuid AS vid
    FROM src s JOIN vocabulary_values v ON v.list IN ({in_lists})
    WHERE s.needle <> '' AND s.needle IN (
        v.code, {_norm("v.label_ar")}, {_norm("coalesce(v.label_en, '')")}
    )
    GROUP BY s.row_id, s.ord
), alias AS (
    SELECT s.row_id, s.ord, count(*) AS n, min(v.id::text)::uuid AS vid
    FROM src s JOIN vocabulary_values v ON v.list IN ({in_lists})
    WHERE s.needle <> '' AND EXISTS (
        SELECT 1 FROM unnest(v.aliases) AS a(alias) WHERE {_norm("a.alias")} = s.needle
    )
    GROUP BY s.row_id, s.ord
)
SELECT s.row_id, s.ord, s.original,
    CASE WHEN e.n = 1 THEN e.vid WHEN e.n IS NULL AND a.n = 1 THEN a.vid END
        AS value_id,
    CASE WHEN e.n = 1 THEN 'exact' WHEN e.n IS NULL AND a.n = 1 THEN 'alias'
        ELSE 'unmatched' END AS result
FROM src s
LEFT JOIN exact e ON e.row_id = s.row_id AND e.ord = s.ord
LEFT JOIN alias a ON a.row_id = s.row_id AND a.ord = s.ord
"""


PRODUCT_MATCH_SQL = _match_sql(
    "_m2_product",
    "SELECT id AS row_id, 1::bigint AS ord, product_type AS original FROM capabilities",
    ("packaging_type", "product_type"),
)
MATERIAL_MATCH_SQL = _match_sql(
    "_m2_material",
    "SELECT c.id AS row_id, u.ord, u.original FROM capabilities c"
    " CROSS JOIN LATERAL unnest(c.materials) WITH ORDINALITY AS u(original, ord)"
    " WHERE u.original IS NOT NULL",
    ("material",),
)
PRINTING_MATCH_SQL = _match_sql(
    "_m2_printing",
    "SELECT c.id AS row_id, u.ord, u.original FROM capabilities c"
    " CROSS JOIN LATERAL unnest(c.printing) WITH ORDINALITY AS u(original, ord)"
    " WHERE u.original IS NOT NULL",
    ("printing_method",),
)


def _archive_sql(table: str, column: str) -> str:
    return f"""
INSERT INTO catalog_legacy_values
    (id, source_table, source_column, row_id, original_text, result, matched_value_id)
SELECT gen_random_uuid(), 'capabilities', '{column}', row_id, original, result, value_id
FROM {table} ORDER BY row_id, ord
"""


APPLY_PRODUCT_SQL = """
UPDATE capabilities c SET
    packaging_type_id = CASE v.list WHEN 'packaging_type' THEN v.id ELSE v.parent_id END,
    product_type_id = CASE v.list WHEN 'product_type' THEN v.id END
FROM _m2_product m JOIN vocabulary_values v ON v.id = m.value_id
WHERE m.row_id = c.id
"""


def _apply_values_sql(table: str, list_name: str) -> str:
    return f"""
INSERT INTO capability_values (capability_id, value_id, list)
SELECT DISTINCT row_id, value_id, '{list_name}' FROM {table}
WHERE value_id IS NOT NULL
"""


FLAG_SQL = """
UPDATE capabilities c SET needs_mapping = true
WHERE EXISTS (
    SELECT 1 FROM catalog_legacy_values a
    WHERE a.source_table = 'capabilities' AND a.row_id = c.id
      AND a.result = 'unmatched'
)
"""
GUARD_SQL = """
DO $$
BEGIN
    IF (SELECT count(*) FROM capabilities) <> (
        SELECT count(*) FROM catalog_legacy_values
        WHERE source_table = 'capabilities' AND source_column = 'product_type'
    ) THEN
        RAISE EXCEPTION 'b3c9e5a1d7f2: not every product_type was archived';
    END IF;
    IF (
        SELECT count(*) FROM capabilities c
        CROSS JOIN LATERAL unnest(c.materials) AS u(x) WHERE u.x IS NOT NULL
    ) <> (
        SELECT count(*) FROM catalog_legacy_values
        WHERE source_table = 'capabilities' AND source_column = 'materials'
    ) THEN
        RAISE EXCEPTION 'b3c9e5a1d7f2: not every material was archived';
    END IF;
    IF (
        SELECT count(*) FROM capabilities c
        CROSS JOIN LATERAL unnest(c.printing) AS u(x) WHERE u.x IS NOT NULL
    ) <> (
        SELECT count(*) FROM catalog_legacy_values
        WHERE source_table = 'capabilities' AND source_column = 'printing'
    ) THEN
        RAISE EXCEPTION 'b3c9e5a1d7f2: not every printing value was archived';
    END IF;
END $$
"""
DOWNGRADE_GUARD_SQL = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM capabilities) THEN
        RAISE EXCEPTION 'b3c9e5a1d7f2 downgrade refused: capabilities exist; '
            'their free-text values were archived and dropped';
    END IF;
END $$
"""


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def upgrade() -> None:
    add = op.add_column
    add(
        "capabilities",
        sa.Column(
            "offering",
            sa.String(10),
            server_default=sa.text("'product'"),
            nullable=False,
        ),
    )
    add("capabilities", sa.Column("packaging_type_id", sa.Uuid(), nullable=True))
    add(
        "capabilities",
        sa.Column(
            "packaging_type_list",
            sa.String(20),
            server_default=sa.text("'packaging_type'"),
            nullable=False,
        ),
    )
    add("capabilities", sa.Column("product_type_id", sa.Uuid(), nullable=True))
    add(
        "capabilities",
        sa.Column(
            "moq_unit", sa.String(10), server_default=sa.text("'piece'"), nullable=False
        ),
    )
    add(
        "capabilities",
        sa.Column(
            "lead_time_unit",
            sa.String(10),
            server_default=sa.text("'day'"),
            nullable=False,
        ),
    )
    add("capabilities", sa.Column("size_min_mm", sa.Integer(), nullable=True))
    add("capabilities", sa.Column("size_max_mm", sa.Integer(), nullable=True))
    add(
        "capabilities",
        sa.Column(
            "sort_order", sa.SmallInteger(), server_default=sa.text("0"), nullable=False
        ),
    )
    add(
        "capabilities",
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
    )
    add(
        "capabilities",
        sa.Column(
            "content_updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    add(
        "capabilities",
        sa.Column(
            "needs_mapping",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    add("capabilities", sa.Column("updated_by", sa.Uuid(), nullable=True))
    checks = {
        "offering_known": "offering IN ('product', 'service')",
        "packaging_type_list_fixed": "packaging_type_list = 'packaging_type'",
        "product_type_needs_packaging_type": (
            "product_type_id IS NULL OR packaging_type_id IS NOT NULL"
        ),
        "moq_unit_known": f"moq_unit IN ({_in(MOQ_UNITS)})",
        "lead_time_unit_known": f"lead_time_unit IN ({_in(LEAD_TIME_UNITS)})",
        "lead_time_whole_weeks": "lead_time_unit <> 'week' OR lead_days % 7 = 0",
        "size_min_range": "size_min_mm IS NULL OR size_min_mm BETWEEN 1 AND 10000",
        "size_max_range": "size_max_mm IS NULL OR size_max_mm BETWEEN 1 AND 10000",
        "size_order": (
            "size_min_mm IS NULL OR size_max_mm IS NULL OR size_min_mm <= size_max_mm"
        ),
        "version_positive": "version > 0",
    }
    for name, condition in checks.items():
        op.create_check_constraint(
            op.f(f"ck_capabilities_{name}"), "capabilities", condition
        )
    op.create_foreign_key(
        "fk_capabilities_packaging_type",
        "capabilities",
        "vocabulary_values",
        ["packaging_type_id", "packaging_type_list"],
        ["id", "list"],
        ondelete="RESTRICT",
    )
    # The product type must belong to the packaging type (its parent).
    op.create_foreign_key(
        "fk_capabilities_product_type",
        "capabilities",
        "vocabulary_values",
        ["product_type_id", "packaging_type_id"],
        ["id", "parent_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_capabilities_updated_by_users"),
        "capabilities",
        "users",
        ["updated_by"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_capabilities_packaging_type_id", "capabilities", ["packaging_type_id"]
    )
    op.create_index(
        "ix_capabilities_product_type_id", "capabilities", ["product_type_id"]
    )
    op.create_table(
        "capability_values",
        sa.Column("capability_id", sa.Uuid(), nullable=False),
        sa.Column("value_id", sa.Uuid(), nullable=False),
        sa.Column("list", sa.String(20), nullable=False),
        sa.CheckConstraint(
            f"list IN ({_in(CAPABILITY_VALUE_LISTS)})",
            name=op.f("ck_capability_values_list_allowed"),
        ),
        sa.ForeignKeyConstraint(
            ["capability_id"],
            ["capabilities.id"],
            name=op.f("fk_capability_values_capability_id_capabilities"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["value_id", "list"],
            ["vocabulary_values.id", "vocabulary_values.list"],
            name="fk_capability_values_value",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "capability_id", "value_id", name=op.f("pk_capability_values")
        ),
    )
    op.create_index("ix_capability_values_value_id", "capability_values", ["value_id"])

    op.execute("UPDATE capabilities SET content_updated_at = updated_at")
    op.execute(PRODUCT_MATCH_SQL)
    op.execute(MATERIAL_MATCH_SQL)
    op.execute(PRINTING_MATCH_SQL)
    op.execute(_archive_sql("_m2_product", "product_type"))
    op.execute(_archive_sql("_m2_material", "materials"))
    op.execute(_archive_sql("_m2_printing", "printing"))
    op.execute(APPLY_PRODUCT_SQL)
    op.execute(_apply_values_sql("_m2_material", "material"))
    op.execute(_apply_values_sql("_m2_printing", "printing_method"))
    op.execute(FLAG_SQL)
    for table in ("_m2_product", "_m2_material", "_m2_printing"):
        op.execute(f"DROP TABLE {table}")
    op.execute(GUARD_SQL)

    op.drop_index("ix_capabilities_materials_gin", table_name="capabilities")
    op.drop_index("ix_capabilities_printing_gin", table_name="capabilities")
    op.drop_index(op.f("ix_capabilities_product_type"), table_name="capabilities")
    op.drop_column("capabilities", "printing")
    op.drop_column("capabilities", "materials")
    op.drop_column("capabilities", "product_type")


def downgrade() -> None:
    if not op.get_context().as_sql:
        bind = op.get_bind()
        if bind.execute(text("SELECT count(*) FROM capabilities")).scalar():
            raise MigrationBlockedError(
                "capabilities exist; their free-text values were archived and dropped"
            )
    op.execute(DOWNGRADE_GUARD_SQL)  # a guard inside offline scripts too
    op.add_column(
        "capabilities",
        sa.Column("product_type", sa.String(60), server_default="", nullable=False),
    )
    op.alter_column("capabilities", "product_type", server_default=None)
    op.add_column(
        "capabilities",
        sa.Column(
            "materials",
            sa.ARRAY(sa.String(50)),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )
    op.add_column(
        "capabilities",
        sa.Column(
            "printing",
            sa.ARRAY(sa.String(50)),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )
    op.create_index(
        op.f("ix_capabilities_product_type"), "capabilities", ["product_type"]
    )
    op.create_index(
        "ix_capabilities_printing_gin",
        "capabilities",
        ["printing"],
        postgresql_using="gin",
    )
    op.create_index(
        "ix_capabilities_materials_gin",
        "capabilities",
        ["materials"],
        postgresql_using="gin",
    )
    op.drop_index("ix_capability_values_value_id", table_name="capability_values")
    op.drop_table("capability_values")
    op.drop_index("ix_capabilities_product_type_id", table_name="capabilities")
    op.drop_index("ix_capabilities_packaging_type_id", table_name="capabilities")
    op.drop_constraint(
        op.f("fk_capabilities_updated_by_users"), "capabilities", type_="foreignkey"
    )
    op.drop_constraint(
        "fk_capabilities_product_type", "capabilities", type_="foreignkey"
    )
    op.drop_constraint(
        "fk_capabilities_packaging_type", "capabilities", type_="foreignkey"
    )
    for name in (
        "version_positive",
        "size_order",
        "size_max_range",
        "size_min_range",
        "lead_time_unit_known",
        "lead_time_whole_weeks",
        "moq_unit_known",
        "product_type_needs_packaging_type",
        "packaging_type_list_fixed",
        "offering_known",
    ):
        op.drop_constraint(
            op.f(f"ck_capabilities_{name}"), "capabilities", type_="check"
        )
    for column in (
        "updated_by",
        "needs_mapping",
        "content_updated_at",
        "version",
        "sort_order",
        "size_max_mm",
        "size_min_mm",
        "lead_time_unit",
        "moq_unit",
        "product_type_id",
        "packaging_type_list",
        "packaging_type_id",
        "offering",
    ):
        op.drop_column("capabilities", column)
