"""The agreed terms of an order and their hash (PD5-18; data model section 5).

``AgreedTerms`` holds every value the award fixes: the order's typed
columns, its items, charges and documents, and the RFQ items it does not
cover (``excluded_items``, PD5-54). ``canonical_json`` renders them with
sorted keys, decimals as strings at their column's scale, dates in ISO 8601
and ``snapshot_version`` 1; ``snapshot_sha256`` is the SHA-256 of that text.
The award transaction stores both the values and the hash; U-07 rebuilds
the JSON from the stored rows (``from_order``) and compares the hash.
Pure: no I/O.
"""

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

SNAPSHOT_VERSION = 1

_AMOUNT = Decimal("0.01")
_RATE = Decimal("0.01")
_UNIT_PRICE = Decimal("0.0001")
_QUANTITY = Decimal("0.001")


def _dec(value: Decimal | None, exp: Decimal) -> str | None:
    # Values come from NUMERIC columns of that scale; quantize() makes the
    # text independent of how the Decimal was built ("2.5" and "2.5000").
    return None if value is None else format(value.quantize(exp), "f")


def _day(value: date) -> str:
    return value.isoformat()


@dataclass(frozen=True)
class ExcludedItem:
    rfq_item_id: uuid.UUID
    position: int
    name: str
    quantity: Decimal
    unit: str

    def as_json(self) -> dict[str, Any]:
        return {
            "rfq_item_id": str(self.rfq_item_id),
            "position": self.position,
            "name": self.name,
            "quantity": _dec(self.quantity, _QUANTITY),
            "unit": self.unit,
        }


@dataclass(frozen=True)
class AgreedItem:
    position: int
    rfq_item_id: uuid.UUID
    name: str
    packaging_type_label: str
    product_type_label: str | None
    material_label: str
    printing_method_label: str | None
    finish_labels: tuple[str, ...]
    length_mm: int | None
    width_mm: int | None
    height_mm: int | None
    colors_count: int | None
    quality_requirements: str | None
    item_notes: str | None
    attributes: tuple[tuple[str, str], ...]
    requested_quantity: Decimal
    requested_unit: str
    offered_quantity: Decimal
    offered_unit: str
    unit_price: Decimal
    line_total: Decimal
    moq: Decimal | None
    lead_days: int
    deviates: bool
    deviation_note: str | None
    line_notes: str | None

    def attributes_json(self) -> list[dict[str, str]]:
        return [{"name": n, "value": v} for n, v in self.attributes]

    def as_json(self) -> dict[str, Any]:
        return {
            "position": self.position,
            "rfq_item_id": str(self.rfq_item_id),
            "name": self.name,
            "packaging_type_label": self.packaging_type_label,
            "product_type_label": self.product_type_label,
            "material_label": self.material_label,
            "printing_method_label": self.printing_method_label,
            "finish_labels": list(self.finish_labels),
            "length_mm": self.length_mm,
            "width_mm": self.width_mm,
            "height_mm": self.height_mm,
            "colors_count": self.colors_count,
            "quality_requirements": self.quality_requirements,
            "item_notes": self.item_notes,
            "attributes": self.attributes_json(),
            "requested_quantity": _dec(self.requested_quantity, _QUANTITY),
            "requested_unit": self.requested_unit,
            "offered_quantity": _dec(self.offered_quantity, _QUANTITY),
            "offered_unit": self.offered_unit,
            "unit_price": _dec(self.unit_price, _UNIT_PRICE),
            "line_total": _dec(self.line_total, _AMOUNT),
            "moq": _dec(self.moq, _QUANTITY),
            "lead_days": self.lead_days,
            "deviates": self.deviates,
            "deviation_note": self.deviation_note,
            "line_notes": self.line_notes,
        }


@dataclass(frozen=True)
class AgreedCharge:
    position: int
    kind: str
    description: str | None
    amount: Decimal

    def as_json(self) -> dict[str, Any]:
        return {
            "position": self.position,
            "kind": self.kind,
            "description": self.description,
            "amount": _dec(self.amount, _AMOUNT),
        }


@dataclass(frozen=True)
class AgreedDocument:
    position: int
    file_id: uuid.UUID
    owner_org_id: uuid.UUID
    source: str  # "rfq" (the buyer's) or "quotation" (the factory's)

    def as_json(self) -> dict[str, Any]:
        return {
            "position": self.position,
            "file_id": str(self.file_id),
            "owner_org_id": str(self.owner_org_id),
            "source": self.source,
        }


@dataclass(frozen=True)
class AgreedTerms:
    rfq_number: int
    rfq_title: str
    buyer_name: str
    factory_name: str
    currency: str
    items_subtotal: Decimal
    charges_total: Decimal
    vat_treatment: str
    tax_rate_percent: Decimal
    tax_amount: Decimal
    total: Decimal
    payment_terms: str
    deposit_percent: Decimal | None
    net_days: int | None
    payment_note: str | None
    delivery_method: str
    delivery_days: int
    delivery_governorate_label: str
    delivery_address: str | None
    target_delivery_date: date
    valid_until: date
    commercial_notes: str
    rfq_item_count: int
    items: tuple[AgreedItem, ...]
    charges: tuple[AgreedCharge, ...]
    documents: tuple[AgreedDocument, ...]
    excluded_items: tuple[ExcludedItem, ...]

    def excluded_json(self) -> list[dict[str, Any]]:
        return [e.as_json() for e in self.excluded_items]

    def as_json(self) -> dict[str, Any]:
        return {
            "snapshot_version": SNAPSHOT_VERSION,
            "rfq_number": self.rfq_number,
            "rfq_title": self.rfq_title,
            "buyer_name": self.buyer_name,
            "factory_name": self.factory_name,
            "currency": self.currency,
            "items_subtotal": _dec(self.items_subtotal, _AMOUNT),
            "charges_total": _dec(self.charges_total, _AMOUNT),
            "vat_treatment": self.vat_treatment,
            "tax_rate_percent": _dec(self.tax_rate_percent, _RATE),
            "tax_amount": _dec(self.tax_amount, _AMOUNT),
            "total": _dec(self.total, _AMOUNT),
            "payment_terms": self.payment_terms,
            "deposit_percent": _dec(self.deposit_percent, _RATE),
            "net_days": self.net_days,
            "payment_note": self.payment_note,
            "delivery_method": self.delivery_method,
            "delivery_days": self.delivery_days,
            "delivery_governorate_label": self.delivery_governorate_label,
            "delivery_address": self.delivery_address,
            "target_delivery_date": _day(self.target_delivery_date),
            "valid_until": _day(self.valid_until),
            "commercial_notes": self.commercial_notes,
            "rfq_item_count": self.rfq_item_count,
            "items": [
                i.as_json() for i in sorted(self.items, key=lambda i: i.position)
            ],
            "charges": [
                c.as_json() for c in sorted(self.charges, key=lambda c: c.position)
            ],
            "documents": [
                d.as_json() for d in sorted(self.documents, key=lambda d: d.position)
            ],
            "excluded_items": [
                e.as_json()
                for e in sorted(self.excluded_items, key=lambda e: e.position)
            ],
        }


def canonical_json(terms: AgreedTerms) -> str:
    return json.dumps(
        terms.as_json(), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def snapshot_sha256(terms: AgreedTerms) -> str:
    return hashlib.sha256(canonical_json(terms).encode("utf-8")).hexdigest()
