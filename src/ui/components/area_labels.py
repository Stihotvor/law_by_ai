"""Labels of the areas of law, shared by the Documents and Search pages."""

from data.models import LegalArea

AREA_LABELS: dict[str, str] = {
    LegalArea.FAMILY.value: "Family",
    LegalArea.CHILD_CARE.value: "Child care",
    LegalArea.TAXES.value: "Taxes",
    LegalArea.ANTI_DISCRIMINATION.value: "Anti-discrimination",
}
