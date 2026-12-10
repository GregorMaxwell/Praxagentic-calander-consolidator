# Connector mode: consolidating with Claude's calendar tools

Use this when the calsync script cannot reach the calendars but Claude has
calendar connectors (for example Microsoft 365 or Google Calendar tools). It
suits a one-off or occasional consolidation; for continuous syncing, set up
the script (SKILL.md step 5).

## Rules (same guarantees as the script)

1. **Tag every copy.** Put this line at the end of each copy's description:
   `[calsync:<source-name>:<origin-uid-or-event-id>:<start-in-UTC-ISO>]`
   This is how copies are found again later.
2. **Only touch tagged events** in the target. Never edit or delete anything
   without the tag.
3. **No attendees** on copies, and send no invitations or updates.
4. **Skip** cancelled events, and anything that already carries a `[calsync:`
   tag (that is a copy; mirroring it again would loop).
5. Apply the same `prefix` and `privacy` choices the user picked
   (`full`, `title`, `busy`).
6. If a source cannot be read, **leave its copies alone**.
7. Before the first write, show the user how many copies will be created,
   updated and deleted, and get a yes.

## Steps

1. Agree sources, target calendar, window (default: today to 90 days ahead),
   prefixes and privacy with the user.
2. For each source, list events in the window with the connector's calendar
   search or list tool. Expand recurring events to occurrences if the tool
   does not.
3. List events in the target calendar for the same window and collect the
   tagged ones into a map keyed by tag.
4. Work out the plan:
   - tag in sources but not target → **create**
   - tag in both, but title, time, location or description differ → **update**
   - tag in target but no longer in a source that loaded fine → **delete**
5. Show the plan; on approval apply it with the connector's create, update and
   delete event tools, setting reminders off where the tool allows it.
6. Report the counts and any failures.
