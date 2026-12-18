"""Phase 6A matching: constants shared by the oracle and the SQL matcher.

Plan v2 section 3.7.1: the oracle (``rules.py``) and the SQL statement
(6A.4) both take their status codes, ranks and fixed values from here, so
neither carries its own copy of a literal. Standard library only.

The status codes are internal identifiers. The API field names and their
Arabic labels are fixed with the route (6A.5), not here.
"""

from typing import Final

# DT-01 (C1): only product capabilities are candidates.
OFFERING_PRODUCT: Final = "product"

# Product type of the chosen capability (DT-05 to DT-08).
PRODUCT_TYPE_CONFIRMED: Final = "confirmed"
PRODUCT_TYPE_NOT_STATED: Final = "not_stated_by_factory"
PRODUCT_TYPE_NOT_APPLICABLE: Final = "not_applicable"

# Material (DT-11 to DT-13, with D12b).
MATERIAL_CONFIRMED: Final = "confirmed"
MATERIAL_NOT_LISTED: Final = "not_listed_by_factory"
MATERIAL_NOT_STATED: Final = "not_stated_by_factory"

# MOQ (DT-14 to DT-17).
MOQ_UNVERIFIED: Final = "unverified"
MOQ_MEETS: Final = "meets_stated_minimum"
MOQ_BELOW: Final = "below_stated_minimum"

# Fit of an item (DT-18 to DT-22).
FIT_CONFIRMED: Final = "confirmed"
FIT_POSSIBLE: Final = "possible"
FIT_BELOW_MINIMUM: Final = "below_minimum"
FIT_NONE: Final = "none"

# Rank r of a (capability, item) pair (DT-18 to DT-21): lower is better.
RANK_CONFIRMED: Final = 1
RANK_POSSIBLE_TYPE_CONFIRMED: Final = 2
RANK_POSSIBLE_OTHER: Final = 3
RANK_BELOW_MINIMUM: Final = 4
COVERED_RANKS: Final = frozenset(
    {RANK_CONFIRMED, RANK_POSSIBLE_TYPE_CONFIRMED, RANK_POSSIBLE_OTHER}
)

# Why a factory is not suggested (DT-28). Internal; never shown to buyers.
EXCLUDED_NOT_LISTED: Final = "not_listed"  # I1
EXCLUDED_OUTSIDE_DELIVERY_AREA: Final = "outside_delivery_area"  # I2
EXCLUDED_INVITATION_EXISTS: Final = "invitation_exists"  # I3
EXCLUDED_CONFLICT_OF_INTEREST: Final = "conflict_of_interest"  # I4
EXCLUDED_NO_COVERED_ITEM: Final = "no_covered_item"  # I5 (D5)
