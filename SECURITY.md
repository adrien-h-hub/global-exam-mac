# OrbitAutoPilot security and data note

Last updated: 2027-01-02 · Current release: 3.7.42

OrbitAutoPilot (published as **Global Exam Bot**) is a desktop application for
macOS 11 or newer (Universal2) and Windows 10 or newer (x64). This document
describes what the current client stores on the computer and what it sends over
the network. It replaces the old 3.5.x database runbook.

## What the app stores on the computer

The app keeps its files in a private data folder:

- macOS: `~/Library/Application Support/OrbitAutoPilot`
- Windows: `%APPDATA%\OrbitAutoPilot`

The folder is created with owner-only permissions (`0700`) where the operating
system supports it. Sensitive files use `0600`.

- **`session.bin` and the macOS Keychain entry.** The saved sign-in stores the
  username and the licence key. The payload is encrypted with a key derived from
  the machine fingerprint before it is written. On macOS it is kept in the
  Keychain (service `OrbitAutoPilot`, account `session`) and mirrored to
  `session.bin`; on Windows it is kept in `session.bin`. The file is `0600`.
- **`globalexam.bin` and its macOS Keychain entry.** When the user saves the
  GlobalExam account, the email and password are encrypted with a key derived
  from the machine fingerprint before writing. On macOS the encrypted payload is
  kept in the Keychain (service `OrbitAutoPilotGlobalExam`, account
  `globalexam`) and mirrored to `globalexam.bin`; on Windows it is kept in
  `globalexam.bin`. The file is `0600`.
- **`planner.json`.** The semester planner stores the end date, time and
  activity goals, target score, weekly auto-launch hours, progress counters,
  session history and enabled state. It is written atomically with mode `0600`
  and holds no password or licence key.
- **`licence_cache.json`.** The last valid licence response is cached for the
  12-hour offline grace period. It contains the username, licence key, plan,
  start and end dates, account email, hardware id, owner flag and renewal
  fields. It is written atomically with mode `0600`. Blocked, expired and
  invalid licences are never cached.
- **Browser profiles.** `bot_browser_profile_mac` / `bot_browser_profile_win`
  and `profiles/compte-1` / `profiles/compte-2` (multi mode) are Chromium
  profiles used to open GlobalExam. They store browser cookies, cache, local
  storage and site login sessions, like a normal browser profile. They are not
  encrypted by the app and live in the same private data folder.
- **Run files.** `settings.json` holds preferences (language, appearance,
  activity counts, update channel and optional HTTPS update source).
  `window.json` holds the window size and position. `history.jsonl` stores run
  statistics. `batch.json` and `batch-compte-*.json` store queue progress.
  `selector_map.json` stores learned page-selector fallbacks.
  `engine_error.json` stores the last engine error, type and traceback for
  support; it is written without exam content, but a traceback can include local
  paths and internal module names.
- **`orbitautopilot.log`.** A local rotating log (512 KiB per file, 3 backups,
  file mode `0600`). It records licence outcomes, browser and launcher events,
  page clicks, selector repairs and question/answer summaries. It can contain
  account names, page text, click labels, question or answer labels, URLs and
  local paths. The app does not deliberately write passwords, licence keys or
  the session token to the log, but the log should still be treated as private.
- **`support/` and exported support bundles.** A local support report ZIP can
  contain `report.txt`, masked settings, a redacted log tail and recent
  auto-repair page-change screenshots and JSON files from the support folder.
  Screenshots can show page content. Exported support bundles contain
  `diagnostics.json`, `diagnostics.txt` and a redacted log tail. The full
  hardware id is masked (prefix/suffix only); no licence key, password or
  session token is read into the bundle.
- **Update files.** `update_result.json` records the last update result. A
  temporary `.previous` copy may exist only while a swap is in progress and is
  removed after success or a restored failure; Windows keeps a `.version` sidecar
  beside the executable. Downloaded update archives stay in a temporary folder
  until the update helper removes them.

## What the app sends over the network

The client never reads or writes the licence tables directly. It calls
Supabase RPC functions over HTTPS with the project's publishable key
(`sb_publishable_...`) bundled in `ge_secrets.json`.

### Licence service (Supabase)

- **`login_licence`:** username, password, licence key and a list of candidate
  machine fingerprints (`p_hwids`). The password is checked server-side against
  a bcrypt hash and is not stored by the client.
- **`update_licence_heartbeat`:** username, licence key, primary machine
  fingerprint and activity status (`IDLE`, `FARMING` or `OFFLINE`). Used for
  saved-session checks, the pre-run licence check, the 12-hour offline grace and
  heartbeats while the app runs.
- **`register_device`:** username, password, licence key, machine fingerprints,
  one-time approval code, device name and platform. Used when a new computer
  asks the owner for a device slot.
- **`list_licence_devices` / `remove_licence_device`:** username, licence key,
  primary fingerprint and, for removal, the device row id.
- **`request_account`:** username, email, password, licence key and optional
  message. The server stores the password as a bcrypt hash and keeps the request
  pending until the owner decides.
