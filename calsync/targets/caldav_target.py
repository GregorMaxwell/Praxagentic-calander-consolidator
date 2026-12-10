"""Write into a CalDAV calendar: iCloud, Fastmail, Nextcloud, Zoho, Proton (via bridge), etc."""
from __future__ import annotations

from datetime import datetime

import icalendar

from ..config import Config
from ..model import ManagedRef, MirrorEvent
from ..sources import calendar_name
from .base import Target, ref_from_vevent, to_vevent, wrap_calendar


class CalDavTarget(Target):
    def __init__(self, cfg: Config):
        import caldav

        t = cfg.target
        self.client = caldav.DAVClient(
            url=t["url"], username=t.get("username"), password=t.get("password")
        )
        if t.get("calendar_url"):
            self.calendar = self.client.calendar(url=t["calendar_url"])
        else:
            name = t.get("calendar_name")
            if not name:
                raise ValueError("CalDAV target needs 'calendar_name' or 'calendar_url'")
            cals = [c for c in self.client.principal().calendars() if calendar_name(c) == name]
            if not cals:
                raise ValueError(f"CalDAV calendar '{name}' not found")
            self.calendar = cals[0]

    def list_managed(self, start: datetime, end: datetime) -> list[ManagedRef]:
        refs = []
        for obj in self.calendar.search(start=start, end=end, event=True, expand=False):
            cal = icalendar.Calendar.from_ical(obj.data)
            for comp in cal.walk("VEVENT"):
                ref = ref_from_vevent(comp, handle=obj)
                if ref:
                    refs.append(ref)
                    break
        return refs

    def create(self, ev: MirrorEvent) -> None:
        self.calendar.save_event(wrap_calendar(to_vevent(ev)).to_ical().decode("utf-8"))

    def update(self, ref: ManagedRef, ev: MirrorEvent) -> None:
        obj = ref.handle
        obj.data = wrap_calendar(to_vevent(ev)).to_ical().decode("utf-8")
        obj.save()

    def delete(self, ref: ManagedRef) -> None:
        ref.handle.delete()
