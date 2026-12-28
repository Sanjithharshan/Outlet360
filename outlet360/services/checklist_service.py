"""Dynamic, category-specific outlet conversation checklists (max 5 questions)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ChecklistQuestion:
    """Definition of a single checklist question."""

    key: str
    label: str
    input_type: str  # 'yes_no' | 'dropdown' | 'number' | 'text'
    mandatory: bool = False
    options: tuple[str, ...] = ()
    help_text: str = ""


# Category checklists tailored to the 4 outlet types in outlets.csv (max 5 questions each)
CATEGORY_CHECKLISTS: dict[str, list[ChecklistQuestion]] = {
    "Premium Reseller": [
        ChecklistQuestion(
            key="demo_uptime",
            label="Are live iPhone demo units powered and compliant?",
            input_type="yes_no",
            mandatory=True,
        ),
        ChecklistQuestion(
            key="pro_stock_units",
            label="Current Pro / Pro Max stock on hand (units)",
            input_type="number",
            mandatory=True,
        ),
        ChecklistQuestion(
            key="promo_challenge",
            label="Primary sell-out challenge this month",
            input_type="dropdown",
            mandatory=True,
            options=(
                "No major challenge",
                "EMI / Finance approval",
                "Stock availability (Pro models)",
                "Competitor discounting",
                "Staff product training",
            ),
        ),
        ChecklistQuestion(
            key="support_needed",
            label="Support requested (merchandising / ISD / scheme)",
            input_type="text",
            mandatory=False,
        ),
        ChecklistQuestion(
            key="next_order_units",
            label="Expected next order (units)",
            input_type="number",
            mandatory=False,
        ),
    ],
    "Mobile Specialist": [
        ChecklistQuestion(
            key="brand_share_trend",
            label="Apple sell-out trend vs. last month",
            input_type="dropdown",
            mandatory=True,
            options=("Growing", "Stable", "Declining"),
        ),
        ChecklistQuestion(
            key="display_visible",
            label="iPhone counter/window display clearly visible?",
            input_type="yes_no",
            mandatory=True,
        ),
        ChecklistQuestion(
            key="fast_mover_gap",
            label="Any fast-moving model out of stock?",
            input_type="yes_no",
            mandatory=True,
        ),
        ChecklistQuestion(
            key="next_order_units",
            label="Next order commitment (units)",
            input_type="number",
            mandatory=False,
        ),
        ChecklistQuestion(
            key="key_blocker",
            label="Key blocker or competitor pressure",
            input_type="text",
            mandatory=False,
        ),
    ],
    "General Trade": [
        ChecklistQuestion(
            key="active_iphone_stock",
            label="Currently stocking Apple iPhones?",
            input_type="yes_no",
            mandatory=True,
        ),
        ChecklistQuestion(
            key="primary_concern",
            label="Main barrier to higher iPhone billing",
            input_type="dropdown",
            mandatory=True,
            options=(
                "None — ordering regularly",
                "Working capital / Credit limit",
                "Low local demand",
                "Margin / Scheme clarity",
                "Prefer competing brands",
            ),
        ),
        ChecklistQuestion(
            key="scheme_explained",
            label="Latest trade scheme & margin explained?",
            input_type="yes_no",
            mandatory=True,
        ),
        ChecklistQuestion(
            key="next_order_units",
            label="Potential next order (units)",
            input_type="number",
            mandatory=False,
        ),
        ChecklistQuestion(
            key="support_note",
            label="Support needed to restart/grow billing",
            input_type="text",
            mandatory=False,
        ),
    ],
    "Multi-Yard": [
        ChecklistQuestion(
            key="multi_branch_sync",
            label="Inventory aligned across branches?",
            input_type="yes_no",
            mandatory=True,
        ),
        ChecklistQuestion(
            key="allocation_priority",
            label="Primary requirement for next allocation",
            input_type="dropdown",
            mandatory=True,
            options=(
                "Base models volume",
                "Pro models allocation",
                "Credit extension",
                "Marketing / BTL support",
            ),
        ),
        ChecklistQuestion(
            key="next_order_units",
            label="Committed bulk order (units)",
            input_type="number",
            mandatory=True,
        ),
        ChecklistQuestion(
            key="support_note",
            label="Commercial / logistics support requested",
            input_type="text",
            mandatory=False,
        ),
    ],
}

DEFAULT_CHECKLIST: list[ChecklistQuestion] = CATEGORY_CHECKLISTS["General Trade"]


def get_checklist_for_category(outlet_type: str | None) -> list[ChecklistQuestion]:
    """Return the checklist (max 5 questions) for a given outlet category."""
    if not outlet_type:
        return DEFAULT_CHECKLIST
    return CATEGORY_CHECKLISTS.get(outlet_type.strip(), DEFAULT_CHECKLIST)


def validate_checklist_responses(
    outlet_type: str | None,
    responses: dict[str, Any],
) -> list[str]:
    """Validate mandatory presence and input types; return list of error messages."""
    questions = get_checklist_for_category(outlet_type)
    errors: list[str] = []
    for q in questions:
        val = responses.get(q.key)
        is_empty = val is None or (isinstance(val, str) and not val.strip())
        if is_empty:
            if q.mandatory:
                errors.append(q.label)
            continue

        if q.input_type == "yes_no" and val not in ("Yes", "No"):
            errors.append(f"{q.label} (must be Yes or No)")
        elif q.input_type == "dropdown" and val not in q.options:
            errors.append(f"{q.label} (invalid option)")
        elif q.input_type == "number":
            if isinstance(val, bool) or not isinstance(val, (int, float)) or val < 0:
                errors.append(f"{q.label} (must be a non-negative number)")
        elif q.input_type == "text" and not isinstance(val, str):
            errors.append(f"{q.label} (must be text)")
    return errors
