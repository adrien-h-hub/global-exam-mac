# OrbitAutoPilot security runbook

## Current status (2026-12-15)

- The live licence database is in Supabase project `tyuwurkhqlyjsirrmucw` (`https://tyuwurkhqlyjsirrmucw.supabase.co`). It is now in the connected organization.
- `supabase/migrations/20261215120000_lock_legacy_licences.sql` was applied on 2026-12-15.
- Before any row change, the four legacy tables were copied into the private schema:
  - `private.licences_snapshot_20261215` (28 rows)
  - `private.active_sessions_snapshot_20261215` (28 rows)
  - `private.hwid_blacklist_snapshot_20261215` (0 rows)
  - `private.app_settings_snapshot_20261215` (1 row)

  The row counts matched the live tables. The snapshots hold the old plain-text app passwords. Only the `postgres` owner can read the `private` schema; `anon`, `authenticated` and `service_role` have no access. Drop the snapshots when the rollback window ends.
- Row-level security is on for `public.licenses`, `public.active_sessions`, `public.hwid_blacklist` and `public.app_settings`. No policies exist. Direct privileges for `anon`, `authenticated` and `PUBLIC` were revoked on all four tables.
- `licenses.app_password` was dropped. All 28 rows now hold bcrypt hashes in `password_hash`.
- `public.login_licence(...)` and `public.update_licence_heartbeat(...)` are the only functions that `anon` can execute. Both are `security definer` with a fixed `search_path`. The older `public.rls_auto_enable()` helper no longer grants execute to `public`, `anon` or `authenticated`.
- Live checks after the migration:
  - `GET /rest/v1/licenses?select=...`, `/active_sessions`, `/hwid_blacklist` and `/app_settings` with the publishable key return `401` (`permission denied for table`).
  - `POST /rest/v1/rpc/login_licence` with test values returns `{"ok": false, "error": "invalid"}`.
  - `POST /rest/v1/rpc/update_licence_heartbeat` with test values returns `{"ok": false, "error": "not_authorised"}`.
  - A temporary synthetic licence row was logged in and heartbeated through the publishable key on 2026-12-15. Both functions returned `ok: true`, the session row was written, and the test rows were deleted. The customer row counts stayed at 28 licences and 28 sessions.
- Client 3.5.8 uses the project's publishable key (`sb_publishable_...`). The GitHub Actions secret `GE_SECRETS_JSON` holds the Supabase URL and that publishable key only. The 3.5.8 Windows bundle and macOS DMG were checked: their `ge_secrets.json` contains the publishable key, not the old legacy anon key. Published 3.5.7 builds also embed the publishable key.
- The legacy JWT-based `anon` and `service_role` keys are disabled. A request with the old legacy anon key returns `401` with `Legacy API keys are disabled`; the publishable key still returns `{"ok": false, "error": "invalid"}` for a test login and `401` for table reads. The new `sb_secret_...` key stays server-side only and is never put in the client, the build secret, a Gist or Git.
- Installed clients 3.5.6 and older use direct table access and cannot sign in after this change. Clients 3.5.7 and newer use the server functions with the publishable key, so 3.5.7 still works. Users on 3.5.6 or older must install 3.5.9 or newer.
- Client 3.5.9 fixes a dashboard startup crash in 3.5.8. Do not distribute 3.5.8; use 3.5.9 or newer.
- The Supabase database password was rotated on 2026-12-15. The new password is not stored in the repository, this runbook or a client. The app and licence functions use the HTTPS API and the publishable key, not the database password. Any external tool or deployment that still uses the old direct database password will fail. Reset it in **Project Settings → Database** if you need a known password for direct connections.
- The active JWT signing key was rotated on 2026-12-15 to a new ES256 key (`e056d51c-8b62-4fe5-ace1-c9b8d896383c`). The old ES256 key (`3dd8f8cf-96ae-47b2-91b4-ad90c15996da`) and the imported legacy HS256 key (`0a2bbaee-0c19-42d5-9813-e2ed1bdac0c1`) are `previously_used`, not revoked. Supabase still accepts tokens signed with them. The rotation is not complete until both old keys are revoked in **Project Settings → JWT Keys**. After revocation, check that `/auth/v1/.well-known/jwks.json` lists only the new ES256 key.
- Publishable and secret API keys do not depend on the JWT signing key. After the rotations, the project reported `ACTIVE_HEALTHY`. The publishable key still gave `401` (`permission denied for table`) for table reads, `{"ok": false, "error": "invalid"}` for a test login and `{"ok": false, "error": "not_authorised"}` for a test heartbeat. Live counts stayed at 28 licences, 28 sessions, 0 blacklist rows, 1 setting and 1 login attempt.

