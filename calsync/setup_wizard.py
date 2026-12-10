"""``calsync setup``: connect all your calendars in one guided session.

Re-running it shows every calendar with its status and lets you add, change
or remove them. Links are kept in ``calsync.env`` (private, git-ignored);
everything else goes in ``calsync.yaml``.
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

from .envfile import env_path_for, load_env_file, save_env_file

ENV_REF = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$")
PLACEHOLDER = re.compile(r"paste|your[-_ ]|[-_]here\b|new-ics-link|example\.com|<|>", re.IGNORECASE)
PRIVACY_NAMES = {"full": "full details", "title": "title and location only", "busy": "just 'Busy'"}

TARGET_CHOICES = [
    ("microsoft", "Outlook / Microsoft 365"),
    ("google", "Google Calendar"),
    ("caldav", "iCloud, Fastmail, Nextcloud or another CalDAV calendar"),
    ("ics_file", "Just a file on this computer (good for a first test)"),
]


# --------------------------------------------------------------------------
# Link checks
# --------------------------------------------------------------------------

def check_link(text: str) -> tuple[str, str | None, str | None]:
    """Clean up a pasted link. Returns (link, problem, note).

    problem: why it can't be used (None if fine); note: something we fixed or
    a tip worth showing.
    """
    link = text.strip().strip("\"'<> ")
    if not link:
        return "", "No link was pasted.", None
    has_scheme = re.match(r"^(https?|webcal)://", link, re.IGNORECASE)
    if (not has_scheme and PLACEHOLDER.search(link)) or "paste" in link.lower():
        return link, "That looks like placeholder text, not a calendar link.", None
    if not has_scheme:
        return link, "A calendar link starts with https:// or webcal://", None

    note = None
    lower = link.lower()
    if lower.startswith("webcal://"):
        link = "https://" + link[len("webcal://"):]
    if re.search(r"outlook\.(office365|office|live)\.com/owa/calendar/", lower) and lower.split("?")[0].endswith(".html"):
        link = re.sub(r"\.html(?=$|\?)", ".ics", link, flags=re.IGNORECASE)
        note = "That was the HTML link, so I switched it to the matching ICS link."
    elif "calendar.google.com" in lower and "/embed" in lower:
        return link, ("That is Google's embed link. In Google Calendar settings use "
                      "'Secret address in iCal format' instead."), None
    elif "calendar.google.com" in lower and "/public/" in lower:
        note = ("This is Google's public address: it only works if the calendar is public. "
                "The 'Secret address in iCal format' works for private calendars.")
    return link, None, note


def slugify(label: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")
    return slug or "calendar"


# --------------------------------------------------------------------------
# The wizard
# --------------------------------------------------------------------------

class Wizard:
    def __init__(self, config_path, inp=input, out=print, tester=None,
                 target_factory=None, scheduler=None, runner=None):
        self.config_path = Path(config_path).resolve()
        self.env_path = env_path_for(self.config_path)
        self.inp, self.out = inp, out
        self.tester = tester or self._test_link
        self.target_factory = target_factory or self._make_target
        self.scheduler = scheduler
        self.runner = runner
        self.data: dict = {}
        self.env: dict[str, str] = {}
        self.sources: list[dict] = []  # each: {label, slug, var, link, privacy, raw}
        self._load()

    # -- small helpers --------------------------------------------------------
    def ask(self, prompt: str, default: str | None = None) -> str:
        suffix = f" [{default}]" if default else ""
        answer = self.inp(f"{prompt}{suffix}: ").strip()
        return answer or (default or "")

    def yes(self, prompt: str, default: bool = True) -> bool:
        hint = "Y/n" if default else "y/N"
        answer = self.inp(f"{prompt} [{hint}]: ").strip().lower()
        return default if not answer else answer.startswith("y")

    def choose(self, prompt: str, options: list[str], default: int = 1) -> int:
        for i, label in enumerate(options, 1):
            self.out(f"  {i}) {label}")
        while True:
            raw = self.ask(prompt, str(default))
            if raw.isdigit() and 1 <= int(raw) <= len(options):
                return int(raw)
            self.out(f"  Please enter a number from 1 to {len(options)}.")

    def _resolve(self, value):
        if isinstance(value, str):
            m = ENV_REF.match(value.strip())
            if m:
                return self.env.get(m.group(1)) or os.environ.get(m.group(1), "")
        return value

    # -- loading and saving --------------------------------------------------
    def _load(self) -> None:
        self.env = load_env_file(self.env_path)
        if self.config_path.exists():
            self.data = yaml.safe_load(self.config_path.read_text(encoding="utf-8-sig")) or {}
        for raw in self.data.get("sources") or []:
            entry = {"raw": dict(raw), "privacy": raw.get("privacy", "full")}
            name = str(raw.get("name", "calendar"))
            prefix = str(raw.get("prefix", "")).strip()
            entry["label"] = prefix[1:-1] if prefix.startswith("[") and prefix.endswith("]") else (prefix or name)
            entry["slug"] = name
            url = raw.get("url")
            if raw.get("type", "ics") == "ics" and url and not raw.get("path"):
                m = ENV_REF.match(str(url).strip())
                entry["var"] = m.group(1) if m else None
                entry["link"] = self._resolve(str(url))
            else:
                entry["var"], entry["link"] = None, None  # file or CalDAV source: kept as is
            self.sources.append(entry)

    def _unique_var(self, slug: str, own: dict) -> str:
        base = "CAL_" + slug.upper().replace("-", "_") + "_URL"
        var, n = base, 2
        while any(s is not own and s.get("var") == var for s in self.sources):
            var, n = f"{base[:-4]}_{n}_URL", n + 1
        return var

    def save(self) -> None:
        data = dict(self.data)
        data.setdefault("timezone", "UTC")
        data.setdefault("window", {"past_days": 7, "future_days": 60})
        data.setdefault("dedupe", True)
        data.setdefault("prune_removed_sources", True)
        data.setdefault("safety", {"max_deletes": 100})
        env = {k: v for k, v in self.env.items() if not k.startswith("CAL_")}
        out_sources, used = [], set()
        for s in self.sources:
            raw = dict(s["raw"])
            slug = s["slug"]
            while slug in used:
                slug += "-2"
            used.add(slug)
            raw["name"] = slug
            raw["prefix"] = f"[{s['label']}] "
            raw["privacy"] = s["privacy"]
            if s.get("link") is not None:
                var = s.get("var") or self._unique_var(slug, s)
                if not var.startswith("CAL_"):
                    var = self._unique_var(slug, s)
                s["var"] = var
                raw.update({"type": "ics", "url": "${" + var + "}"})
                raw.pop("path", None)
                env[var] = s["link"]
            out_sources.append(raw)
        data["sources"] = out_sources
        header = (
            "# calsync configuration - created by 'calsync setup'.\n"
            "# Run 'calsync setup' again to add, change or remove calendars.\n"
            "# Calendar links are kept separately in calsync.env (private).\n"
            "# Every option: references/config-reference.md\n\n"
        )
        body = yaml.safe_dump(data, sort_keys=False, default_flow_style=False, allow_unicode=True)
        self.config_path.write_text(header + body, encoding="utf-8")
        save_env_file(self.env_path, env)
        self.env = env

    # -- default implementations of the pluggable parts ---------------------
    def _window(self):
        w = self.data.get("window") or {}
        now = datetime.now(timezone.utc)
        return now - timedelta(days=int(w.get("past_days", 7))), now + timedelta(days=int(w.get("future_days", 60)))

    def _test_link(self, link: str) -> tuple[bool, str]:
        from .config import SourceConfig
        from .sources import extract_events, fetch_url

        try:
            text = fetch_url(link)
            tz = ZoneInfo(self.data.get("timezone", "UTC"))
            start, end = self._window()
            src = SourceConfig(name="test", type="ics", raw={}, add_source_note=False)
            events = extract_events([text], src, start, end, tz, False)
        except Exception as exc:  # noqa: BLE001
            return False, str(exc)
        return True, f"{len(events)} events in the sync window"

    def _make_target(self, target: dict):
        from .config import parse_config
        from .targets import make_target

        tdata = dict(target)
        tdata["_dry_run"] = True
        cfg = parse_config(
            {"timezone": self.data.get("timezone", "UTC"),
             "sources": [{"name": "setup", "type": "ics", "path": "unused.ics"}],
             "target": tdata},
            self.config_path,
        )
        return make_target(cfg)

    # -- step 1: target --------------------------------------------------------
    def step_target(self) -> None:
        self.out("\nSTEP 1 of 3 - Where should all your events appear?")
        target = dict(self.data.get("target") or {})
        names = dict(TARGET_CHOICES)
        if target.get("type") in names:
            where = names[target["type"]]
            if target.get("calendar_name"):
                where += f", calendar '{target['calendar_name']}'"
            self.out(f"  Currently: {where}")
            if self.yes("  Keep this?", True):
                if target["type"] == "microsoft" and self.yes("  Check the Microsoft sign-in now?", False):
                    self._microsoft_signin(target, pick_calendar=False)
                return
        idx = self.choose("  Choose", [label for _, label in TARGET_CHOICES], 1)
        kind = TARGET_CHOICES[idx - 1][0]
        new = {"type": kind, "reminders": target.get("reminders", "none")}
        if kind == "microsoft":
            self.out("\n  calsync needs an app registration to write to Outlook (about 5 minutes,")
            self.out("  once): see 'Target: Outlook / Microsoft 365' in references/providers.md.")
            old_id = self._resolve(target.get("client_id", "")) if target.get("type") == "microsoft" else ""
            new["client_id"] = self.ask("  Application (client) ID", old_id or None)
            new["auth"] = "device_code"
            new["tenant_id"] = self.ask("  Tenant ID ('common' works for most accounts)", "common")
            self._microsoft_signin(new, pick_calendar=True)
        elif kind == "google":
            self.out("\n  Set-up steps: 'Target: Google Calendar' in references/providers.md.")
            new["calendar_id"] = self.ask("  Calendar ID (your Gmail address for your main calendar)")
            new["auth"] = "service_account"
            new["service_account_file"] = self.ask("  Path to the service account JSON key", "service-account.json")
        elif kind == "caldav":
            new["url"] = self.ask("  CalDAV server address", "https://caldav.icloud.com")
            new["username"] = self.ask("  Username (usually your email)")
            password = self.ask("  App-specific password")
            self.env["CALDAV_PASSWORD"] = password
            new["password"] = "${CALDAV_PASSWORD}"
            new["calendar_name"] = self.ask("  Calendar name to write into", "Consolidated")
        else:
            new["path"] = self.ask("  File to write", "consolidated.ics")
        self.data["target"] = new

    def _microsoft_signin(self, target: dict, pick_calendar: bool) -> None:
        self.out("\n  Signing in to Microsoft. If a code appears, open the link, enter the code and")
        self.out("  sign in with the account that should RECEIVE the events.")
        try:
            tgt = self.target_factory({k: self._resolve(v) for k, v in target.items()})
            account = getattr(tgt, "account", "") or "your account"
            self.out(f"  Signed in as {account}.")
            if not pick_calendar:
                return
            names = [n for n in tgt.calendar_names() if n]
        except Exception as exc:  # noqa: BLE001
            self.out(f"  Could not sign in or list calendars: {exc}")
            self.out("  Your choices are saved; fix the problem and run 'calsync setup' again.")
            return
        options = [f"{n} (your main calendar)" if n == "Calendar" else n for n in names]
        options.append("Create a new calendar for these events")
        default = names.index("Calendar") + 1 if "Calendar" in names else 1
        self.out("\n  Which calendar should receive the events?")
        pick = self.choose("  Choose", options, default)
        if pick == len(options):
            target["calendar_name"] = self.ask("  Name for the new calendar", "All calendars")
            self.out("  It will be created on the first sync.")
        elif names[pick - 1] != "Calendar":
            target["calendar_name"] = names[pick - 1]
        else:
            target.pop("calendar_name", None)

    # -- step 2: sources -----------------------------------------------------
    def show_sources(self, test: bool = True) -> None:
        if not self.sources:
            self.out("  No calendars added yet.")
            return
        for i, s in enumerate(self.sources, 1):
            label = f"[{s['label']}]"
            if s.get("link") is None:
                kind = "file" if s["raw"].get("path") else "CalDAV"
                self.out(f"  {i}) {label:<24} ({kind} source, kept as is)")
                continue
            status = ""
            if test:
                ok, msg = self.tester(s["link"]) if s["link"] else (False, "no link saved")
                status = f"OK - {msg}" if ok else f"PROBLEM - {msg}"
            self.out(f"  {i}) {label:<24} {PRIVACY_NAMES.get(s['privacy'], s['privacy']):<24} {status}")

    def step_sources(self) -> None:
        self.out("\nSTEP 2 of 3 - Calendars to bring in")
        self.out("  For each calendar you need its ICS link. Where to find it:")
        self.out("   - Outlook / Microsoft 365: Settings > Calendar > Shared calendars >")
        self.out("     Publish a calendar > 'Can view all details' > copy the ICS link")
        self.out("   - Google: Settings > (calendar) > Integrate calendar > Secret address in iCal format")
        self.out("   - iCloud: share icon next to the calendar > Public Calendar > copy link")
        self.out("  More: references/providers.md\n")
        if self.sources:
            self.out("  Checking your calendars...")
        self.show_sources(test=True)
        while True:
            self.out("\n  a) add a calendar   c) change one   r) remove one   t) test again   d) done")
            choice = self.ask("  What next?", "a" if not self.sources else "d").lower()[:1]
            if choice == "a":
                self.add_source()
                while self.yes("\n  Add another calendar?", True):
                    self.add_source()
            elif choice == "c" and self.sources:
                self.change_source(self._pick_source("change"))
            elif choice == "r" and self.sources:
                n = self._pick_source("remove")
                if n is not None and self.yes(f"  Remove [{self.sources[n]['label']}]? Its copies will be "
                                              "deleted from your calendar on the next sync.", False):
                    self.sources.pop(n)
            elif choice == "t":
                self.show_sources(test=True)
            elif choice == "d":
                if not self.sources:
                    self.out("  Add at least one calendar first.")
                    continue
                return

    def _pick_source(self, verb: str):
        self.show_sources(test=False)
        raw = self.ask(f"  Number of the calendar to {verb}")
        if raw.isdigit() and 1 <= int(raw) <= len(self.sources):
            return int(raw) - 1
        self.out("  No calendar with that number.")
        return None

    def _ask_link(self, label: str, current: str | None = None) -> str | None:
        while True:
            prompt = f"  Paste the ICS link for {label}" + (" (Enter = keep the current link)" if current else "")
            raw = self.inp(prompt + ": ").strip()
            if not raw and current:
                return current
            link, problem, note = check_link(raw)
            if problem:
                self.out(f"  {problem}")
                if not self.yes("  Try again?", True):
                    return None
                continue
            if note:
                self.out(f"  Note: {note}")
            self.out("  Testing the link...")
            ok, msg = self.tester(link)
            if ok:
                self.out(f"  OK - {msg}.")
                return link
            self.out(f"  Could not read this calendar: {msg}")
            if self.yes("  Paste a different link?", True):
                continue
            return link if self.yes("  Keep this link anyway?", False) else None

    def _ask_privacy(self, current: str = "full") -> str:
        default = {"full": "f", "title": "t", "busy": "b"}.get(current, "f")
        while True:
            raw = self.ask("  Show (f)ull details, (t)itle and location only, or just (b)usy?", default).lower()[:1]
            if raw in ("f", "t", "b"):
                return {"f": "full", "t": "title", "b": "busy"}[raw]

    def add_source(self) -> None:
        label = self.ask("\n  Short label for this calendar, shown in front of its events (e.g. Work, Oxford)")
        label = re.sub(r"[\[\]\"\\]", "", label).strip()
        if not label:
            self.out("  A label is needed.")
            return
        if any(s["label"].lower() == label.lower() for s in self.sources):
            self.out(f"  You already have a calendar labelled [{label}]. Use 'c' to change it.")
            return
        link = self._ask_link(f"[{label}]")
        if link is None:
            self.out("  Not added.")
            return
        privacy = self._ask_privacy()
        self.sources.append({"label": label, "slug": slugify(label), "var": None, "link": link,
                             "privacy": privacy, "raw": {"type": "ics"}})
        self.out(f"  Added [{label}].")

    def change_source(self, n) -> None:
        if n is None:
            return
        s = self.sources[n]
        new_label = re.sub(r"[\[\]\"\\]", "", self.ask("  Label", s["label"])).strip() or s["label"]
        s["label"] = new_label
        if s.get("link") is not None:
            link = self._ask_link(f"[{new_label}]", current=s["link"])
            if link is not None:
                s["link"] = link
        s["privacy"] = self._ask_privacy(s["privacy"])
        self.out(f"  Updated [{new_label}].")

    # -- step 3: save, preview, sync, schedule -------------------------------
    def step_finish(self) -> None:
        self.out("\nSTEP 3 of 3 - Save and sync")
        self.save()
        self.out(f"  Saved {self.config_path.name} and your private links in {self.env_path.name}.")
        if self.runner is None:
            from .cli import main as cli_main

            def runner(args):
                return cli_main(args)
            self.runner = runner
        cfg = str(self.config_path)
        if not self.yes("  Preview what will change now? (nothing is written)", True):
            return
        self.runner(["sync", "-c", cfg, "--dry-run"])
        if self.yes("\n  Copy everything into your calendar now?", True):
            code = self.runner(["sync", "-c", cfg])
            if code == 3 and self.yes(
                "  calsync paused because many old copies would be removed (only calsync's own "
                "copies, never your events). Go ahead?", False
            ):
                self.runner(["sync", "-c", cfg, "--force"])
        if self.yes("\n  Keep your calendar in sync automatically every 30 minutes?", True):
            scheduler = self.scheduler
            if scheduler is None:
                from .schedule import install as scheduler
            scheduler(self.config_path, minutes=30, out=self.out)

    # -- run -------------------------------------------------------------
    def run(self) -> int:
        self.out("calsync setup - bring all your calendars into one, in a few minutes.")
        self.out("Press Enter to accept the suggestion in [brackets].")
        if "timezone" not in self.data:
            while True:
                tz = self.ask("\nYour time zone (e.g. Europe/London, America/New_York)", "Europe/London")
                try:
                    ZoneInfo(tz)
                    self.data["timezone"] = tz
                    break
                except (ZoneInfoNotFoundError, ValueError):
                    self.out("  Unknown time zone name, please try again.")
        self.step_target()
        self.step_sources()
        self.step_finish()
        self.out("\nAll done. Run 'calsync setup' any time to add or change calendars.")
        return 0


def run_setup(config_path) -> int:
    try:
        return Wizard(config_path).run()
    except (KeyboardInterrupt, EOFError):
        print("\nSetup cancelled. Nothing was saved unless step 3 was reached.")
        return 1
