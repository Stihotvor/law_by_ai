"""Types for the parts of ``morfeusz2`` (untyped) that the project calls."""

IGNORE_CASE: int

# orth, lemma, tag, names, labels
_Interpretation = tuple[str, str, str, list[str], list[str]]

class Morfeusz:
    def __init__(self, *, case_handling: int = ...) -> None: ...
    # Each item is (start node, end node, interpretation) with the default options.
    def analyse(self, text: str) -> list[tuple[int, int, _Interpretation]]: ...
