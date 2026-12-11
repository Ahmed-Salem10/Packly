"""Unit lists (TD-3, PD-12): code enums mirrored by database CHECKs.

Lead time is stored normalised as ``lead_days``; ``lead_time_unit`` only
records how the factory entered it (a week is 7 days).
"""

import enum


class MoqUnit(str, enum.Enum):
    piece = "piece"
    sheet = "sheet"
    kg = "kg"
    carton = "carton"


class LeadTimeUnit(str, enum.Enum):
    day = "day"
    week = "week"


DAYS_PER_UNIT: dict[LeadTimeUnit, int] = {LeadTimeUnit.day: 1, LeadTimeUnit.week: 7}

UNIT_LABELS_AR: dict[str, dict[str, str]] = {
    "moq": {"piece": "قطعة", "sheet": "فرخ", "kg": "كيلوجرام", "carton": "كرتونة"},
    "lead_time": {"day": "يوم", "week": "أسبوع"},
}
