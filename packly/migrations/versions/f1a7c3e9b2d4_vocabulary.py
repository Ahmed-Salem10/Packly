"""Phase 4, Step 4.0 (M0): controlled vocabulary, legacy archive and mapping.

Creates ``vocabulary_values`` (one table, typed composite-FK targets),
``catalog_legacy_values`` (append-only archive of migrated free text) and
``catalog_legacy_mappings`` (audited manual mappings), seeds the reference
data (PD-12) and allows the vocabulary audit actions.

Seed evidence (PD-12: no invented taxonomy): the 27 governorates of Egypt;
packaging types, product types, materials, printing methods, finishes and
services only where they appear in the reference designs (`_1`, `packly_1`,
`packly_9`) or in existing catalog rows (`box`, `bag`, `cup`).

Forward-only (TD-10): the downgrade refuses once anything beyond the seed
exists (a staff-created or edited value, an archive row, a mapping, or a
vocabulary audit event).

Revision ID: f1a7c3e9b2d4
Revises: e8a1b4c7d2f9
Create Date: 2026-12-08
"""

import importlib.util
import uuid
from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text
from sqlalchemy.dialects import postgresql

revision: str = "f1a7c3e9b2d4"
down_revision: str | Sequence[str] | None = "e8a1b4c7d2f9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _load(name: str, alias: str):
    path = Path(__file__).with_name(name)
    spec = importlib.util.spec_from_file_location(alias, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_FILES = _load("e8a1b4c7d2f9_files.py", "_audit_files_for_vocabulary")
_JOBS = _FILES._JOBS
PREVIOUS_AUDIT_METADATA: dict[str, tuple[str, ...]] = dict(_FILES.AUDIT_METADATA)
AUDIT_METADATA: dict[str, tuple[str, ...]] = {
    **PREVIOUS_AUDIT_METADATA,
    "vocabulary.created": ("list", "code"),
    "vocabulary.updated": ("list", "code", "fields"),
    "vocabulary.deactivated": ("list", "code"),
    "vocabulary.reactivated": ("list", "code"),
    "vocabulary.legacy_mapped": ("source_column", "list"),
}

LISTS = (
    "governorate",
    "packaging_type",
    "product_type",
    "material",
    "printing_method",
    "finish",
    "service",
)

# (code, label_ar, label_en, aliases)
GOVERNORATES: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("cairo", "القاهرة", "Cairo", ("القاهره",)),
    ("giza", "الجيزة", "Giza", ("الجيزه", "gizah")),
    ("alexandria", "الإسكندرية", "Alexandria", ("الاسكندرية", "الاسكندريه", "alex")),
    ("qalyubia", "القليوبية", "Qalyubia", ("القليوبيه", "qaliubiya")),
    ("sharqia", "الشرقية", "Sharqia", ("الشرقيه", "sharkia")),
    ("dakahlia", "الدقهلية", "Dakahlia", ("الدقهليه",)),
    ("gharbia", "الغربية", "Gharbia", ("الغربيه",)),
    ("monufia", "المنوفية", "Monufia", ("المنوفيه", "menoufia")),
    ("beheira", "البحيرة", "Beheira", ("البحيره", "behira")),
    ("kafr_el_sheikh", "كفر الشيخ", "Kafr El Sheikh", ("kafr elsheikh",)),
    ("damietta", "دمياط", "Damietta", ()),
    ("port_said", "بورسعيد", "Port Said", ("بور سعيد", "portsaid")),
    ("ismailia", "الإسماعيلية", "Ismailia", ("الاسماعيلية", "الاسماعيليه")),
    ("suez", "السويس", "Suez", ()),
    ("faiyum", "الفيوم", "Faiyum", ("fayoum",)),
    ("beni_suef", "بني سويف", "Beni Suef", ("bani suef",)),
    ("minya", "المنيا", "Minya", ()),
    ("asyut", "أسيوط", "Asyut", ("اسيوط", "assiut")),
    ("sohag", "سوهاج", "Sohag", ()),
    ("qena", "قنا", "Qena", ()),
    ("luxor", "الأقصر", "Luxor", ("الاقصر",)),
    ("aswan", "أسوان", "Aswan", ("اسوان",)),
    ("red_sea", "البحر الأحمر", "Red Sea", ("البحر الاحمر",)),
    ("new_valley", "الوادي الجديد", "New Valley", ()),
    ("matrouh", "مطروح", "Matrouh", ("مرسى مطروح",)),
    ("north_sinai", "شمال سيناء", "North Sinai", ()),
    ("south_sinai", "جنوب سيناء", "South Sinai", ()),
)

