# Release contract

The updater (`client/launcher.py`) and the release workflow
(`.github/workflows/build-releases.yml`) share one small, stable contract.

## Release manifest

`manifest.json` is published with every release (GitHub release asset):

```json
{
  "version": "3.4.8",
  "macos_url": "https://github.com/<owner>/<repo>/releases/download/v3.4.8/OrbitAutoPilot-3.4.8-universal2.dmg",
  "sha256": "<64 hex characters>",
  "min_macos": "11.0",
  "notes": "optional, free text"
}
```

Rules:

- `version` matches `client/VERSION` of the built commit.
- `macos_url` is the **single** macOS artifact URL (a `.dmg`, or a `.zip` for older
  clients). It must be `https://`.
- `sha256` is the digest of exactly that artifact. The updater refuses to install
  anything whose digest does not match, and refuses a manifest without a
  well-formed digest.
- The updater never installs a version that is not newer than `client/VERSION`
  unless `--force` is passed.

The default manifest location is
`https://github.com/adrien-h-hub/global-exam-mac/releases/latest/download/manifest.json`
and can be overridden with `ORBIT_MANIFEST_URL` or `--manifest <url>`.

## Artifacts

| File | Purpose |
| --- | --- |
| `OrbitAutoPilot-<version>-universal2.dmg` | Primary macOS download (`macos_url`) |
| `OrbitAutoPilot-<version>-universal2.zip` | Fallback archive for older clients |
| `manifest.json` | Version, `macos_url`, `sha256` |

`OrbitAutoPilot.app` inside the DMG is a `universal2` bundle (arm64 + x86_64),
built from the two per-architecture PyInstaller bundles and merged with `lipo`.

## Update flow

1. Fetch and validate the manifest.
2. Download `macos_url` to a temporary directory.
3. Compare `sha256`; abort on mismatch.
4. Extract (`.dmg` via `hdiutil`, `.zip` via `ditto`) into the temporary directory.
5. Write `/tmp/orbit-update-*/apply-update.sh` and launch it detached. The helper
   waits for the current process to exit, `ditto`s the new bundle over the
   installed one, clears `com.apple.quarantine`, relaunches the app and removes
   the temporary directory.

Because the helper runs detached, an update can replace an app bundle that lives
in `/Applications` (or the per-user `~/Applications` fallback) while it is still
running.

## Release verification

Three layers check a build, from cheapest to most realistic:

| Command | What it proves |
| --- | --- |
| `python -m pytest client/tests -q` | Unit tests plus `client/tests/test_macos_e2e_simulation.py`, which runs the real client code against executable `ioreg`/`security`/`hdiutil`/`ditto` shims, a TLS manifest server and a full update cycle. |
| `<app>/Contents/MacOS/OrbitAutoPilot --self-test` | The bundle imports its dependencies and can read its bundled secrets. |
| `<app>/Contents/MacOS/OrbitAutoPilot --smoke-test [--smoke-report <path>]` | Real machine checks: platform UUID, Keychain session round trip, Chromium cache, Tk, `Info.plist` version and icon, updater contract. Exits non-zero when a check fails. |

The workflow's `Live DMG smoke test` job mounts the published DMG on both a
`macos-15` (arm64) and a `macos-15-intel` (x86_64) runner, installs it into a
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
| `<app> --diagnostics` | Redacted JSON snapshot (version, architecture, macOS, data paths, browser/Keychain probes). |
| `<app> --export-support-bundle [dir]` | Zip with `diagnostics.json`, `diagnostics.txt` and the log tail. Defaults to Desktop/Downloads. |
| `<app> --check-update` | Query the manifest and print the newer release, or `À jour`. |

The CI `tests` job also runs `ruff check client scripts main.py --select E9,F`,
`bash -n` over every release script and a `yaml.safe_load` validation of this
workflow, so a broken shell script or workflow never reaches a release tag.

## Signing and notarization

When the five `APPLE_*` secrets are configured (see the workflow), the universal
bundle is signed inside-out with the hardened runtime, packaged into a DMG, notarized
with `xcrun notarytool` and stapled. Without those secrets the workflow still
publishes unsigned artifacts, and the manifest is unchanged.
