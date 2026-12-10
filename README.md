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

## Quick start

```bash
pip install "calsync[all] @ git+https://github.com/GregorMaxwell/Praxagentic-calander-consolidator"
calsync init calsync.yaml        # writes an example config
# edit calsync.yaml, put secret links in environment variables
export WORK_CALENDAR_ICS_URL="https://..."
export PERSONAL_CALENDAR_ICS_URL="https://..."
calsync check -c calsync.yaml            # loads every source, writes nothing
calsync sync  -c calsync.yaml --dry-run  # shows what would change
calsync sync  -c calsync.yaml            # does it
```

Install only what you need with the `caldav`, `google` or `microsoft` extras.

A minimal config:

```yaml
timezone: Europe/London
sources:
  - name: work
    type: ics
    url: ${WORK_CALENDAR_ICS_URL}
    prefix: "[Work] "
  - name: personal
    type: ics
    url: ${PERSONAL_CALENDAR_ICS_URL}
    privacy: busy
target:
  type: google
  calendar_id: me@gmail.com
  service_account_json: ${GOOGLE_SERVICE_ACCOUNT_JSON}
```

To remove every copy calsync has ever made (your own events are untouched):
`calsync purge -c calsync.yaml` to count them, then add `--yes` to delete.

- Where to find each provider's iCal link and how to set up each target:
  [references/providers.md](references/providers.md)
- Every option: [references/config-reference.md](references/config-reference.md)

## Run it on a schedule

**GitHub Actions (free):** create a **private** repository from this one (use
the *Use this template* button, or copy it), copy
`.github/workflows/sync.example.yml` to `.github/workflows/sync.yml`, commit
your `calsync.yaml` (with `${...}` placeholders only), and add your secrets
under *Settings → Secrets and variables → Actions*. Keep your personal copy
private: Actions logs show your source names and event counts.

**Your own machine:** cron (`*/15 * * * * calsync sync -c ~/calsync/calsync.yaml`)
or Windows Task Scheduler.

## Use it as a Claude skill

This repository is also a Claude skill: `SKILL.md` tells Claude how to gather
your calendars, write the config, preview and run the sync, and set up a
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

Secret iCal links and app passwords are credentials. Keep them in environment
variables or CI secrets, never in the config file or in git. Report security
issues privately: see [SECURITY.md](SECURITY.md).

## Licence

MIT. See [LICENSE](LICENSE).
