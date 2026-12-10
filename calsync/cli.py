"""Command line interface: ``calsync sync|check|init``."""
from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
from pathlib import Path

from .config import ConfigError, load_config
from .engine import SafetyAbort, collect, purge, run_sync, window

EXAMPLE = Path(__file__).resolve().parent / "config.example.yaml"


def _print_human(result: dict) -> None:
    mode = "DRY RUN - nothing was changed" if result.get("dry_run") else "Sync complete"
    print(f"\n{mode}")
    print(f"Window: {result['window']['start'][:10]} -> {result['window']['end'][:10]}")
    for s in result["sources"]:
        status = f"{s['events']} events" if s["ok"] else f"FAILED: {s['error']}"
        print(f"  - {s['name']}: {status}")
    print(
        f"Create {result['create']}, update {result['update']}, delete {result['delete']}, "
        f"unchanged {result['unchanged']}, duplicates merged {result['duplicates_merged']}"
    )
    if result["kept_because_source_failed"]:
        print(f"Kept {result['kept_because_source_failed']} events because their source failed to load.")
    for err in result.get("errors", []):
        print(f"  ! {err['action']} '{err['event']}': {err['error']}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="calsync", description="Consolidate many calendars into one.")
    parser.add_argument("-v", "--verbose", action="store_true")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-v", "--verbose", action="store_true", default=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="write an example config file", parents=[common])
    p_init.add_argument("path", nargs="?", default="calsync.yaml")

    for name, helptext in (("check", "validate config and load every source (no writes)"),
                           ("sync", "mirror all sources into the target calendar")):
        p = sub.add_parser(name, help=helptext, parents=[common])
        p.add_argument("-c", "--config", default="calsync.yaml")
        p.add_argument("--json", action="store_true", help="machine-readable output")
        if name == "sync":
            p.add_argument("--dry-run", action="store_true", help="show the plan without writing")
            p.add_argument("--force", action="store_true", help="allow more deletes than safety.max_deletes")

    p_purge = sub.add_parser("purge", help="delete every event calsync created in the target", parents=[common])
    p_purge.add_argument("-c", "--config", default="calsync.yaml")
    p_purge.add_argument("--yes", action="store_true", help="really delete (otherwise only counts)")

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(levelname)s %(name)s: %(message)s")

    if args.command == "init":
        dest = Path(args.path)
        if dest.exists():
            print(f"{dest} already exists; not overwriting.", file=sys.stderr)
            return 1
        shutil.copy(EXAMPLE, dest)
        print(f"Wrote {dest}. Edit it, then run: calsync check -c {dest}")
        return 0

    try:
        cfg = load_config(args.config)
    except ConfigError as exc:
        print(f"Config error: {exc}", file=sys.stderr)
        return 2

    if args.command == "check":
        start, end = window(cfg)
        _, results, dupes = collect(cfg, start, end)
        out = {"sources": [r.__dict__ for r in results], "duplicates": dupes,
               "target": cfg.target["type"]}
        if args.json:
            print(json.dumps(out, indent=2))
        else:
            for r in results:
                print(f"{'OK  ' if r.ok else 'FAIL'} {r.name}: " + (f"{r.events} events" if r.ok else r.error))
            print(f"Duplicates across sources: {dupes}. Target type: {cfg.target['type']}")
        return 0 if all(r.ok for r in results) else 1

    from .targets import make_target

    if args.command == "purge":
        cfg.target["_dry_run"] = not args.yes
        try:
            target = make_target(cfg)
            out = purge(cfg, target, yes=args.yes)
        except Exception as exc:  # noqa: BLE001
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        if args.yes:
            print(f"Deleted {out['deleted']} of {out['found']} calsync copies. Your own events were not touched.")
        else:
            print(f"Found {out['found']} calsync copies in the target. Nothing deleted. "
                  f"Run again with --yes to delete them (your own events are never touched).")
        for err in out["errors"]:
            print(f"  ! {err['event']}: {err['error']}")
        return 1 if out["errors"] else 0

    cfg.target["_dry_run"] = args.dry_run
    try:
        target = make_target(cfg)
        result = run_sync(cfg, target, dry_run=args.dry_run, force=args.force)
    except SafetyAbort as exc:
        print(f"Stopped for safety: {exc}", file=sys.stderr)
        return 3
    except Exception as exc:  # noqa: BLE001
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(result, indent=2, default=str))
    else:
        _print_human(result)
    failed = any(not s["ok"] for s in result["sources"]) or result["errors"]
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
