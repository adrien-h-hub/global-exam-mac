# Release contract

The updater (`client/launcher.py`) and the release workflow
(`.github/workflows/build-releases.yml`) share one small, stable contract.

## Release manifest

`manifest.json` is published with every release (GitHub release asset):

```json
{
  "version": "3.7.34",
  "macos_url": "https://github.com/<owner>/<repo>/releases/download/v3.7.34/Global-Exam-Bot-3.7.34-macOS.dmg",
  "sha256": "<64 hex characters>",
  "min_macos": "11.0",
  "windows_url": "https://github.com/<owner>/<repo>/releases/download/v3.7.34/Global-Exam-Bot-3.7.34-windows-x64.zip",
  "windows_sha256": "<64 hex characters>",
  "min_windows": "10",
  "signed": false,
  "notarized": false,
  "notes": "optional, free text",
  "beta": {
    "version": "3.7.34-beta.1",
    "macos_url": "https://github.com/<owner>/<repo>/releases/download/v3.7.34-beta.1/Global-Exam-Bot-3.7.34-beta.1-macOS.dmg",
    "sha256": "<64 hex characters>",
    "notes": "optional beta notes"
  }
}
```

Rules:

- `version` matches `client/VERSION` of the built commit.
- `macos_url` is the macOS artifact URL (a `.dmg`, or a `.zip` for older
  clients). It must be `https://`.
- `windows_url` is the Windows artifact URL (a `.zip` containing
  `Global Exam Bot.exe`). It must be `https://`. A release needs at least one of
  `macos_url` or `windows_url`.
- `sha256` is the digest of the macOS artifact. `windows_sha256` is the digest of
  the Windows artifact; if it is absent the shared `sha256` is used. The updater
  refuses to install anything whose digest does not match, and refuses a manifest
  without a well-formed digest for the selected platform.
- The updater never installs a version that is not newer than `client/VERSION`
  unless `--force` is passed.
- `beta` is optional and uses the same three required fields. The Beta update
  channel selects it; Stable and an unknown channel use the top-level release.
  A Beta channel with no `beta` entry falls back to Stable.
- `signed` and `notarized` describe the published artifact. They are informational:
  the updater still relies on HTTPS and SHA-256, and Setup Check shows the local
  signature state.

The default manifest location is
`https://github.com/adrien-h-hub/global-exam-mac/releases/latest/download/manifest.json`.
It can be overridden with `ORBIT_MANIFEST_URL`, `--manifest <url>`, or
**Preferences → Update source**. Windows also reads
`ORBIT_WINDOWS_MANIFEST_URL`, so a Gist manifest can serve Windows users while
macOS keeps the release manifest.

## Artifacts

| File | Purpose |
| --- | --- |
| `Global-Exam-Bot-<version>-macOS.dmg` | Primary macOS download (`macos_url`) |
| `Global-Exam-Bot-<version>-macOS.zip` | Fallback archive for older clients |
| `Global-Exam-Bot-<version>-windows-x64.zip` | Windows download (`windows_url`) |
| `manifest.json` | Version, both artifact URLs and their SHA-256 digests |

`Global Exam Bot.app` inside the DMG is a `universal2` bundle (arm64 + x86_64),
built from the two per-architecture PyInstaller bundles and merged with `lipo`.

## Update flow

After sign-in, the dashboard runs a quiet update check at startup. When a newer
release is published on GitHub, it starts this flow without a dialog. It shows
the progress in the dashboard and restarts when no batch is running. If a batch
starts during the download, the restart waits until the batch ends. The
**Updates** button runs the same flow after a confirmation dialog.

The release job runs for a matching `v<version>` tag. It also runs for a push to
`main`: if `client/VERSION` has no release yet, the workflow creates the tag and
release from that commit and uploads the artifacts; if the release already
exists, it publishes nothing and leaves the current assets in place.

1. Fetch and validate the manifest.
2. Select the channel release (Stable or Beta).
3. Download `macos_url` to a temporary directory.
4. Compare `sha256`; abort on mismatch.
5. Extract (`.dmg` via `hdiutil`, `.zip` via `ditto`) into the temporary directory.
6. Write `/tmp/orbit-update-*/apply-update.sh` and launch it detached. The helper
   waits for the current process to exit, stages the new bundle, uses a
   temporary `<app>.previous` backup only to restore a failed swap, `ditto`s the
   new bundle into place, clears `com.apple.quarantine`, removes old
   `OrbitAutoPilot.app`/duplicate bundles, `.previous` backups and staging
   folders, relaunches the app and removes the temporary directory. It then
   checks that the new app process stays running; if it exits during startup,
   the previous bundle is restored and reopened and the result marker records
   the failure.

On Windows the flow is the same until staging: the ZIP is extracted with
`zipfile`, then a detached PowerShell helper (`apply-update.ps1`) waits for the
parent PID, waits for the one-file bootloader to release the exe file, replaces
`%LOCALAPPDATA%\Global Exam Bot\Global Exam Bot.exe`, uses a temporary
`.previous` copy only for a failed swap, removes old exe files, `.version`
files, `.previous` copies, archives and old `OrbitAutoPilot`/`Global Exam Bot`
program folders (under `%LOCALAPPDATA%` and `%LOCALAPPDATA%\Programs`), starts the
new exe and removes the temporary directory. Unknown user data files stay.

