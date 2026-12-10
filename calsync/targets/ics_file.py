"""Write the consolidated calendar to a single .ics file.

Useful for testing, for backups, or for hosting privately and subscribing to it
from any calendar app. Do not publish this file anywhere public: it contains
your calendar.
"""
from __future__ import annotations

from datetime import datetime

import icalendar

from ..config import Config, resolve_path
from ..model import ManagedRef, MirrorEvent
from .base import Target, overlaps, ref_from_vevent, to_vevent, wrap_calendar


class IcsFileTarget(Target):
    def __init__(self, cfg: Config):
        self.path = resolve_path(cfg, cfg.target.get("path", "consolidated.ics"))
        self.name = cfg.target.get("calendar_name", "Consolidated calendar")
        self.events: dict[str, icalendar.Event] = {}
        self.changed = False
        if self.path.exists():
            cal = icalendar.Calendar.from_ical(self.path.read_text(encoding="utf-8"))
            for comp in cal.walk("VEVENT"):
                self.events[str(comp.get("UID"))] = comp

    def list_managed(self, start: datetime, end: datetime) -> list[ManagedRef]:
        refs = []
        for uid, comp in self.events.items():
            ref = ref_from_vevent(comp, handle=uid)
            if ref and overlaps(comp, start, end):
                refs.append(ref)
        return refs

    def create(self, ev: MirrorEvent) -> None:
        self.events[ev.uid] = to_vevent(ev)
        self.changed = True

    def update(self, ref: ManagedRef, ev: MirrorEvent) -> None:
        self.events.pop(ref.handle, None)
        self.events[ev.uid] = to_vevent(ev)
        self.changed = True

    def delete(self, ref: ManagedRef) -> None:
        self.events.pop(ref.handle, None)
        self.changed = True

    def close(self) -> None:
        if not self.changed and self.path.exists():
            return
        ordered = sorted(self.events.values(), key=lambda c: str(c.get("DTSTART").to_ical()))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(wrap_calendar(*ordered, name=self.name).to_ical())
