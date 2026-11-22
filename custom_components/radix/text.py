"""Text limits shared by the to-do entity and the importer."""
from __future__ import annotations

from .const import MAX_TEXT


def truncate_utf16(text: str, limit: int = MAX_TEXT) -> str:
    """Cut to `limit` UTF-16 code units (what Radix counts), never inside a surrogate pair."""
    units = 0
    for n, ch in enumerate(text):
        units += 2 if ord(ch) > 0xFFFF else 1
        if units > limit:
            return text[:n]
    return text
