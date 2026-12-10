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
environment variables referenced as `${NAME}` in the config, never in the
config file itself and never in git.

### 2. Install

```bash
pip install "calsync[all] @ git+https://github.com/GregorMaxwell/Praxagentic-calander-consolidator"
# or, from this folder:
pip install -e ".[all]"        # extras: caldav, google, microsoft, all
```

If installing is not possible, run it in place: `python -m calsync ...` from
this folder after `pip install -r requirements.txt`.

### 3. Write the config

Run `calsync init calsync.yaml` and edit it, or write it directly. Every option
is documented in `references/config-reference.md`. Target set-up (Google
service account, Microsoft app registration, CalDAV app passwords) is in
`references/providers.md`.

Start with `target.type: ics_file` if the user wants to see the result before
anything is written to a real calendar.

### 4. Check, preview, then sync

```bash
calsync check -c calsync.yaml            # loads every source, writes nothing
calsync sync  -c calsync.yaml --dry-run  # shows create/update/delete counts
calsync sync  -c calsync.yaml            # does it
```

Add `--json` for machine-readable output. Always show the user the dry-run
counts and get a yes before the first real sync into a live calendar. Exit
codes: 0 ok, 1 a source or write failed, 2 config error, 3 stopped by the
safety limit (re-run with `--force` only after the user confirms the deletes
are expected).

### 5. Keep it running

Pick what suits the user:

- **GitHub Actions (free, no computer needed)**: copy
  `.github/workflows/sync.example.yml` to `.github/workflows/sync.yml` in a
  **private** copy of the repo, put the config in the repo with `${NAME}`
  placeholders, and add each secret under Settings → Secrets and variables →
  Actions. Works best with ics/CalDAV sources and a CalDAV, Google
  service-account or Microsoft client-credentials target (no interactive sign-in).
- **cron / Task Scheduler** on the user's own machine, e.g. every 15 minutes:
  `*/15 * * * * cd ~/calsync && calsync sync -c calsync.yaml >> calsync.log 2>&1`
- **A Claude scheduled task** that runs the sync command, where the session can
  reach the network.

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
