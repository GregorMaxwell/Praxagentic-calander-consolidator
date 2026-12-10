"""Write into an Outlook / Microsoft 365 calendar via Microsoft Graph.

Auth modes:

* device_code: works for personal Outlook.com and work/school accounts. The
  first run prints a code to enter at microsoft.com/devicelogin; the token is
  cached in ``token_cache_file`` and refreshed silently afterwards.
* client_credentials: app-only access for a Microsoft 365 tenant (needs an
  admin to grant Calendars.ReadWrite application permission). Requires
  ``user`` (the mailbox's email address). Best for unattended runs.

Mirrored events never include attendees, so nobody receives invitations.
"""
from __future__ import annotations

import logging

from datetime import datetime, timezone

import requests

from ..config import Config, resolve_path
from ..model import ManagedRef, MirrorEvent
from ..sources import CALSYNC_NOTE_MARK
from .base import Target

log = logging.getLogger(__name__)

GRAPH = "https://graph.microsoft.com/v1.0"
# A fixed, calsync-specific extended property used to tag our events.
PROP_ID = "String {6b9c2f1e-3d4a-4c8b-9e2f-7a1d5c3b8e40} Name calsync"


class MicrosoftTarget(Target):
    def __init__(self, cfg: Config):
        t = cfg.target
        self.cfg = cfg
        self.reminders = t.get("reminders", "none")
        self.account = t.get("user", "")
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Bearer {self._token()}"
        self.session.headers["Prefer"] = 'outlook.timezone="UTC"'
        user = t.get("user")
        self.base = f"{GRAPH}/users/{user}" if user else f"{GRAPH}/me"
        self.cal_path = self._calendar_path(t.get("calendar_name"))

    # -- auth ---------------------------------------------------------------
    def _token(self) -> str:
        import msal

        t = self.cfg.target
        client_id = t["client_id"]
        auth = t.get("auth", "device_code")
        if auth == "client_credentials":
            app = msal.ConfidentialClientApplication(
                client_id,
                authority=f"https://login.microsoftonline.com/{t['tenant_id']}",
                client_credential=t["client_secret"],
            )
            result = app.acquire_token_for_client(scopes=["https://graph.microsoft.com/.default"])
        else:
            cache = msal.SerializableTokenCache()
            cache_path = resolve_path(self.cfg, t.get("token_cache_file", "msal-token-cache.json"))
            if cache_path.exists():
                cache.deserialize(cache_path.read_text(encoding="utf-8"))
            app = msal.PublicClientApplication(
                client_id,
                authority=f"https://login.microsoftonline.com/{t.get('tenant_id', 'common')}",
                token_cache=cache,
            )
            scopes = ["Calendars.ReadWrite"]
            accounts = app.get_accounts()
            result = app.acquire_token_silent(scopes, account=accounts[0]) if accounts else None
            if not result:
                if self.cfg.target.get("_interactive", True) is False:
                    raise RuntimeError(
                        "Microsoft sign-in is needed (first run, or the saved sign-in expired). "
                        "Run 'calsync setup' or 'calsync sync' in a terminal to sign in again."
                    )
                flow = app.initiate_device_flow(scopes=scopes)
                if "user_code" not in flow:
                    raise RuntimeError(f"Could not start device sign-in: {flow}")
                print(flow["message"], flush=True)
                result = app.acquire_token_by_device_flow(flow)
            signed_in = app.get_accounts()
            if signed_in:
                self.account = signed_in[0].get("username", "")
            if cache.has_state_changed:
                cache_path.write_text(cache.serialize(), encoding="utf-8")
        if "access_token" not in result:
            raise RuntimeError(f"Microsoft sign-in failed: {result.get('error_description', result)}")
        return result["access_token"]

    # -- helpers ------------------------------------------------------------
    def _req(self, method: str, url: str, **kw):
        resp = self.session.request(method, url, timeout=60, **kw)
        if resp.status_code >= 400:
            raise RuntimeError(f"Graph {method} {url} -> {resp.status_code}: {resp.text[:300]}")
        return resp.json() if resp.content else {}

    def calendar_names(self) -> list[str]:
        """Names of all calendars in the signed-in account."""
        names, url = [], f"{self.base}/calendars?$top=100&$select=id,name"
        while url:
            data = self._req("GET", url)
            names.extend(c.get("name", "") for c in data.get("value", []))
            url = data.get("@odata.nextLink")
        return names

    def _calendar_path(self, name: str | None) -> str:
        if not name:
            return f"{self.base}/calendar"
        cals, url = [], f"{self.base}/calendars?$top=100&$select=id,name,owner"
        while url:
            data = self._req("GET", url)
            cals.extend(data.get("value", []))
            url = data.get("@odata.nextLink")
        wanted = name.strip().casefold()
        for cal in cals:
            if (cal.get("name") or "").strip().casefold() == wanted:
                return f"{self.base}/calendars/{cal['id']}"
        account = getattr(self, "account", "") or "the signed-in account"
        if self.cfg.target.get("create_calendar", True):
            if self.cfg.target.get("_dry_run"):
                print(f"Outlook calendar '{name}' does not exist yet in {account}; "
                      "a real sync will create it.", flush=True)
                return None
            created = self._req("POST", f"{self.base}/calendars", json={"name": name.strip()})
            print(f"Created Outlook calendar '{created.get('name', name)}' in {account}.", flush=True)
            return f"{self.base}/calendars/{created['id']}"
        found = ", ".join(f"'{c.get('name')}'" for c in cals) or "none"
        raise ValueError(
            f"Outlook calendar '{name}' not found in {account}. "
            f"Calendars found: {found}. Check the spelling of calendar_name, "
            f"or sign in with the account that owns the calendar."
        )

    # -- Target interface ---------------------------------------------------
    def list_managed(self, start: datetime, end: datetime) -> list[ManagedRef]:
        if self.cal_path is None:  # dry run, calendar not created yet
            return []
        refs, seen, tagged, untagged = [], 0, 0, 0
        # No $select here: with $select, Graph can leave out the expanded
        # extended property, which made calsync miss its own copies.
        url = (
            f"{self.cal_path}/calendarView"
            f"?startDateTime={start.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}"
            f"&endDateTime={end.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}"
            f"&$top=200"
            f"&$expand=singleValueExtendedProperties($filter=id eq '{PROP_ID}')"
        )
        while url:
            data = self._req("GET", url)
            for item in data.get("value", []):
                seen += 1
                props = [p for p in (item.get("singleValueExtendedProperties") or [])
                         if p.get("id", "").lower() == PROP_ID.lower() and p.get("value")]
                if props:
                    sync_id, source, h = (props[0]["value"].split("|") + ["", "", ""])[:3]
                    refs.append(ManagedRef(sync_id, source, h, handle=item["id"]))
                    tagged += 1
                elif CALSYNC_NOTE_MARK in (item.get("bodyPreview") or ""):
                    # A calsync copy without a readable tag (e.g. made by an
                    # older version). Give it no source so the sync removes it.
                    refs.append(ManagedRef(f"untagged:{item['id']}", "", "", handle=item["id"]))
                    untagged += 1
            url = data.get("@odata.nextLink")
        log.info("Outlook: %d events in window, %d calsync copies, %d untagged copies",
                 seen, tagged, untagged)
        return refs

    def _body(self, ev: MirrorEvent) -> dict:
        if ev.all_day:
            start = {"dateTime": f"{ev.start.isoformat()}T00:00:00", "timeZone": "UTC"}
            end = {"dateTime": f"{ev.end.isoformat()}T00:00:00", "timeZone": "UTC"}
        else:
            fmt = "%Y-%m-%dT%H:%M:%S"
            start = {"dateTime": ev.start.astimezone(timezone.utc).strftime(fmt), "timeZone": "UTC"}
            end = {"dateTime": ev.end.astimezone(timezone.utc).strftime(fmt), "timeZone": "UTC"}
        show_as = "free" if not ev.busy else ("tentative" if ev.status == "TENTATIVE" else "busy")
        return {
            "subject": ev.summary,
            "body": {"contentType": "text", "content": ev.description_with_url()},
            "start": start,
            "end": end,
            "isAllDay": ev.all_day,
            "location": {"displayName": ev.location},
            "showAs": show_as,
            "isReminderOn": self.reminders == "default",
            "singleValueExtendedProperties": [
                {"id": PROP_ID, "value": f"{ev.sync_id}|{ev.source}|{ev.content_hash()}"}
            ],
        }

    def create(self, ev: MirrorEvent) -> None:
        self._req("POST", f"{self.cal_path}/events", json=self._body(ev))

    def update(self, ref: ManagedRef, ev: MirrorEvent) -> None:
        self._req("PATCH", f"{self.base}/events/{ref.handle}", json=self._body(ev))

    def delete(self, ref: ManagedRef) -> None:
        self._req("DELETE", f"{self.base}/events/{ref.handle}")
