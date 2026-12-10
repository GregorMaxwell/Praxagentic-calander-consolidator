"""Core data types shared by sources, the sync engine and targets."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Optional, Union

#: Every event calsync writes carries this UID suffix. It is how calsync
#: recognises its own events (so it never touches anything else) and how it
#: avoids mirroring its own copies back in a loop.
UID_SUFFIX = "@calsync"

When = Union[date, datetime]


def iso(value: When) -> str:
    """Stable ISO string: datetimes in UTC, dates as YYYY-MM-DD."""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    return value.isoformat()


@dataclass
class MirrorEvent:
    """One event occurrence as it should appear in the target calendar."""

    sync_id: str
    source: str
    summary: str
    start: When
    end: When
    all_day: bool
    description: str = ""
    location: str = ""
    url: str = ""
    status: str = "CONFIRMED"  # CONFIRMED or TENTATIVE
    busy: bool = True
    origin_uid: str = ""

    @property
    def uid(self) -> str:
        return f"{self.sync_id}{UID_SUFFIX}"

    def content_hash(self) -> str:
        """Short hash of everything that is written to the target.

        If this changes between runs, the target copy is updated.
        """
        payload = {
            "source": self.source,
            "summary": self.summary,
            "description": self.description,
            "location": self.location,
            "url": self.url,
            "status": self.status,
            "busy": self.busy,
            "all_day": self.all_day,
            "start": iso(self.start),
            "end": iso(self.end),
        }
        raw = json.dumps(payload, sort_keys=True).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()[:16]

    def description_with_url(self) -> str:
        """Description plus URL, for targets that have no URL field."""
        if self.url and self.url not in self.description:
            return f"{self.description}\n\n{self.url}".strip()
        return self.description


@dataclass
class ManagedRef:
    """An event already in the target that calsync created earlier."""

    sync_id: str
    source: str
    content_hash: str
    handle: Optional[Any] = None  # target-specific (event id, object, ...)
