"""The sync engine: work out what should change, then apply it safely.

Rules that keep the target calendar safe:

* calsync only ever edits or deletes events it created itself (UID ends in
  ``@calsync``). Everything else in the target is left untouched.
* If a source fails to load, its existing copies are kept rather than deleted.
* Only events inside the sync window are managed; older history is left alone.
* A run that would delete more than ``safety.max_deletes`` events stops
  unless ``--force`` is given.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from .config import Config
from .model import ManagedRef, MirrorEvent
from .sources import extract_events, fetch_ics_texts

log = logging.getLogger(__name__)


class SafetyAbort(RuntimeError):
    pass


@dataclass
class SourceResult:
    name: str
    ok: bool
    events: int = 0
    error: str = ""


@dataclass
class Plan:
    creates: list = field(default_factory=list)   # [MirrorEvent]
    updates: list = field(default_factory=list)   # [(ManagedRef, MirrorEvent)]
    deletes: list = field(default_factory=list)   # [ManagedRef]
    kept_from_failed: int = 0
    unchanged: int = 0
    duplicates_merged: int = 0
    sources: list = field(default_factory=list)   # [SourceResult]

    @property
    def change_count(self) -> int:
        return len(self.creates) + len(self.updates) + len(self.deletes)

    def summary(self) -> dict:
        return {
            "sources": [s.__dict__ for s in self.sources],
            "create": len(self.creates),
            "update": len(self.updates),
            "delete": len(self.deletes),
            "unchanged": self.unchanged,
            "duplicates_merged": self.duplicates_merged,
            "kept_because_source_failed": self.kept_from_failed,
        }


def window(cfg: Config, now: datetime | None = None) -> tuple[datetime, datetime]:
    now = now or datetime.now(timezone.utc)
    start = (now - timedelta(days=cfg.past_days)).replace(hour=0, minute=0, second=0, microsecond=0)
    end = (now + timedelta(days=cfg.future_days)).replace(hour=0, minute=0, second=0, microsecond=0)
    return start, end


def collect(cfg: Config, start: datetime, end: datetime, fetch=fetch_ics_texts):
    """Load every source. Returns (desired events by sync_id, SourceResults, duplicates)."""
    desired: dict[str, MirrorEvent] = {}
    results: list[SourceResult] = []
    duplicates = 0
    prefixes = tuple(s.prefix.strip() for s in cfg.sources if s.prefix.strip())
    for src in cfg.sources:  # config order = priority when de-duplicating
        try:
            texts = fetch(cfg, src, start, end)
            events = extract_events(texts, src, start, end, cfg.timezone, cfg.dedupe, prefixes)
        except Exception as exc:  # noqa: BLE001 - one bad source must not stop the rest
            log.error("Source '%s' failed: %s", src.name, exc)
            results.append(SourceResult(src.name, ok=False, error=str(exc)))
            continue
        results.append(SourceResult(src.name, ok=True, events=len(events)))
        for ev in events:
            if ev.sync_id in desired:
                duplicates += 1
                continue
            desired[ev.sync_id] = ev
    return desired, results, duplicates


def make_plan(
    cfg: Config,
    desired: dict[str, MirrorEvent],
    existing: list[ManagedRef],
    results: list[SourceResult],
) -> Plan:
    ok_sources = {r.name for r in results if r.ok}
    configured = {s.name for s in cfg.sources}
    plan = Plan(sources=results)

    by_id: dict[str, ManagedRef] = {}
    for ref in existing:
        if ref.sync_id in by_id:
            plan.deletes.append(ref)  # stray duplicate left by an interrupted run
        else:
            by_id[ref.sync_id] = ref

    for sync_id, ev in desired.items():
        ref = by_id.get(sync_id)
        if ref is None:
            plan.creates.append(ev)
        elif ref.content_hash != ev.content_hash():
            plan.updates.append((ref, ev))
        else:
            plan.unchanged += 1

    for sync_id, ref in by_id.items():
        if sync_id in desired:
            continue
        if ref.source in ok_sources:
            plan.deletes.append(ref)
        elif ref.source not in configured and cfg.prune_removed_sources:
            plan.deletes.append(ref)
        else:
            plan.kept_from_failed += 1
    return plan


def apply_plan(plan: Plan, target, cfg: Config, dry_run: bool = False, force: bool = False) -> dict:
    if len(plan.deletes) > cfg.max_deletes and not force:
        raise SafetyAbort(
            f"This run would delete {len(plan.deletes)} events, more than "
            f"safety.max_deletes ({cfg.max_deletes}). Check the sources, then "
            "re-run with --force if this is expected."
        )
    errors = []
    if not dry_run:
        for ev in plan.creates:
            _try(errors, "create", ev.summary, target.create, ev)
        for ref, ev in plan.updates:
            _try(errors, "update", ev.summary, target.update, ref, ev)
        for ref in plan.deletes:
            _try(errors, "delete", ref.sync_id, target.delete, ref)
        target.close()
    out = plan.summary()
    out["dry_run"] = dry_run
    out["errors"] = errors
    return out


def _try(errors, action, label, fn, *args):
    try:
        fn(*args)
    except Exception as exc:  # noqa: BLE001
        log.error("Failed to %s '%s': %s", action, label, exc)
        errors.append({"action": action, "event": label, "error": str(exc)})


def run_sync(cfg: Config, target, dry_run=False, force=False, now=None, fetch=fetch_ics_texts) -> dict:
    start, end = window(cfg, now)
    desired, results, dupes = collect(cfg, start, end, fetch)
    existing = target.list_managed(start, end)
    plan = make_plan(cfg, desired, existing, results)
    plan.duplicates_merged = dupes
    result = apply_plan(plan, target, cfg, dry_run=dry_run, force=force)
    result["window"] = {"start": start.isoformat(), "end": end.isoformat()}
    return result


def purge(cfg: Config, target, yes: bool = False, now: datetime | None = None) -> dict:
    """Delete every event calsync created in the target (2 years back to 5 years ahead)."""
    now = now or datetime.now(timezone.utc)
    start, end = now - timedelta(days=730), now + timedelta(days=1825)
    # Ask in one-year slices: some services cap the range of a single query.
    refs, handles, cursor = [], set(), start
    while cursor < end:
        nxt = min(cursor + timedelta(days=365), end)
        for ref in target.list_managed(cursor, nxt):
            key = repr(ref.handle) if not isinstance(ref.handle, (str, int)) else ref.handle
            if key not in handles:
                handles.add(key)
                refs.append(ref)
        cursor = nxt
    errors = []
    if yes:
        for ref in refs:
            _try(errors, "delete", ref.sync_id, target.delete, ref)
        target.close()
    return {"found": len(refs), "deleted": len(refs) - len(errors) if yes else 0, "errors": errors}
