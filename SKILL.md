---
name: calendar-consolidator
description: Consolidate events from many calendars (Google, Outlook/Microsoft 365, iCloud, CalDAV, any .ics link) into one target calendar or mailbox the user actually checks, and keep it in sync. Use when someone wants all their calendars in one place, to mirror a work calendar into a personal one (or the reverse), to block busy time across calendars, or to set up recurring calendar syncing.
---

# Calendar Consolidator

Mirror events from any number of source calendars into **one** target calendar,
and keep it in sync on every run. The engine is the `calsync` Python package in
this folder. It is safe by design:

- It only ever edits or deletes events **it created** (UIDs ending `@calsync`,
  or a private calsync tag on Google/Outlook). The user's own events in the
  target are never touched.
- If a source fails to load, that source's copies are **kept**, not deleted.
- Only a rolling window (default 7 days back, 90 ahead) is managed.
- A run that would delete more than `safety.max_deletes` events stops.
- Copies never include attendees, so no invitations are ever sent.
- Copies made by calsync are never mirrored again (no loops).

## Workflow

### 1. Gather what is needed (ask in one go)

- **Sources**: which calendars to pull from. For each one: a name, and either a
  secret iCal (.ics) link, a CalDAV account, or a file. See
  `references/providers.md` for where each provider hides its iCal link.
- **Target**: the one calendar everything should land in: Google, Outlook /
  Microsoft 365, a CalDAV calendar (iCloud, Fastmail, Nextcloud), or an .ics file.
  Suggest a dedicated calendar inside that account (for example "All
  calendars"), so the mirrored events can be hidden or removed in one click.
- **Privacy per source**: `full` (everything), `title` (title and location only)
  or `busy` (just "Busy"). Default to `busy` for anything mirrored *into* a work
  calendar that others can see.
- **Prefix per source** such as `[Work] `, so the user can tell copies apart.
- **How often** it should run (see step 5).

Treat secret iCal links, passwords and tokens as secrets: they go in
`calsync.env` (or environment variables) referenced as `${NAME}` in the
config, never in the config file itself, never in git, and never pasted into
the chat.

### 2. Install

```bash
git clone https://github.com/GregorMaxwell/Praxagentic-calander-consolidator
cd Praxagentic-calander-consolidator
python -m venv .venv && source .venv/bin/activate   # Windows: see docs/windows.md
pip install -e ".[all]"
```

On Windows, walk the user through `docs/windows.md`: it covers installing
Python and Git, the PowerShell script-execution block, and opening a new
window after installing.

### 3. Run the guided set-up (preferred when the user has a terminal)

```bash
calsync setup
```

It asks for the target (and signs in to Outlook / lets them pick the
calendar), then each source's label, ICS link and privacy level, tests every
link immediately, catches common mistakes (HTML instead of ICS link,
placeholder text, unpublished links), saves `calsync.yaml` plus the private
`calsync.env`, previews, syncs and offers to schedule automatic runs. Re-running
it shows every calendar's status and lets the user add, change or remove them.

Tell the user to paste links **into the set-up prompts, not into the chat**.
When giving commands with placeholders, say plainly that the whole placeholder
must be replaced, and give one command per block.

### 4. Or write the files directly (when Claude runs the commands)

Write `calsync.yaml` (every option: `references/config-reference.md`) with
`${NAME}` references, and put the values in `calsync.env` next to it as
`NAME=value` lines. `calsync.env` is loaded automatically and wins over
environment variables. Target set-up (Google service account, Microsoft app
registration, CalDAV app passwords) is in `references/providers.md`. Then:

```bash
calsync check                # loads every source, writes nothing
calsync sync --dry-run       # shows create/update/delete counts
calsync sync                 # does it
```

Add `--json` for machine-readable output and `-v` for detail. Always show the
user the dry-run counts and get a yes before the first real sync into a live
calendar. Exit codes: 0 ok, 1 a source or write failed, 2 config error, 3
stopped by the safety limit (re-run with `--force` only after the user
confirms the deletes are expected: they are only ever calsync's own copies).

### 5. Keep it running

- **On the user's computer:** `calsync schedule` (every 30 minutes; Windows
  Task Scheduler or cron). `calsync schedule --remove` stops it. Scheduled runs
  use `--non-interactive` and write to `calsync.log`.
- **GitHub Actions (computer can be off):** copy
  `.github/workflows/sync.example.yml` to `.github/workflows/sync.yml` in a
  **private** copy of the repo, commit `calsync.yaml`, and add each
  `calsync.env` line as an Actions secret. Needs a target without interactive
  sign-in: CalDAV, Google service account, or Microsoft client credentials.

## Connector mode (no script)

If scripts cannot reach the calendars but Claude has calendar connectors
(for example Microsoft 365 or Google Calendar tools), follow
`references/connector-mode.md`: read events with the connector, then create or
update copies in the target with the same rules (tag every copy, touch only
tagged events, no attendees, keep copies when a source fails). Prefer the
script for anything recurring; connector mode suits one-off consolidation.

## Troubleshooting

- **401/403 on an iCal link**: the secret link was reset, or the provider only
  publishes free/busy. Get a fresh link (see `references/providers.md`).
- **Outlook published calendars lag**: Microsoft refreshes published .ics feeds
  on its own schedule. Use the Microsoft target or CalDAV for near-real-time.
- **Wrong times on events without a time zone**: set `timezone:` in the config.
- **Duplicates of the same meeting**: keep `dedupe: true`; the first source
  listed wins.
- **Duplicates in the target**: run `calsync sync --dry-run`. If it plans to
  create everything again, calsync is not finding its earlier copies: report a
  bug. Otherwise a source is probably the target calendar itself; remove it.
  `calsync purge -c calsync.yaml` counts every calsync copy, and
  `calsync purge -c calsync.yaml --yes` deletes them all (never the user's own
  events), so the next sync starts clean.
- **Everything would be deleted**: almost always a broken or empty source. Run
  `calsync check` and fix the source before using `--force`.
