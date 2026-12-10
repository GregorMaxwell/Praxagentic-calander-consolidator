# Configuration reference

The config is YAML. The easiest way to create and edit it is `calsync setup`.

Any string may contain `${NAME}` or `${NAME:-default}`. Values come from
`calsync.env` next to the config (one `NAME=value` per line; `calsync setup`
writes it), then from environment variables. `calsync.env` wins when both
have the same name. A missing value without a default is an error, so a
forgotten secret fails loudly instead of silently.

## Top level

| Key | Default | Meaning |
|---|---|---|
| `timezone` | `UTC` | IANA zone (e.g. `Europe/London`) for events with "floating" times. |
| `window.past_days` | `7` | Manage events from this many days ago. |
| `window.future_days` | `90` | ...up to this many days ahead. |
| `dedupe` | `true` | Same meeting (same iCal UID and start) in several sources becomes one copy. The first source listed wins. |
| `prune_removed_sources` | `true` | Delete copies from sources no longer in the config. |
| `safety.max_deletes` | `100` | Stop if a run would delete more than this. Override once with `--force`. |
| `sources` | required | List of sources, below. |
| `target` | required | The one target, below. |

## Sources

| Key | Applies to | Meaning |
|---|---|---|
| `name` | all | Unique label, stored on every copy. Renaming a source re-creates its copies. |
| `type` | all | `ics` or `caldav`. |
| `url` | ics, caldav | iCal link (`https://` or `webcal://`) or CalDAV server URL. |
| `path` | ics | Local .ics file instead of a URL (relative to the config file). |
| `username`, `password` | caldav | Credentials (use `${...}`). |
| `calendars` | caldav | Display names to include; omit for all. |
| `prefix` | all | Text added before every title, e.g. `"[Work] "`. |
| `privacy` | all | `full`, `title` (title + location) or `busy` (no details). |
| `busy_label` | all | Title used when `privacy: busy`. Default `Busy`. |
| `skip_free` | all | Skip events marked free/transparent. |
| `skip_all_day` | all | Skip all-day events. |
| `skip_tentative` | all | Skip tentative events. |
| `include_keywords` | all | Only events whose title contains one of these (case-insensitive). |
| `exclude_keywords` | all | Skip events whose title contains one of these. |
| `add_source_note` | all | Append "Mirrored from '<name>' by calsync." to descriptions. Default `true`. |

Cancelled events are always skipped. Recurring events are expanded into
individual occurrences inside the window, including moved or edited instances.

## Target

Common: `type` (`ics_file`, `caldav`, `google`, `microsoft`) and `reminders`
(`none` by default so copies don't double-alert you, or `default`).

| Type | Keys |
|---|---|
| `ics_file` | `path` (default `consolidated.ics`), `calendar_name` |
| `caldav` | `url`, `username`, `password`, and `calendar_name` or `calendar_url` |
| `google` | `calendar_id` (default `primary`), `auth` (`service_account` or `oauth`), `service_account_json` / `service_account_file`, or `client_secrets_file` + `token_file` |
| `microsoft` | `client_id`, `auth` (`device_code` or `client_credentials`), `tenant_id` (default `common`), `client_secret`, `user`, `calendar_name` (created if missing unless `create_calendar: false`), `token_cache_file` |

## How calsync recognises its own events

| Target | Marker |
|---|---|
| ics_file, CalDAV | UID ends with `@calsync`; `X-CALSYNC-SOURCE` and `X-CALSYNC-HASH` properties |
| Google | private extended properties `calsync_managed=1`, `calsync_id`, `calsync_source`, `calsync_hash` |
| Microsoft | single-value extended property `String {6b9c2f1e-3d4a-4c8b-9e2f-7a1d5c3b8e40} Name calsync` holding id, source and hash separated by pipes |

To remove everything calsync ever created, delete events carrying these markers
(or, simpler, use a dedicated target calendar and delete that calendar).
