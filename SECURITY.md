# OrbitAutoPilot security runbook

## Current status

- The live licence tables are in the legacy Supabase project `tyuwurkhqlyjsirrmucw`.
- The connected Supabase account cannot open this project: the API returns `403 Forbidden`.
- The lock-down SQL is ready at `supabase/migrations/20261215120000_lock_legacy_licences.sql`, but it has **not** been applied to the live project.
- No customer rows were changed, and no credential was rotated during this work.
- No `service_role` key or legacy table secret is stored in this repository's tracked files or Git history.

## 1. Give the app owner access

Use one of these routes:

1. **Add the connected account to the project team.** Sign in to the Supabase dashboard as the project owner, open the organization that owns `tyuwurkhqlyjsirrmucw`, then go to **Organization Settings → Members → Invite member**. Add the account used for this workspace as **Owner** or **Developer**.
2. **Or transfer the project.** In the project, open **Project Settings → General → Transfer project** and move it to the connected organization.
3. **Or run the SQL yourself.** Open the project → **SQL Editor** → **New query**, paste the full contents of `supabase/migrations/20261215120000_lock_legacy_licences.sql`, and click **Run**. This needs the project owner or a database admin.

Before running the SQL, take a backup:

- **Project Settings → Database → Backups → Create backup** (if your plan includes backups).
- The SQL also copies all three tables into the private `licence_security_backup` schema before changing rows.

> The SQL drops direct login for old clients. Publish client 3.5.7 first, then apply the SQL. Client 3.5.7 uses the server function and keeps a temporary fallback for databases where the SQL has not run yet.

## 2. Apply the database lock

Run `supabase/migrations/20261215120000_lock_legacy_licences.sql` in the SQL Editor, or from `psql` with a database admin connection.

What it does:

- Copies `licenses`, `active_sessions` and `hwid_blacklist` into `licence_security_backup`.
- Checks that row counts match before continuing.
- Replaces plain-text `app_password` with a bcrypt hash and drops the plain column.
- Adds login throttling.
- Creates `public.login_licence(...)` and `public.update_licence_heartbeat(...)` as `security definer` functions.
- Revokes direct table access from `anon`, `authenticated` and `PUBLIC`.
- Enables row-level security on all three tables.
- Keeps only the two RPC functions executable by `anon`.

Verify after running:

```sql
select tablename, rowsecurity
from pg_tables
where schemaname = 'public'
  and tablename in ('licenses', 'active_sessions', 'hwid_blacklist');

select has_table_privilege('anon', 'public.licenses', 'SELECT') as anon_can_read;
select has_table_privilege('anon', 'public.hwid_blacklist', 'SELECT') as anon_can_read_blacklist;
select has_function_privilege(
  'anon',
  'public.login_licence(text,text,text,text[])',
  'EXECUTE'
) as anon_can_login;
```

Expected: three rows with `rowsecurity = true`, both `anon_can_read*` values `false`, and `anon_can_login = true`.

Then test with the publishable key:

- `POST /rest/v1/licenses?select=*` must return `401` or `403`, not rows.
- Sign in from client 3.5.7 must return a valid session.

## 3. Rotate exposed credentials

Rotation needs project access and must be coordinated with a client build. Do **not** rotate only the key in the dashboard and leave 3.5.7 users on the old key.

1. **Close the direct-table exposure first.** Apply the SQL from section 2. This stops the leaked publishable/anon key from reading licence rows even before the key is replaced.
2. **Rotate the legacy anon/publishable key.** In the project: **Project Settings → API Keys → Legacy API keys → Roll key** (or disable the legacy keys after moving to the new publishable key format).
3. **Put the new publishable key in the build secret.** Update `ge_secrets.json` locally and the GitHub Actions secret `GE_SECRETS_JSON` with the new `SUPABASE_URL` and the **publishable/anon** key only.
4. **Build and publish a new client** with that key. This is a new release after 3.5.7 if 3.5.7 has already shipped.
5. **Rotate the database password.** **Project Settings → Database → Reset database password**. Store it only in the password manager; it is never needed in the desktop client.
6. **Rotate the JWT secret** if it was exposed. **Project Settings → API → JWT Settings → Generate a new secret**. This invalidates existing API keys, so do it with step 3–4.
7. **If a `service_role` key was ever exposed**, rotate it immediately and check database logs for unexpected writes. That key bypasses RLS and must never be in a desktop app, a Gist, a build artifact, or Git.

Client 3.5.7 refuses to start if `ge_secrets.json` contains a `service_role` or `sb_secret_` key, or a URL that is not `https://`.

## 4. Keep it locked

- Do not place `service_role` keys in `ge_secrets.json`, GitHub Actions artifacts, Gists or launcher scripts.
- Keep `ge_secrets.json` out of Git and out of release assets that are meant to be public.
- Run the verification queries after every database migration.
- Old 3.5.6 and earlier clients cannot use the licence after the lock. Users must install 3.5.7 or newer.