No `service_role` key, secret key or legacy table secret is stored in this repository's tracked files or Git history.

## 1. Verify the lock

Run these read-only queries in the SQL Editor:

```sql
select tablename, rowsecurity
from pg_tables
where schemaname = 'public'
  and tablename in ('licenses', 'active_sessions', 'hwid_blacklist', 'app_settings')
order by tablename;

select has_table_privilege('anon', 'public.licenses', 'SELECT') as anon_licenses,
       has_table_privilege('anon', 'public.active_sessions', 'SELECT') as anon_sessions,
       has_table_privilege('anon', 'public.hwid_blacklist', 'SELECT') as anon_blacklist,
       has_table_privilege('anon', 'public.app_settings', 'SELECT') as anon_settings;

select has_function_privilege('anon', 'public.login_licence(text,text,text,text[])', 'EXECUTE') as anon_login,
       has_function_privilege('anon', 'public.update_licence_heartbeat(text,text,text,text)', 'EXECUTE') as anon_heartbeat;

select 'licences' as snap, count(*) as n from private.licences_snapshot_20261215
union all select 'sessions', count(*) from private.active_sessions_snapshot_20261215
union all select 'blacklist', count(*) from private.hwid_blacklist_snapshot_20261215
union all select 'settings', count(*) from private.app_settings_snapshot_20261215;
```

Expected: four rows with `rowsecurity = true`; all four `anon_*` table checks `false`; both function checks `true`; snapshot counts 28, 28, 0, 1.

Then with the publishable key from `ge_secrets.json`:

- `GET /rest/v1/licenses?select=*` must return `401` or `403`, not rows.
- `POST /rest/v1/rpc/login_licence` with wrong test values must return `{"ok": false, "error": "invalid"}`.

## 2. Release and key rules

- Put only `SUPABASE_URL` and the publishable key (`sb_publishable_...`) in `ge_secrets.json` and in the GitHub Actions secret `GE_SECRETS_JSON`.
- Never put a `service_role` JWT or an `sb_secret_...` key in `ge_secrets.json`, a GitHub Actions artifact, a Gist or a launcher script. Client 3.5.8 refuses to start if it finds one, or a URL that is not `https://`.
- To rotate the publishable key again: create or roll the key in **Project Settings → API Keys**, update `GE_SECRETS_JSON`, publish a new client build with the new key, then disable the old key. Old clients break when the old key is disabled, so always ship the new build first.
- To rotate the JWT signing key again: in **Project Settings → JWT Keys**, create a standby ES256 key, rotate to it, check live sign-in and heartbeats, then revoke the old key. The publishable and secret keys keep working during this rotation.
- Do not commit `ge_secrets.json` or any database password. Never store the database password in this repository or a client.
- Run the verification queries after every database migration.
- `app_settings` is no longer readable or writable by the public role. Current clients read updates from the release manifest.

## 3. Snapshots and rollback

The snapshots in `private` hold the pre-migration tables, including the old `app_password` column and plain-text values. Only the `postgres` owner can read them; `anon`, `authenticated` and `service_role` have no access. To inspect one, use the SQL Editor as the project owner.

Drop the snapshots by **2027-01-15** if no rollback is needed (30 days after the migration):

```sql
drop table if exists private.licences_snapshot_20261215;
drop table if exists private.active_sessions_snapshot_20261215;
drop table if exists private.hwid_blacklist_snapshot_20261215;
drop table if exists private.app_settings_snapshot_20261215;
```
