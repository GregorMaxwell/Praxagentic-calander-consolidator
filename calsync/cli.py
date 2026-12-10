"""Command line interface: ``calsync setup|sync|check|purge|schedule|init``."""
from __future__ import annotations

import argparse
import contextlib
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
    if any(not s["ok"] for s in result["sources"]):
        print("  (Fix a failed calendar's link with: calsync setup)")
    print(
        f"Create {result['create']}, update {result['update']}, delete {result['delete']}, "
        f"unchanged {result['unchanged']}, duplicates merged {result['duplicates_merged']}"
    )
    if result["kept_because_source_failed"]:
        print(f"Kept {result['kept_because_source_failed']} events because their source failed to load.")
    for err in result.get("errors", []):
        print(f"  ! {err['action']} '{err['event']}': {err['error']}")


def _trim_log(path: Path, max_bytes: int = 1_000_000, keep: int = 200_000) -> None:
    try:
        if path.exists() and path.stat().st_size > max_bytes:
            data = path.read_bytes()[-keep:]
            path.write_bytes(data[data.find(b"\n") + 1:])
    except OSError:
        pass


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    log_path = None
    if "--log" in argv:
        i = argv.index("--log")
        if i + 1 < len(argv):
            log_path = Path(argv[i + 1])
            del argv[i:i + 2]
    if log_path is None:
        return _main(argv)
    _trim_log(log_path)
    from datetime import datetime

    with open(log_path, "a", encoding="utf-8") as fh, \
            contextlib.redirect_stdout(fh), contextlib.redirect_stderr(fh):
        print(f"\n=== {datetime.now():%Y-%m-%d %H:%M:%S} calsync {' '.join(argv)}")
        try:
            return _main(argv)
        except SystemExit as exc:  # argparse errors
            return int(exc.code or 0)


def _main(argv) -> int:
    parser = argparse.ArgumentParser(
        prog="calsync",
        description="Consolidate many calendars into one. New here? Run: calsync setup",
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-v", "--verbose", action="store_true", default=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", required=True)

    p_setup = sub.add_parser("setup", help="guided set-up: connect all your calendars in one go", parents=[common])
    p_setup.add_argument("-c", "--config", default="calsync.yaml")

    p_sched = sub.add_parser("schedule", help="sync automatically in the background", parents=[common])
    p_sched.add_argument("-c", "--config", default="calsync.yaml")
    p_sched.add_argument("--every", type=int, default=30, metavar="MINUTES", help="how often (default 30)")
    p_sched.add_argument("--remove", action="store_true", help="stop automatic syncing")

    p_init = sub.add_parser("init", help="write an example config file to edit by hand", parents=[common])
    p_init.add_argument("path", nargs="?", default="calsync.yaml")

    for name, helptext in (("check", "validate config and load every source (no writes)"),
                           ("sync", "mirror all sources into the target calendar")):
        p = sub.add_parser(name, help=helptext, parents=[common])
        p.add_argument("-c", "--config", default="calsync.yaml")
        p.add_argument("--json", action="store_true", help="machine-readable output")
        if name == "sync":
            p.add_argument("--dry-run", action="store_true", help="show the plan without writing")
            p.add_argument("--force", action="store_true", help="allow more deletes than safety.max_deletes")
            p.add_argument("--non-interactive", action="store_true",
                           help="never wait for a sign-in code (for scheduled runs)")
            p.add_argument("--log", metavar="FILE", help="append output to FILE instead of the screen")

    p_purge = sub.add_parser("purge", help="delete every event calsync created in the target", parents=[common])
    p_purge.add_argument("-c", "--config", default="calsync.yaml")
    p_purge.add_argument("--yes", action="store_true", help="really delete (otherwise only counts)")

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(levelname)s %(name)s: %(message)s", stream=sys.stderr, force=True)

    if args.command == "setup":
        from .setup_wizard import run_setup

        return run_setup(args.config)

    if args.command == "schedule":
        from . import schedule

        if args.remove:
            return 0 if schedule.remove() else 1
        if not Path(args.config).exists():
            print(f"{args.config} not found. Run 'calsync setup' first.", file=sys.stderr)
            return 2
        return 0 if schedule.install(args.config, minutes=args.every) else 1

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
            if not all(r.ok for r in results):
                print("Fix a failed calendar's link with: calsync setup")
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
    if args.non_interactive:
        cfg.target["_interactive"] = False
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
