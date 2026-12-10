"""``calsync schedule``: run the sync automatically.

* Windows: a Task Scheduler task that runs every N minutes while you are
  signed in, using pythonw so no window pops up.
* macOS / Linux: a crontab line.

Scheduled runs never wait for a sign-in code; if a sign-in is needed they
log it and stop. Output goes to calsync.log next to the config.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

TASK_NAME = "calsync"
CRON_TAG = "# calsync-auto-sync"

LAUNCHER = '''# Started by Windows Task Scheduler (created by 'calsync schedule').
import os
import sys

os.chdir({folder!r})
from calsync.cli import main

sys.exit(main(["sync", "-c", {config!r}, "--non-interactive", "--log", "calsync.log"]))
'''


def _python(windowless: bool) -> str:
    exe = Path(sys.executable)
    if windowless and sys.platform == "win32":
        pyw = exe.with_name("pythonw.exe")
        if pyw.exists():
            return str(pyw)
    return str(exe)


def install(config_path, minutes: int = 30, out=print) -> bool:
    config_path = Path(config_path).resolve()
    folder = config_path.parent
    if sys.platform == "win32":
        launcher = folder / "run-calsync.pyw"
        launcher.write_text(LAUNCHER.format(folder=str(folder), config=config_path.name), encoding="utf-8")
        command = f'"{_python(True)}" "{launcher}"'
        if len(command) > 260:
            out("  The folder path is too long for Task Scheduler. Move the folder somewhere shorter, "
                "e.g. C:\\calsync, and try again.")
            return False
        result = subprocess.run(
            ["schtasks", "/Create", "/TN", TASK_NAME, "/TR", command,
             "/SC", "MINUTE", "/MO", str(minutes), "/F"],
            capture_output=True, text=True,
        )
        if result.returncode != 0:
            out(f"  Could not create the scheduled task: {(result.stderr or result.stdout).strip()}")
            return False
        out(f"  Done: calsync will sync every {minutes} minutes while you are signed in to Windows.")
        out(f"  Results are written to {folder / 'calsync.log'}.")
        out("  To stop it: calsync schedule --remove")
        return True

    line = (f"*/{minutes} * * * * cd '{folder}' && '{_python(False)}' -m calsync sync -c "
            f"'{config_path.name}' --non-interactive --log calsync.log {CRON_TAG}")
    try:
        current = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
        existing = current.stdout if current.returncode == 0 else ""
        kept = "".join(l + "\n" for l in existing.splitlines() if CRON_TAG not in l)
        subprocess.run(["crontab", "-"], input=kept + line + "\n", text=True, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        out(f"  Could not update crontab ({exc}). Add this line with 'crontab -e':\n  {line}")
        return False
    out(f"  Done: calsync will sync every {minutes} minutes (via cron). Log: {folder / 'calsync.log'}")
    out("  To stop it: calsync schedule --remove")
    return True


def remove(out=print) -> bool:
    if sys.platform == "win32":
        result = subprocess.run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"], capture_output=True, text=True)
        if result.returncode != 0:
            out("  No calsync scheduled task was found.")
            return False
        out("  Automatic syncing stopped.")
        return True
    try:
        current = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
        lines = current.stdout.splitlines() if current.returncode == 0 else []
        kept = [l for l in lines if CRON_TAG not in l]
        if len(kept) == len(lines):
            out("  No calsync cron entry was found.")
            return False
        subprocess.run(["crontab", "-"], input="".join(l + "\n" for l in kept), text=True, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        out(f"  Could not update crontab: {exc}")
        return False
    out("  Automatic syncing stopped.")
    return True
