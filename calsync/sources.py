"""Read events from source calendars and turn them into MirrorEvents."""
from __future__ import annotations

import hashlib
import html
import logging
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import icalendar
import recurring_ical_events
import requests

from .config import Config, SourceConfig, resolve_path
from .model import UID_SUFFIX, MirrorEvent, iso

log = logging.getLogger(__name__)

USER_AGENT = "calsync/0.1"
CALSYNC_NOTE_MARK = "by calsync."

def calendar_name(cal) -> str:
    """Display name of a caldav calendar across caldav library versions."""
    getter = getattr(cal, "get_display_name", None)
    return getter() if callable(getter) else cal.name



# --------------------------------------------------------------------------
# Fetching
# --------------------------------------------------------------------------

def fetch_ics_texts(cfg: Config, src: SourceConfig, start: datetime, end: datetime) -> list[str]:
    """Return one or more VCALENDAR strings for a source."""
    if src.type == "ics":
        return [_fetch_ics(cfg, src)]
    if src.type == "caldav":
        return _fetch_caldav(src, start, end)
    raise ValueError(f"Unsupported source type {src.type}")


def _fetch_ics(cfg: Config, src: SourceConfig) -> str:
    raw = src.raw
    if raw.get("path"):
        return resolve_path(cfg, raw["path"]).read_text(encoding="utf-8")
    return fetch_url(str(raw["url"]))


def fetch_url(url: str) -> str:
    """Download an iCal feed, with errors a person can act on."""
    url = url.strip()
    if url.startswith("webcal://"):
        url = "https://" + url[len("webcal://"):]
    if not url.lower().startswith(("https://", "http://")):
        raise ValueError(f"not a web link (it should start with https://): {url[:40]}")
    try:
        resp = requests.get(url, timeout=60, headers={"User-Agent": USER_AGENT})
    except requests.RequestException as exc:
        raise ValueError(f"could not reach the link ({exc.__class__.__name__})") from exc
    if resp.status_code in (401, 403, 404):
        raise ValueError(
            f"the calendar service refused the link (HTTP {resp.status_code}). It may have "
            "been reset or unpublished: copy a fresh ICS link"
        )
    resp.raise_for_status()
    if "BEGIN:VCALENDAR" not in resp.text[:2000]:
        raise ValueError(
            "the link opened a web page, not a calendar feed. Use the ICS link "
            "(it usually ends in .ics), not the HTML link"
        )
    return resp.text


def _fetch_caldav(src: SourceConfig, start: datetime, end: datetime) -> list[str]:
    import caldav  # imported lazily: only needed for CalDAV

    raw = src.raw
    client = caldav.DAVClient(
        url=raw["url"], username=raw.get("username"), password=raw.get("password")
    )
    principal = client.principal()
    wanted = set(raw.get("calendars") or [])
    texts = []
    for cal in principal.calendars():
        if wanted and calendar_name(cal) not in wanted:
            continue
        for obj in cal.search(start=start, end=end, event=True, expand=False):
            texts.append(obj.data)
    if wanted and not texts:
        log.warning("Source %s: no events found in calendars %s", src.name, sorted(wanted))
    return texts


# --------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------

#: Properties where calendar services put online-meeting links.
CALL_LINK_PROPS = (
    "X-MICROSOFT-SKYPETEAMSMEETINGURL",
    "X-GOOGLE-CONFERENCE",
    "CONFERENCE",
    "X-MICROSOFT-ONLINEMEETINGCONFLINK",
    "X-MICROSOFT-ONLINEMEETINGEXTERNALLINK",
    "URL",
)
CALL_LINK_RE = re.compile(
    r"https://[^\s<>\"']*(?:teams\.microsoft\.com|teams\.live\.com|zoom\.us|meet\.google\.com|"
    r"webex\.com|whereby\.com|gotomeeting\.com|chime\.aws|skype\.com)[^\s<>\"']*",
    re.IGNORECASE,
)


def html_to_text(raw: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?</\1>", "", raw)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t\xa0]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def find_call_link(comp, *texts: str) -> str:
    """Return the first online-meeting link found on the event, or ''."""
    for prop in CALL_LINK_PROPS:
        values = comp.get(prop)
        if values is None:
            continue
        for value in values if isinstance(values, list) else [values]:
            value = str(value).strip()
            if value.lower().startswith("https://") and (prop != "URL" or CALL_LINK_RE.search(value)):
                return value
    for text in texts:
        match = CALL_LINK_RE.search(text or "")
        if match:
            return match.group(0).rstrip(").,;>")
    return ""

def _to_utc(value: datetime, tz: ZoneInfo) -> datetime:
    if value.tzinfo is None:
        value = value.replace(tzinfo=tz)  # floating time: assume configured zone
    return value.astimezone(timezone.utc)


def _is_date_only(value) -> bool:
    return isinstance(value, date) and not isinstance(value, datetime)


def _matches(text: str, keywords: list) -> bool:
    text = text.lower()
    return any(k in text for k in keywords)


def make_sync_id(source: str, origin_uid: str, start, dedupe: bool) -> str:
    key = f"{origin_uid}|{iso(start)}"
    if not dedupe:
        key = f"{source}|{key}"
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:32]


