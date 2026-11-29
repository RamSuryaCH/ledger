"""Errors that are expected in normal use and should be shown to the user."""


class LedgerError(Exception):
    """A user-facing error. The CLI prints the message and exits with status 1."""
