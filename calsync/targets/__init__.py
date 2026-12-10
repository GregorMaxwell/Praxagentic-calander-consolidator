"""Target calendars calsync can write into."""
from __future__ import annotations

from ..config import Config


def make_target(cfg: Config):
    kind = cfg.target["type"]
    if kind == "ics_file":
        from .ics_file import IcsFileTarget
        return IcsFileTarget(cfg)
    if kind == "caldav":
        from .caldav_target import CalDavTarget
        return CalDavTarget(cfg)
    if kind == "google":
        from .google_target import GoogleTarget
        return GoogleTarget(cfg)
    if kind == "microsoft":
        from .microsoft_target import MicrosoftTarget
        return MicrosoftTarget(cfg)
    raise ValueError(f"Unknown target type {kind}")
