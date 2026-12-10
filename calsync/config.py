"""Load and validate calsync's YAML configuration.

Any string value may reference environment variables as ``${NAME}``. Use this
for secret calendar links, passwords and tokens so they never live in the
config file (or in git).
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-(.*?))?\}")

SOURCE_TYPES = {"ics", "caldav"}
TARGET_TYPES = {"ics_file", "caldav", "google", "microsoft"}
PRIVACY_MODES = {"full", "title", "busy"}


class ConfigError(ValueError):
    pass


def _expand(value: Any, where: str) -> Any:
    if isinstance(value, str):
        def repl(match: re.Match) -> str:
            name, default = match.group(1), match.group(2)
            if name in os.environ:
                return os.environ[name]
            if default is not None:
                return default
            raise ConfigError(
                f"{where}: environment variable ${{{name}}} is not set"
            )
        return ENV_PATTERN.sub(repl, value)
    if isinstance(value, dict):
        return {k: _expand(v, f"{where}.{k}") for k, v in value.items()}
    if isinstance(value, list):
        return [_expand(v, f"{where}[{i}]") for i, v in enumerate(value)]
    return value


@dataclass
class SourceConfig:
    name: str
    type: str
    raw: dict
    prefix: str = ""
    privacy: str = "full"
    busy_label: str = "Busy"
    skip_free: bool = False
    skip_all_day: bool = False
    skip_tentative: bool = False
    include_keywords: list = field(default_factory=list)
    exclude_keywords: list = field(default_factory=list)
    add_source_note: bool = True


@dataclass
class Config:
    timezone: ZoneInfo
    past_days: int
    future_days: int
    dedupe: bool
    max_deletes: int
    prune_removed_sources: bool
    sources: list
    target: dict
    path: Path


def load_config(path: str | Path) -> Config:
    path = Path(path)
    if not path.exists():
        raise ConfigError(f"Config file not found: {path}. Run 'calsync setup' to create it.")
    from .envfile import apply_env_file

    apply_env_file(path)
    # utf-8-sig also accepts files saved by Windows Notepad with a byte-order mark
    data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    if data is None:
        raise ConfigError(
            f"{path} is empty. Add your sources and target (run 'calsync init' for an example), then save the file."
        )
    if not isinstance(data, dict):
        raise ConfigError("Config must be a YAML mapping")
    return parse_config(data, path)


def parse_config(data: dict, path: Path | None = None) -> Config:
    data = _expand(data, "config")

    tz_name = data.get("timezone", "UTC")
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise ConfigError(f"Unknown timezone: {tz_name}") from exc

    window = data.get("window", {}) or {}
    past_days = int(window.get("past_days", 7))
    future_days = int(window.get("future_days", 90))
    if past_days < 0 or future_days <= 0:
        raise ConfigError("window.past_days must be >= 0 and future_days > 0")

    safety = data.get("safety", {}) or {}

    raw_sources = data.get("sources") or []
    if not raw_sources:
        raise ConfigError("At least one entry is needed under 'sources'")
    sources, seen = [], set()
    for i, s in enumerate(raw_sources):
        if not isinstance(s, dict):
            raise ConfigError(f"sources[{i}] must be a mapping")
        name = str(s.get("name", "")).strip()
        if not name or "|" in name:
            raise ConfigError(f"sources[{i}] needs a 'name' (no '|' characters)")
        if name in seen:
            raise ConfigError(f"Duplicate source name: {name}")
        seen.add(name)
        stype = s.get("type", "ics")
        if stype not in SOURCE_TYPES:
            raise ConfigError(f"Source '{name}': type must be one of {sorted(SOURCE_TYPES)}")
        if stype == "ics" and not (s.get("url") or s.get("path")):
            raise ConfigError(f"Source '{name}': ics sources need 'url' or 'path'")
        if stype == "caldav" and not s.get("url"):
            raise ConfigError(f"Source '{name}': caldav sources need 'url'")
        privacy = s.get("privacy", "full")
        if privacy not in PRIVACY_MODES:
            raise ConfigError(f"Source '{name}': privacy must be one of {sorted(PRIVACY_MODES)}")
        sources.append(
            SourceConfig(
                name=name,
                type=stype,
                raw=s,
                prefix=str(s.get("prefix", "")),
                privacy=privacy,
                busy_label=str(s.get("busy_label", "Busy")),
                skip_free=bool(s.get("skip_free", False)),
                skip_all_day=bool(s.get("skip_all_day", False)),
                skip_tentative=bool(s.get("skip_tentative", False)),
                include_keywords=[str(k).lower() for k in s.get("include_keywords", []) or []],
                exclude_keywords=[str(k).lower() for k in s.get("exclude_keywords", []) or []],
                add_source_note=bool(s.get("add_source_note", True)),
            )
        )

    target = data.get("target") or {}
    if target.get("type") not in TARGET_TYPES:
        raise ConfigError(f"target.type must be one of {sorted(TARGET_TYPES)}")
    target.setdefault("reminders", "none")
    if target["reminders"] not in {"none", "default"}:
        raise ConfigError("target.reminders must be 'none' or 'default'")

    return Config(
        timezone=tz,
        past_days=past_days,
        future_days=future_days,
        dedupe=bool(data.get("dedupe", True)),
        max_deletes=int(safety.get("max_deletes", 100)),
        prune_removed_sources=bool(data.get("prune_removed_sources", True)),
        sources=sources,
        target=target,
        path=path or Path("."),
    )


def resolve_path(cfg: Config, value: str) -> Path:
    """Resolve a relative path against the config file's folder."""
    p = Path(os.path.expanduser(value))
    if not p.is_absolute():
        p = cfg.path.parent / p
    return p