def extract_events(
    ics_texts: list[str],
    src: SourceConfig,
    window_start: datetime,
    window_end: datetime,
    tz: ZoneInfo,
    dedupe: bool,
    copy_prefixes: tuple = (),
) -> list[MirrorEvent]:
    """copy_prefixes: titles starting with any of these are calsync copies; skip them."""
    events: list[MirrorEvent] = []
    for text in ics_texts:
        cal = icalendar.Calendar.from_ical(text)
        occurrences = recurring_ical_events.of(cal).between(window_start, window_end)
        for comp in occurrences:
            title = str(comp.get("SUMMARY", "")).strip()
            if copy_prefixes and title.startswith(copy_prefixes):
                continue
            ev = _component_to_event(comp, src, tz, dedupe)
            if ev is not None:
                events.append(ev)
    return events


def _component_to_event(comp, src: SourceConfig, tz: ZoneInfo, dedupe: bool):
    uid = str(comp.get("UID", "")).strip()

    # Loop prevention: never mirror an event calsync itself created. Google and
    # Outlook give our copies their own UIDs, so also look for calsync's note.
    if uid.endswith(UID_SUFFIX) or comp.get("X-CALSYNC-SOURCE") is not None:
        return None
    if CALSYNC_NOTE_MARK in str(comp.get("DESCRIPTION", "")):
        return None

    status = str(comp.get("STATUS", "CONFIRMED")).upper()
    if status == "CANCELLED":
        return None
    if status == "TENTATIVE" and src.skip_tentative:
        return None

    if comp.get("DTSTART") is None:
        return None
    start = comp.decoded("DTSTART")
    if comp.get("DTEND") is not None:
        end = comp.decoded("DTEND")
    elif comp.get("DURATION") is not None:
        end = start + comp.decoded("DURATION")
    elif _is_date_only(start):
        end = start + timedelta(days=1)
    else:
        end = start

    all_day = _is_date_only(start)
    if all_day:
        if isinstance(end, datetime):
            end = end.date()
        if end <= start:
            end = start + timedelta(days=1)
    else:
        if _is_date_only(end):
            end = datetime.combine(end, datetime.min.time())
        start, end = _to_utc(start, tz), _to_utc(end, tz)
        if end < start:
            end = start

    busy = str(comp.get("TRANSP", "OPAQUE")).upper() != "TRANSPARENT"
    summary = str(comp.get("SUMMARY", "")).strip() or "(no title)"
    description = str(comp.get("DESCRIPTION", "")).strip()
    alt_html = str(comp.get("X-ALT-DESC", "")).strip()
    if alt_html and len(html_to_text(alt_html)) > len(description):
        description = html_to_text(alt_html)  # Outlook sometimes only fills the HTML version
    location = str(comp.get("LOCATION", "")).strip()
    url = str(comp.get("URL", "")).strip()
    call_link = find_call_link(comp, description, location, alt_html)
    if call_link and call_link not in description:
        description = f"Join: {call_link}\n\n{description}".strip()

    # Filters (always evaluated on the real title, before privacy masking)
    if src.skip_free and not busy:
        return None
    if src.skip_all_day and all_day:
        return None
    if src.include_keywords and not _matches(summary, src.include_keywords):
        return None
    if src.exclude_keywords and _matches(summary, src.exclude_keywords):
        return None

    # Privacy
    if src.privacy == "busy":
        summary, description, location, url = src.busy_label, "", "", ""
    elif src.privacy == "title":
        description, url = "", ""

    if src.add_source_note:
        note = f"Mirrored from '{src.name}' {CALSYNC_NOTE_MARK}"
        description = f"{description}\n\n{note}".strip()

    if not uid:
        uid = hashlib.sha1(f"{summary}|{iso(start)}".encode()).hexdigest()

    return MirrorEvent(
        sync_id=make_sync_id(src.name, uid, start, dedupe),
        source=src.name,
        summary=f"{src.prefix}{summary}",
        start=start,
        end=end,
        all_day=all_day,
        description=description,
        location=location,
        url=url,
        status="TENTATIVE" if status == "TENTATIVE" else "CONFIRMED",
        busy=busy,
        origin_uid=uid,
    )
