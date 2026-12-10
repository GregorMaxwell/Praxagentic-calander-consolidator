# Provider set-up guide

Menu names change from time to time; if a step below does not match what you
see, search the provider's help for "secret iCal address" or "publish calendar".

## Sources: getting a calendar's iCal (.ics) link

A secret iCal link gives read access to a calendar to anyone who has it. Treat
it like a password: store it in an environment variable or a GitHub Actions
secret, and reset it in the provider if it leaks.

| Provider | Where to find it |
|---|---|
| Google Calendar | calendar.google.com → Settings → click the calendar → *Integrate calendar* → **Secret address in iCal format**. (Workspace admins can disable this.) |
| Outlook.com | outlook.live.com → Settings → Calendar → *Shared calendars* → **Publish a calendar** → choose "Can view all details" → copy the **ICS** link. |
| Microsoft 365 (work) | Outlook on the web → Settings → Calendar → *Shared calendars* → **Publish a calendar** (your admin must allow publishing). |
| iCloud | Calendar app or icloud.com → share icon next to the calendar → tick **Public Calendar** → copy the `webcal://` link. Note this makes it public-by-link; CalDAV (below) is the private option. |
| Fastmail | Settings → Calendars → edit calendar → *Share* → **iCal (read-only) URL**. |
| Proton Calendar | Settings → Calendars → *Share with anyone* → create link with full details. |
| Others (Calendly, school, sports clubs, Teamup) | look for "Subscribe", "iCal", "ICS" or "webcal". |

`webcal://` links are accepted; calsync fetches them over HTTPS.

## Sources and targets over CalDAV

| Provider | URL | Password |
|---|---|---|
| iCloud | `https://caldav.icloud.com` | an **app-specific password** from account.apple.com → Sign-In and Security |
| Fastmail | `https://caldav.fastmail.com/dav/` | an app password with CalDAV access |
| Nextcloud | `https://<server>/remote.php/dav` | an app password |
| Zoho | `https://calendar.zoho.com/caldav/` (check Zoho's docs for your region) | app password |

Select calendars by display name with `calendars: ["Family"]` (sources) or
`calendar_name:` (target).

## Target: Google Calendar

**Option A: service account (recommended for unattended runs)**

1. In Google Cloud Console create a project and enable the **Google Calendar API**.
2. Create a **service account**, then a JSON key for it.
3. In Google Calendar, open the target calendar's settings → *Share with
   specific people* → add the service account's email with **Make changes to
   events**.
4. Put the whole JSON key in the `GOOGLE_SERVICE_ACCOUNT_JSON` environment
   variable (or point `service_account_file` at the file, kept out of git).
5. Set `calendar_id` to the calendar's ID (Settings → *Integrate calendar* →
   Calendar ID; for your main calendar it is your email address).

**Option B: OAuth (your own machine)**

1. Create an OAuth client of type *Desktop app* and download its JSON as
   `google-client-secret.json`.
2. Set `auth: oauth`. The first run opens a browser to sign in; the token is
   saved to `google-token.json`. Keep both files out of git.

## Target: Outlook / Microsoft 365

1. Go to entra.microsoft.com → *App registrations* → **New registration**.
   - Personal Outlook.com, or work accounts with interactive sign-in:
     supported account types "Accounts in any organizational directory and
     personal Microsoft accounts". Under *Authentication*, enable **Allow
     public client flows**. Add the delegated permission
     **Calendars.ReadWrite**.
   - Unattended work-tenant runs: add the **application** permission
     Calendars.ReadWrite, have an admin grant consent, and create a client
     secret. Consider an application access policy to restrict the app to the
     one mailbox.
2. Config:
   - Device code: `auth: device_code`, `client_id`, `tenant_id: common` (or your
     tenant ID). The first run prints a code to enter at
     microsoft.com/devicelogin; the token cache is saved to
     `msal-token-cache.json`.
   - Client credentials: `auth: client_credentials`, `client_id`, `tenant_id`,
     `client_secret`, and `user: mailbox@yourcompany.com`.
3. Optional `calendar_name:` to write into a secondary calendar instead of the
   default one.

## Target: .ics file

Writes `consolidated.ics`. Handy for previewing, backups, or hosting privately
and subscribing from any calendar app. **Never** commit it to a public repo or
publish it on a public site: it contains your calendar.
