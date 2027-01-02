"""User-facing notices shared by every answer surface (ADR-0015)."""

NOT_LEGAL_ADVICE_NOTICE: str = (
    "This answer is general information, not legal advice. "
    "Check the cited sources and consult a qualified lawyer for your situation."
)

# A search answer whose closest text is far from the question; the quotes stay.
WEAK_MATCH_NOTICE: str = (
    "These quotes may not answer your question, because no text in the documents is close "
    "to it. Check the sources, or ask the relevant office."
)
