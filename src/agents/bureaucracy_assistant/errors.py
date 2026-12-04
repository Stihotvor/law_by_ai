"""Errors raised by the bureaucracy assistant."""


class BureaucracyAssistantError(Exception):
    """Base class for bureaucracy assistant errors."""


class QuestionTooLongError(BureaucracyAssistantError):
    """The question is longer than the allowed limit."""
