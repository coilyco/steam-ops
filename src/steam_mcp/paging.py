"""List envelopes that say what they cover before they list it (COI-793).

A consumer that caps a result keeps the head and drops the tail, so the total
and the warning serialize ahead of the rows.
"""

from __future__ import annotations

from typing import Any

DEFAULT_LIMIT = 100
MAX_LIMIT = 500


def check_bounds(limit: int, offset: int) -> None:
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"limit must be between 1 and {MAX_LIMIT}")
    if offset < 0:
        raise ValueError("offset must not be negative")


def page(items: list[Any], limit: int, offset: int) -> dict[str, Any]:
    """One bounded window over `items`, warning when it is not the whole list."""
    rows = items[offset : offset + limit]
    envelope: dict[str, Any] = {"total": len(items), "count": len(rows), "offset": offset}
    if len(rows) < len(items):
        envelope["warning"] = (
            f"Showing {len(rows)} of {len(items)} from offset {offset}. This is not the whole list."
        )
    envelope["items"] = rows
    return envelope


def unread(warning: str) -> dict[str, Any]:
    """A read that failed: null, never a zero that looks like an empty account."""
    return {"total": None, "count": None, "warning": warning, "items": None}
