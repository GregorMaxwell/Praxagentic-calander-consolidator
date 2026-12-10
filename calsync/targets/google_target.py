"""Write into a Google Calendar (Gmail or Google Workspace).

Two ways to sign in:

* service_account (best for unattended runs, e.g. GitHub Actions): share the
  target calendar with the service account's email address and give it
  "Make changes to events".
* oauth: a one-time browser sign-in on your own machine; the token is saved to
  ``token_file`` and refreshed automatically.

Mirrored events never include attendees, so nobody receives invitations.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from ..config import Config, resolve_path
from ..model import ManagedRef, MirrorEvent
from .base import Target

SCOPES = ["https://www.googleapis.com/auth/calendar.events"]
MARK = "calsync_managed"


def _credentials(cfg: Config):
    t = cfg.target
    auth = t.get("auth", "service_account")
    if auth == "service_account":
        from google.oauth2 import service_account

        info = t.get("service_account_json") or os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
        if info:
            return service_account.Credentials.from_service_account_info(json.loads(info), scopes=SCOPES)
        path = t.get("service_account_file")
        if not path:
            raise ValueError("Google target needs service_account_json or service_account_file")
        return service_account.Credentials.from_service_account_file(str(resolve_path(cfg, path)), scopes=SCOPES)

    if auth == "oauth":
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow

        token_path = resolve_path(cfg, t.get("token_file", "google-token.json"))
        creds = None
        if token_path.exists():
            creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        if not creds or not creds.valid:
            secrets = resolve_path(cfg, t.get("client_secrets_file", "google-client-secret.json"))
            creds = InstalledAppFlow.from_client_secrets_file(str(secrets), SCOPES).run_local_server(port=0)
        token_path.write_text(creds.to_json(), encoding="utf-8")
        return creds

    raise ValueError("Google target auth must be 'service_account' or 'oauth'")


class GoogleTarget(Target):
    def __init__(self, cfg: Config):
        from googleapiclient.discovery import build

        self.calendar_id = cfg.target.get("calendar_id", "primary")
        self.reminders = cfg.target.get("reminders", "none")
        self.service = build("calendar", "v3", credentials=_credentials(cfg), cache_discovery=False)

    def list_managed(self, start: datetime, end: datetime) -> list[ManagedRef]:
        refs, token = [], None
        while True:
            resp = self.service.events().list(
                calendarId=self.calendar_id,
                timeMin=start.astimezone(timezone.utc).isoformat(),
                timeMax=end.astimezone(timezone.utc).isoformat(),
                privateExtendedProperty=f"{MARK}=1",
                singleEvents=True,
                showDeleted=False,
                maxResults=2500,
                pageToken=token,
            ).execute()
            for item in resp.get("items", []):
                p = item.get("extendedProperties", {}).get("private", {})
                refs.append(ManagedRef(p.get("calsync_id", ""), p.get("calsync_source", ""),
                                       p.get("calsync_hash", ""), handle=item["id"]))
            token = resp.get("nextPageToken")
            if not token:
                return refs

    def _body(self, ev: MirrorEvent) -> dict:
        if ev.all_day:
            start, end = {"date": ev.start.isoformat()}, {"date": ev.end.isoformat()}
        else:
            start = {"dateTime": ev.start.astimezone(timezone.utc).isoformat(), "timeZone": "UTC"}
            end = {"dateTime": ev.end.astimezone(timezone.utc).isoformat(), "timeZone": "UTC"}
        body = {
            "summary": ev.summary,
            "description": ev.description_with_url(),
            "location": ev.location,
            "start": start,
            "end": end,
            "transparency": "opaque" if ev.busy else "transparent",
            "status": "tentative" if ev.status == "TENTATIVE" else "confirmed",
            "extendedProperties": {"private": {
                MARK: "1",
                "calsync_id": ev.sync_id,
                "calsync_source": ev.source,
                "calsync_hash": ev.content_hash(),
            }},
        }
        body["reminders"] = {"useDefault": True} if self.reminders == "default" else {"useDefault": False, "overrides": []}
        return body

    def create(self, ev: MirrorEvent) -> None:
        self.service.events().insert(calendarId=self.calendar_id, body=self._body(ev), sendUpdates="none").execute()

    def update(self, ref: ManagedRef, ev: MirrorEvent) -> None:
        self.service.events().update(calendarId=self.calendar_id, eventId=ref.handle,
                                     body=self._body(ev), sendUpdates="none").execute()

    def delete(self, ref: ManagedRef) -> None:
        self.service.events().delete(calendarId=self.calendar_id, eventId=ref.handle, sendUpdates="none").execute()