- **`create_support_ticket`:** username, licence key, machine fingerprint, app
  version, operating-system label, the user's description and a masked report:
  `report_text` (up to 12,000 characters), masked settings, and up to 200
  redacted log lines. Passwords, the session file and raw answer text are not
  sent; log lines with click labels or question/answer arrows are redacted
  before sending.
- **`list_my_support_tickets`:** username, licence key and primary fingerprint.
  It returns only the user's own ticket number, status, owner reply and dates.

### Machine fingerprint

The fingerprint is used only for licence binding and support checks:

- macOS: SHA-256 of the platform UUID (first 16 hexadecimal characters,
  prefixed `mac-`), with the hardware UUID, MAC address or node value as
  fallbacks when the UUID is unavailable.
- Windows: SHA-256 of the registry `MachineGuid` (first 16 hexadecimal
  characters, prefixed `win-`), with the MAC address or node value as a
  fallback.

The app sends the ordered candidate list during login and device registration,
and the primary fingerprint for heartbeats, device management and support
tickets. The full value is not placed in an exported support bundle or a ticket
report; those use a masked form.

### Updates

The updater fetches `manifest.json` and the macOS DMG or Windows ZIP from GitHub
Releases over HTTPS. It checks the SHA-256 digest from the manifest before
installing. No account data is attached to these requests. A custom HTTPS
update source can be configured by the user in Preferences.

### GlobalExam and the browser

The app opens the installed browser directly on GlobalExam (and any site the
user opens in that profile), so that traffic goes straight from the browser to
those sites. A renewal link supplied by the owner is opened in the default
browser only when the user clicks it. There is no analytics, advertising or
crash-reporting SDK in the client.

## Owner panel and privileged key

The owner panel only works when the owner supplies a privileged Supabase key on
the owner's own computer. The key is read from the environment
(`SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_SERVICE_KEY` or `SERVICE_ROLE_KEY`; the
environment wins) or from `owner_key.json` / `owner_key.env` in the app data
folder. The app accepts only a privileged key, never the publishable key, and
never writes this key. Without it the panel stays read-only and explains which
file to create.

With the key, the owner panel can list account requests, licences and support
tickets, and call the owner-only admin RPCs to approve or refuse requests, block,
unblock, extend, change the plan or device slots, change renewal details, and
close tickets. The owner sees the request fields (username, email, licence key,
plan, message), licence rows (including usernames, dates and registered device
fingerprints) and ticket details (including descriptions and masked reports).
Approving a request that would take over another username's licence asks for an
explicit confirmation that names the conflicting username; the default answer
is no, and `decide_account` is called with the overwrite flag only after that
confirmation.

## Build and repository rules

- `ge_secrets.json` contains only `SUPABASE_URL` and the publishable key. The
  build refuses a privileged key or a URL that is not `https://`. The file is
  git-ignored and is never committed.
- The GitHub Actions secret `GE_SECRETS_JSON` holds the same URL and publishable
  key only; `DISCORD_WEBHOOK_URL` (or the same key inside `GE_SECRETS_JSON`) is
  required and added to the bundled `ge_secrets.json` for support ticket alerts;
  the build fails without it. The database
  password, service-role key and JWT signing keys stay server-side and are
  never put in the client, a build artifact, a Gist or Git.
- The SQL migrations in `supabase/migrations/` define the licence tables, RPCs
  and grants. Passwords are stored as bcrypt hashes; public table access is
  revoked and the publishable client uses only the granted RPCs.
- The distributed macOS and Windows builds are unsigned unless the signing
  secrets are configured. The updater relies on HTTPS and the manifest SHA-256
  digest, and reports `signed` and `notarized` from the manifest.
- Supported installs are 3.6.0 and newer. The current release is 3.7.42, which
  gives the Mac app the same self-update path as Windows: it reads the GitHub
  release manifest, offers the same "Update now" / "Later" popup, installs
  itself in `/Applications` when opened from a DMG or Downloads folder, and the
  detached update helper restores the previous bundle when the new app exits
  during startup. It also
  finishes each activity of a batch: the last question is validated, the
  result page ("Bravo pour ce résultat !", the "Information Overload"
  "Passer à la suite" pop-in and "Retour au parcours") is handled, and the next
  activity starts without a stop. It also keeps the 3.7.26 fill-in-the-blank
  fix that fills every blank before Valider. It keeps the 3.7.19 read-only `--live-check` command, Cadran
  connection test, flexible planner catch-up, post-release verification, real
  interface tests, keyboard access, backup and restore, clickable watchdog
  notifications and diagnostic log masking, plus the 3.7.18 Cadran dashboard,
  watchdog, planner catch-up and hidden diagnostic log, the support ticket
  Discord alert (webhook in `ge_secrets.json`), the live Bot screen, background
  tray mode, hidden GlobalExam sign-in and automatic activity navigation.
  Versions 3.5.6 and older cannot sign in and should not be distributed.
