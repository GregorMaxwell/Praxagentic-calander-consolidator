# Calendar Consolidator (calsync)

**Put every calendar you have into the one calendar you actually check.**

calsync mirrors events from any number of calendars (work, personal, family,
clubs, client calendars) into a single target calendar, and keeps it in sync
on every run. It works as a plain command-line tool, on a free GitHub Actions
schedule, or as a **Claude skill** so Claude can set it up and run it for you.

```
 Google ─┐
 Outlook ─┤                         ┌──────────────────────────┐
 iCloud ──┼──▶  calsync (dedupe, ──▶│ One calendar you monitor │
 CalDAV ──┤     privacy, prefix)    └──────────────────────────┘
 .ics ────┘
```

## Features

- **Sources:** any iCal / .ics link (Google, Outlook, Microsoft 365, iCloud,
  Proton, Fastmail, Calendly, school and club calendars), CalDAV accounts, or
  local files.
- **Targets:** Google Calendar, Outlook / Microsoft 365, any CalDAV calendar
  (iCloud, Fastmail, Nextcloud), or a single .ics file.
- **Real sync, not a one-off copy:** new events are added, changed ones
  updated, cancelled or deleted ones removed.
- **Privacy per source:** full details, title only, or just "Busy".
- **Prefixes** like `[Work]` so you can see where each event came from.
- **De-duplication** of the same meeting invited to several addresses.
- **Recurring events** expanded correctly, including moved instances.

## Safe by design

- Only edits or deletes events **it created**. Your own events in the target
  calendar are never touched.
- If a source fails to load, its copies are **kept**, not wiped.
- Only a rolling window (default 7 days back, 90 ahead) is managed.
- Stops instead of deleting more than `safety.max_deletes` events in one run.
- Copies never include attendees, so **nobody receives invitations**.
- Never re-mirrors its own copies, so no loops.
- Reminders are off on copies by default, so you aren't alerted twice.

## Quick start (about 10 minutes)

You need Python 3.10 or newer and Git. **On Windows, follow
[docs/windows.md](docs/windows.md)**, which covers installing both.

```bash
git clone https://github.com/GregorMaxwell/Praxagentic-calander-consolidator
cd Praxagentic-calander-consolidator
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[all]"
calsync setup
```

`calsync setup` walks you through everything in one go:

1. **Where should everything appear?** Pick Outlook / Microsoft 365, Google,
   iCloud / CalDAV, or a test file. For Outlook it signs you in and lets you
   pick the calendar (or create a new one).
2. **Which calendars should come in?** For each one: a short label (shown in
   front of its events, like `[Oxford]`), its ICS link, and how much detail to
   show (full, title only, or just "Busy"). Every link is tested on the spot,
   and common mistakes are caught: an HTML link instead of the ICS one,
   placeholder text, a link that was reset or unpublished.
3. **Preview, sync, and keep it in sync.** You see exactly what will change,
   then calsync copies everything across and can set itself to run every 30
   minutes (Windows Task Scheduler, or cron on macOS and Linux).

Run `calsync setup` again at any time to see every calendar with its status
and add, change or remove calendars.

Before you start, have each calendar's **ICS link** ready (see
[where to find them](references/providers.md)). If your calendars should go
into Outlook, also do the one-off
[app registration](references/providers.md#target-outlook--microsoft-365)
(about 5 minutes).

### Where things are kept

| File | What | Share it? |
|---|---|---|
| `calsync.yaml` | your calendars, labels and settings | safe: contains no links |
| `calsync.env` | the private ICS links and passwords | **never**: anyone with a link can read that calendar |
| `msal-token-cache.json` | your saved Microsoft sign-in | **never** |
| `calsync.log` | results of automatic runs | fine |

All of these are in `.gitignore`.

### Everyday commands

| Command | What it does |
|---|---|
| `calsync setup` | add, change or remove calendars |
| `calsync sync` | sync now |
| `calsync sync --dry-run` | show what would change, change nothing |
| `calsync check` | test every calendar link |
| `calsync schedule` / `calsync schedule --remove` | start / stop automatic syncing |
| `calsync purge` then `calsync purge --yes` | count / remove every copy calsync made |

Commands use `calsync.yaml` in the current folder; add `-c path/to/file.yaml`
for another. Add `-v` to see more detail.

### Writing the config by hand

`calsync init` writes a commented example config instead. Every option is in
[references/config-reference.md](references/config-reference.md) and
provider set-up is in [references/providers.md](references/providers.md).

## Run it in the cloud instead

**GitHub Actions (free, works with your computer off):** create a **private**
repository from this one, copy `.github/workflows/sync.example.yml` to
`.github/workflows/sync.yml`, commit your `calsync.yaml` (it holds no links),
and add each line of your `calsync.env` as a secret under *Settings → Secrets
and variables → Actions*. Use a target that needs no interactive sign-in:
CalDAV, Google with a service account, or Microsoft with client credentials.
Keep that repository private: Actions logs show your calendar names.

## Use it as a Claude skill

This repository is also a Claude skill: `SKILL.md` tells Claude how to gather
your calendars, run the set-up, preview and run the sync, and set up a
schedule. To use it, add this folder as a skill in your Claude app (or download
the packaged `.skill` file from Releases), then ask something like *"put my
work and personal calendars into my Gmail calendar"*. If Claude has calendar
connectors but can't run scripts, the skill falls back to the steps in
[references/connector-mode.md](references/connector-mode.md).

## Development

```bash
pip install -e ".[all,dev]"
pytest
```

Tests use local fixture calendars and an in-memory target, so they need no
accounts or network. Contributions are welcome: see
[CONTRIBUTING.md](CONTRIBUTING.md).

## Security

Secret iCal links and app passwords are credentials. calsync keeps them in
`calsync.env` (git-ignored), or reads them from environment variables or CI
secrets. Never put them in the config file or in git. Report security
issues privately: see [SECURITY.md](SECURITY.md).

## Licence

MIT. See [LICENSE](LICENSE).