PACKAGING_TYPES = (
    ("box", "علب", "Boxes", ("boxes", "علبة", "علب كرتون")),
    ("bag", "أكياس", "Bags", ("bags", "كيس", "أكياس ورقية")),
    ("cup", "أكواب", "Cups", ("cups", "كوب", "أكواب ورقية")),
    ("food_wrap", "ورق تغليف غذائي", "Food wrap paper", ("ورق غذائي",)),
    ("flexible_packaging", "تغليف مرن", "Flexible packaging", ("التغليف المرن",)),
)
# (code, parent packaging type, label_ar, label_en, aliases)
PRODUCT_TYPES = (
    ("pizza_box", "box", "علب بيتزا", "Pizza boxes", ()),
    ("burger_box", "box", "علب برجر", "Burger boxes", ()),
    ("paper_bag_handle", "bag", "أكياس ورقية بمقبض", "Paper bags with handles", ()),
    ("double_wall_cup", "cup", "أكواب دبل وول", "Double-wall cups", ()),
)
MATERIALS = (
    ("kraft", "ورق كرافت", "Kraft paper", ("كرافت",)),
    ("corrugated", "كرتون مضلع", "Corrugated board", ()),
    ("duplex", "كرتون دوبلكس", "Duplex board", ("دوبلكس",)),
    ("food_grade_plastic", "بلاستيك غذائي", "Food-grade plastic", ()),
    ("pp", "PP", "Polypropylene", ("polypropylene",)),
    ("pe", "PE", "Polyethylene", ("polyethylene",)),
)
PRINTING_METHODS = (
    ("offset", "أوفست", "Offset", ("طباعة أوفست",)),
    ("flexo", "فلكسو", "Flexo", ("طباعة فلكسو", "flexographic")),
    ("digital", "ديجيتال", "Digital", ("طباعة ديجيتال",)),
    ("screen", "سلك سكرين", "Screen printing", ("silk screen", "screen printing")),
)
FINISHES = (("foil_stamping", "بصمة", "Foil stamping", ("البصمة",)),)
SERVICES = (("custom_printing", "طباعة حسب الطلب", "Custom printing", ()),)


def seed_rows() -> list[dict]:
    """The seed as rows with fixed ids derived from (list, code)."""

    def vid(list_name: str, code: str) -> uuid.UUID:
        return uuid.uuid5(uuid.NAMESPACE_URL, f"packly:vocabulary:{list_name}:{code}")

    rows: list[dict] = []

    def add(list_name, entries):
        for order, (code, ar, en, aliases) in enumerate(entries):
            rows.append(
                dict(
                    id=vid(list_name, code),
                    list=list_name,
                    code=code,
                    label_ar=ar,
                    label_en=en,
                    parent_id=None,
                    parent_list=None,
                    aliases=list(aliases),
                    sort_order=order,
                )
            )

    add("governorate", GOVERNORATES)
    add("packaging_type", PACKAGING_TYPES)
    for order, (code, parent, ar, en, aliases) in enumerate(PRODUCT_TYPES):
        rows.append(
            dict(
                id=vid("product_type", code),
                list="product_type",
                code=code,
                label_ar=ar,
                label_en=en,
                parent_id=vid("packaging_type", parent),
                parent_list="packaging_type",
                aliases=list(aliases),
                sort_order=order,
            )
        )
    add("material", MATERIALS)
    add("printing_method", PRINTING_METHODS)
    add("finish", FINISHES)
    add("service", SERVICES)
    return rows


