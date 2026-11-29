"""Date parsing and helpers. "Today" is the local calendar date."""

from __future__ import annotations

import re
from datetime import date, datetime, timezone

from .errors import LedgerError

_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def parse_due(value: str) -> str:
    """Validate a YYYY-MM-DD string and return it unchanged."""
    if not isinstance(value, str) or not _DATE_RE.fullmatch(value):
        raise LedgerError(f"invalid date {value!r}; expected YYYY-MM-DD")
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        raise LedgerError(f"invalid date {value!r}; expected a real calendar date") from None
    return value


def to_date(value: str) -> date:
    """Convert a validated YYYY-MM-DD string to a date."""
    return datetime.strptime(value, "%Y-%m-%d").date()


def today_local() -> date:
    """Today's date in the local timezone."""
    return date.today()


def utc_now_iso() -> str:
    """Current UTC time as ISO-8601 with a trailing Z."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
