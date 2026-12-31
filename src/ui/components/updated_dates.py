"""Labels and texts of the two "updated here" date inputs of Search and Documents.

The day is the one on which the text was last saved here, not a date of the law.
"""

from __future__ import annotations

from datetime import date

FROM_LABEL = "Updated here from"
TO_LABEL = "Updated here to"
CAPTION = "The day the text was last saved here. Not the date of the law."
BAD_ORDER = "The first date must not be after the last date."
# The default range of a date input is ten years around today, too short for old rows.
FIRST_DAY = date(2000, 1, 1)
LAST_DAY = date(2100, 12, 31)