On Windows, a manually extracted exe that is launched while an older install
exists copies itself into `%LOCALAPPDATA%\Global Exam Bot\Global Exam Bot.exe`,
then a hidden helper waits for it to exit, removes the extracted copy and old
program folders, and starts the canonical exe. On macOS, an app bundle started
outside `/Applications` and `~/Applications` (DMG, Downloads, Desktop or a
translocated path) copies itself into `/Applications`, or `~/Applications` when
that folder is not writable, replaces the older bundle there, removes legacy
bundles, duplicate copies, `.previous` backups and staging folders, clears the
quarantine flag and starts the installed copy. The macOS app performs the same
cleanup at startup when it already runs from a permanent Applications folder.

Because the helper runs detached, an update can replace an app bundle that lives
in `/Applications` (or the per-user `~/Applications` fallback), or a Windows exe
that is still running, after the process exits.

## Replacement and rollback

Old program files are removed after every successful update or install on
Windows and macOS; user data (settings, history, licence session, logs) is not
touched. A temporary `.previous` copy exists only while a swap is in progress
and is restored if the swap fails. The rollback helper and dashboard menu item
remain available when a `.previous` copy exists (for example after a failed
swap); they need no network and no manifest.

## Release verification

Four layers check a build, from cheapest to most realistic:

| Command | What it proves |
| --- | --- |
| `python -m pytest client/tests -q` | Unit tests plus `client/tests/test_macos_e2e_simulation.py`, which runs the real client code against executable `ioreg`/`security`/`hdiutil`/`ditto` shims, a TLS manifest server and a full update cycle. Windows-specific branches are covered by platform-parameterized tests. |
| `<app>/Contents/MacOS/Global Exam Bot --self-test` (macOS) or `dist\Global Exam Bot.exe --self-test` (Windows) | The bundle imports its dependencies and can read its bundled secrets. |
| `python scripts/verify_windows_helper.py` (Windows) | Locks a temporary exe, runs the generated PowerShell helper, and checks the swap plus rollback on a real Windows file system. |
| `<app>/Contents/MacOS/Global Exam Bot --smoke-test [--smoke-report <path>]` | Real machine checks: platform UUID, Keychain session round trip, Chromium cache, Tk, `Info.plist` version and icon, updater contract. Exits non-zero when a check fails. |

The workflow's `windows` job builds the one-file exe, runs `--self-test` and
`--diagnostics`, exercises the update helper, and uploads
`Global-Exam-Bot-<version>-windows-x64.zip`. The universal job adds its digest to
`manifest.json`, and the release job publishes the ZIP with the DMG. If the
`WINDOWS_GIST_ID` and `WINDOWS_GIST_TOKEN` secrets exist, the release job also
refreshes the Gist manifest that Windows users can select in Preferences.

The workflow's `Live DMG smoke test` job mounts the published DMG on both a
`macos-26` (arm64) and a `macos-15-intel` (x86_64) runner, installs it into a
temporary Applications folder, runs
`scripts/verify_bundle.sh` (universal slices, Retina flag, minimum macOS, version,
icon, signature when present), launches `--smoke-test`, and finally runs
`scripts/dmg_smoke_test.py`, which stages the real DMG and lets the generated
`apply-update.sh` replace a throwaway installed bundle.

The same job exercises the support bundle on real macOS: `--diagnostics` prints
a redacted JSON snapshot and `--export-support-bundle <dir>` writes
`OrbitAutoPilot-support-<timestamp>.zip` (diagnostics plus the rotating log).
The archive never contains the full hardware fingerprint, a licence key or a
session token, and is uploaded as the `macos-support-bundle` artifact.

## Diagnostic commands

| Command | Purpose |
| --- | --- |
| `<app> --diagnostics` | Redacted JSON snapshot (version, architecture, OS, data paths, browser/Keychain probes). |
| `<app> --export-support-bundle [dir]` | Zip with `diagnostics.json`, `diagnostics.txt` and the log tail. Defaults to Desktop/Downloads. |
| `<app> --check-update` | Query the channel manifest and print the newer release, or the up-to-date message. |
| `<app> --health-check` | JSON setup report (browser, driver, Keychain, disk, signature). Exits 1 when a check fails. |

The CI `tests` job also runs `ruff check client scripts main.py --select E9,F`,
`bash -n` over every release script and a `yaml.safe_load` validation of this
workflow, so a broken shell script or workflow never reaches a release tag.

## Signing and notarization

When the five `APPLE_*` secrets are configured (see the workflow), the universal
bundle is signed inside-out with the hardened runtime, packaged into a DMG, notarized
with `xcrun notarytool` and stapled. The generated manifest reports
`"signed": true` and `"notarized": true`. Without those secrets the workflow still
publishes unsigned artifacts with both flags false, and Setup Check shows the local
signature state (Developer ID, ad-hoc or unsigned). The Windows exe is unsigned
and has no Authenticode signature unless the maintainer adds a signing step; the
manifest flags currently describe the macOS artifact only.
