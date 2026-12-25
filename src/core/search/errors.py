"""Errors of the search sources and of the search. No I/O, no imports from the project."""


class SearchSourceError(RuntimeError):
    """One search source cannot answer now. The search goes on with the other source.

    The vector store and the embedding client raise subclasses of it.
    """


class SearchUnavailableError(RuntimeError):
    """The search has no answer: every source failed, or the documents cannot be read."""