def _replace(actions: dict[str, tuple[str, ...]]) -> None:
    op.drop_constraint(
        op.f("ck_audit_events_action_known"), "audit_events", type_="check"
    )
    op.drop_constraint(
        op.f("ck_audit_events_metadata_allowed"), "audit_events", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_audit_events_action_known"),
        "audit_events",
        f"action IN ({_JOBS._quoted(tuple(actions))})",
    )
    op.create_check_constraint(
        op.f("ck_audit_events_metadata_allowed"),
        "audit_events",
        _JOBS.metadata_check_sql(actions),
    )


def upgrade() -> None:
    quoted = ", ".join(f"'{v}'" for v in LISTS)
    op.create_table(
        "vocabulary_values",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("list", sa.String(20), nullable=False),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("label_ar", sa.String(80), nullable=False),
        sa.Column("label_en", sa.String(80), nullable=True),
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("parent_list", sa.String(20), nullable=True),
        sa.Column(
            "aliases",
            postgresql.ARRAY(sa.String(80)),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column(
            "active", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column(
            "sort_order", sa.SmallInteger(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            f"list IN ({quoted})", name=op.f("ck_vocabulary_values_list_known")
        ),
        sa.CheckConstraint(
            "code ~ '^[a-z0-9_]{1,40}$'", name=op.f("ck_vocabulary_values_code_format")
        ),
        sa.CheckConstraint(
            "(list = 'product_type') = (parent_id IS NOT NULL)",
            name=op.f("ck_vocabulary_values_parent_only_for_product_type"),
        ),
        sa.CheckConstraint(
            "(parent_id IS NULL) = (parent_list IS NULL)",
            name=op.f("ck_vocabulary_values_parent_list_matches"),
        ),
        sa.CheckConstraint(
            "parent_list IS NULL OR parent_list = 'packaging_type'",
            name=op.f("ck_vocabulary_values_parent_is_packaging_type"),
        ),
        sa.CheckConstraint(
            "char_length(btrim(label_ar)) > 0",
            name=op.f("ck_vocabulary_values_label_ar_present"),
        ),
        sa.CheckConstraint(
            "version > 0", name=op.f("ck_vocabulary_values_version_positive")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_vocabulary_values")),
        sa.UniqueConstraint("list", "code", name="uq_vocabulary_values_list_code"),
        sa.UniqueConstraint("id", "list", name="uq_vocabulary_values_id_list"),
        sa.UniqueConstraint(
            "id", "parent_id", name="uq_vocabulary_values_id_parent_id"
        ),
        sa.ForeignKeyConstraint(
            ["parent_id", "parent_list"],
            ["vocabulary_values.id", "vocabulary_values.list"],
            name="fk_vocabulary_values_parent",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["users.id"],
            name=op.f("fk_vocabulary_values_updated_by_users"),
            ondelete="SET NULL",
        ),
    )
    op.create_index(
        "uq_vocabulary_values_list_label_ar",
        "vocabulary_values",
        ["list", sa.text("lower(label_ar)")],
        unique=True,
    )
    op.create_table(
        "catalog_legacy_values",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_table", sa.String(40), nullable=False),
        sa.Column("source_column", sa.String(40), nullable=False),
        sa.Column("row_id", sa.Uuid(), nullable=False),
        sa.Column("original_text", sa.String(200), nullable=False),
        sa.Column("result", sa.String(10), nullable=False),
        sa.Column("matched_value_id", sa.Uuid(), nullable=True),
        sa.Column(
            "migrated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "result IN ('exact', 'alias', 'unmatched')",
            name=op.f("ck_catalog_legacy_values_result_known"),
        ),
        sa.CheckConstraint(
            "(result = 'unmatched') = (matched_value_id IS NULL)",
            name=op.f("ck_catalog_legacy_values_match_matches_result"),
        ),
        sa.ForeignKeyConstraint(
            ["matched_value_id"],
            ["vocabulary_values.id"],
            name=op.f("fk_catalog_legacy_values_matched_value_id_vocabulary_values"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_catalog_legacy_values")),
    )
    op.create_index(
        "ix_catalog_legacy_values_unmatched",
        "catalog_legacy_values",
        ["source_table", "source_column"],
        postgresql_where=sa.text("result = 'unmatched'"),
    )
    op.create_index(
        "ix_catalog_legacy_values_row_id", "catalog_legacy_values", ["row_id"]
    )
    op.create_table(
        "catalog_legacy_mappings",
        sa.Column("archive_id", sa.Uuid(), nullable=False),
        sa.Column("value_id", sa.Uuid(), nullable=False),
        sa.Column("mapped_by", sa.Uuid(), nullable=True),
        sa.Column(
            "mapped_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["archive_id"],
            ["catalog_legacy_values.id"],
            name=op.f("fk_catalog_legacy_mappings_archive_id_catalog_legacy_values"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["value_id"],
            ["vocabulary_values.id"],
            name=op.f("fk_catalog_legacy_mappings_value_id_vocabulary_values"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["mapped_by"],
            ["users.id"],
            name=op.f("fk_catalog_legacy_mappings_mapped_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("archive_id", name=op.f("pk_catalog_legacy_mappings")),
    )
    # The archive is append-only: the original text must survive any mapping.
    op.execute(
        """
        CREATE FUNCTION catalog_legacy_values_append_only() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'catalog_legacy_values is append-only';
        END;
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER catalog_legacy_values_append_only "
        "BEFORE UPDATE OR DELETE ON catalog_legacy_values "
        "FOR EACH ROW EXECUTE FUNCTION catalog_legacy_values_append_only()"
    )
    op.execute(
        "CREATE TRIGGER catalog_legacy_values_no_truncate "
        "BEFORE TRUNCATE ON catalog_legacy_values "
        "FOR EACH STATEMENT EXECUTE FUNCTION catalog_legacy_values_append_only()"
    )
    table = sa.table(
        "vocabulary_values",
        sa.column("id", sa.Uuid()),
        sa.column("list", sa.String()),
        sa.column("code", sa.String()),
        sa.column("label_ar", sa.String()),
        sa.column("label_en", sa.String()),
        sa.column("parent_id", sa.Uuid()),
        sa.column("parent_list", sa.String()),
        sa.column("aliases", postgresql.ARRAY(sa.String())),
        sa.column("sort_order", sa.SmallInteger()),
    )
    rows = seed_rows()
    # Parents first: the self-referencing FK is checked per statement.
    op.bulk_insert(table, [r for r in rows if r["parent_id"] is None])
    op.bulk_insert(table, [r for r in rows if r["parent_id"] is not None])
    _replace(AUDIT_METADATA)


def _blocked() -> str | None:
    bind = op.get_bind()
    seed = {(r["list"], r["code"]) for r in seed_rows()}
    for list_name, code, version, updated_by in bind.execute(
        text("SELECT list, code, version, updated_by FROM vocabulary_values")
    ):
        if (list_name, code) not in seed or version != 1 or updated_by is not None:
            return "vocabulary values beyond the seed exist"
    if bind.execute(text("SELECT count(*) FROM catalog_legacy_values")).scalar():
        return "legacy archive rows exist"
    if bind.execute(text("SELECT count(*) FROM catalog_legacy_mappings")).scalar():
        return "legacy mappings exist"
    if bind.execute(
        text("SELECT count(*) FROM audit_events WHERE action LIKE 'vocabulary.%'")
    ).scalar():
        return "vocabulary audit events exist; audit_events is append-only"
    return None


def downgrade() -> None:
    if not op.get_context().as_sql:
        reason = _blocked()
        if reason:
            raise _JOBS._BASE.MigrationBlockedError(reason)
    _replace(PREVIOUS_AUDIT_METADATA)
    op.drop_table("catalog_legacy_mappings")
    op.execute(
        "DROP TRIGGER catalog_legacy_values_no_truncate ON catalog_legacy_values"
    )
    op.execute(
        "DROP TRIGGER catalog_legacy_values_append_only ON catalog_legacy_values"
    )
    op.drop_index("ix_catalog_legacy_values_row_id", table_name="catalog_legacy_values")
    op.drop_index(
        "ix_catalog_legacy_values_unmatched", table_name="catalog_legacy_values"
    )
    op.drop_table("catalog_legacy_values")
    op.execute("DROP FUNCTION catalog_legacy_values_append_only()")
    op.drop_index("uq_vocabulary_values_list_label_ar", table_name="vocabulary_values")
    op.drop_table("vocabulary_values")
