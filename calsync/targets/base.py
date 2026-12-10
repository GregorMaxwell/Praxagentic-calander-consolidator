"""Shared helpers for targets."""
from __future__ import annotations

from datetime import date, datetime, timezone

import icalendar

from ..model import UID_SUFFIX, ManagedRef, MirrorEvent


class Target:
    """Interface every target implements.

    list_managed must return ONLY events calsync created, overlapping the window.
    """

    def list_managed(self, start: datetime, end: datetime) -> list[ManagedRef]:
        raise NotImplementedError

    def create(self, ev: MirrorEvent) -> None:
        raise NotImplementedError

    def update(self, ref: ManagedRef, ev: MirrorEvent) -> None:
        raise NotImplementedError

    def delete(self, ref: ManagedRef) -> None:
        raise NotImplementedError

    def close(self) -> None:
        pass


def to_vevent(ev: MirrorEvent) -> icalendar.Event:
    e = icalendar.Event()
    e.add("uid", ev.uid)
    e.add("dtstamp", datetime.now(timezone.utc))
    e.add("summary", ev.summary)
    e.add("dtstart", ev.start)
    e.add("dtend", ev.end)
    if ev.description:
        e.add("description", ev.description)
    if ev.location:
        e.add("location", ev.location)
    if ev.url:
        e.add("url", ev.url)
    e.add("status", ev.status)
    e.add("transp", "OPAQUE" if ev.busy else "TRANSPARENT")
    e.add("x-calsync-source", ev.source)
    e.add("x-calsync-hash", ev.content_hash())
    return e


def wrap_calendar(*events: icalendar.Event, name: str | None = None) -> icalendar.Calendar:
    cal = icalendar.Calendar()
    cal.add("prodid", "-//calsync//calendar-consolidator//EN")
    cal.add("version", "2.0")
    if name:
        cal.add("x-wr-calname", name)
    for e in events:
        cal.add_component(e)
    return cal


def ref_from_vevent(comp, handle=None) -> ManagedRef | None:
    uid = str(comp.get("UID", ""))
    if not uid.endswith(UID_SUFFIX):
        return None
    return ManagedRef(
        sync_id=uid[: -len(UID_SUFFIX)],
        source=str(comp.get("X-CALSYNC-SOURCE", "")),
        content_hash=str(comp.get("X-CALSYNC-HASH", "")),
        handle=handle,
    )


def overlaps(comp, start: datetime, end: datetime) -> bool:
    s = comp.decoded("DTSTART")
    e = comp.decoded("DTEND") if comp.get("DTEND") is not None else s

    def utc(v):
        if isinstance(v, datetime):
            return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
        return datetime.combine(v, datetime.min.time(), tzinfo=timezone.utc)

    return utc(s) < end and utc(e) >= start
