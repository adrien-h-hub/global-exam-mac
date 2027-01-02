<p align="center">
  <img src="assets/icon_1024.png" width="112" alt="OrbitAutoPilot icon">
</p>

<h1 align="center">OrbitAutoPilot</h1>

<p align="center">
  <strong>A native desktop dashboard for your GlobalExam activity queue.</strong><br>
  Start, pause and resume a batch while a local Chromium browser does the work.
</p>

<p align="center">
  <a href="README.fr.md">Lire en français</a> ·
  <a href="LAUNCHER_README.md">Launcher</a> ·
  <a href="SECURITY.md">Security</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#troubleshooting">Troubleshooting</a> ·
  <a href="https://github.com/adrien-h-hub/global-exam-mac/releases/latest">Download</a>
</p>

> **Version 3.7.42** · macOS 11 Big Sur or newer (Universal2) · Windows 10/11 (x64) · [Release notes](RELEASE_NOTES.md)

> OrbitAutoPilot is an independent utility. It is not affiliated with GlobalExam. Use it only with an account and licence you are allowed to use.

This guide is interactive: open the collapsible blocks, follow the decision tree, and use the copy button on each command block.

---

## Contents

- [Quick start](#quick-start)
- [English summary of the app guide](#app-guide-summary)
- [What you need](#what-you-need)
- [Installation](#installation)
- [First run](#first-run)
- [Daily use](#daily-use)
- [Updates](#updates)
- [Troubleshooting](#troubleshooting)
- [Data and privacy](#data-and-privacy)
- [Uninstall](#uninstall)
- [Run from source](#run-from-source)
- [Build and test](#build-and-test)
- [Project map](#project-map)
- [Branch workflow](#branch-workflow)
- [FAQ](#faq)

---

<a id="quick-start"></a>
## Quick start

1. Open the [latest release](https://github.com/adrien-h-hub/global-exam-mac/releases/latest) and download `Global-Exam-Bot-3.7.42-macOS.dmg` (macOS) or `Global-Exam-Bot-3.7.42-windows-x64.zip` (Windows).
2. macOS: open the DMG and drag **Global Exam Bot** to **Applications**.
   Windows: unzip the file in a folder you can write to, then run `Global Exam Bot.exe`.
3. Open the app. If macOS blocks it, right-click the app and choose **Open**. If Windows SmartScreen appears, click **More info** then **Run anyway**.
4. Sign in with your app username, app password and licence key.
5. In the browser window, log in to GlobalExam manually and open your first activity.
6. Click **Start batch** in the dashboard.

That is the full happy path. The sections below explain each step, the safety checks and the recovery options.

<p align="right"><a href="#contents">Back to contents</a></p>

---

<a id="app-guide-summary"></a>
## English summary of the app guide

- **Login:** enter your app username, app password and licence key. The licence allows 3 computers by default; the owner can set 1 to 5.
- **Create account:** click **Create account** on the login screen, fill the form and send the request. Wait for **Request sent, waiting for approval.** The owner accepts or refuses. After approval, sign in with your username, password and licence key. A refused request keeps its reason.
- **New computer:** after login, the app shows a machine code and asks for an approval code. Send the code to the owner. The owner creates a one-time code that expires after 24 hours with `python scripts/licence_admin.py create-device-code --license-key <key> --hwid <machine code>`. Enter it in **Approval code**, then click **Activate this computer**.
- **My devices:** open **My devices** in the menu. It shows the computers on the licence, the slots used and the last seen time. Click **Remove** to free a slot. You cannot remove the computer you are using. Two computers can run at the same time.
- **Check before a batch:** before each batch, the app checks the licence, the browser and the GlobalExam page. If a check fails, the batch does not start. Fix the problem and click **Retry checks**.
- **Offline licence:** without internet, the app accepts a licence checked less than 12 hours ago. The check shows **OFFLINE**. After 12 hours, connect to the internet and retry.
- **Update popup:** after sign-in, the app checks for a new version. Click **Update now**, or **Later** to close the popup for this launch only. The popup shows again at each launch until the update is installed. The app downloads, verifies, replaces the installed file and restarts. After restart it shows the version it runs. If the replacement fails, it shows a warning and a download link. **Updates** in the toolbar checks again.
- **Owner panel:** the **Owner panel** menu appears only for the licence marked as owner in the database. **Account requests** accepts or refuses requests. **Accounts and licences** blocks, unblocks, extends, changes the plan or sets device slots (1 to 5). Each action asks for confirmation and shows the server answer. Lists refresh every minute. The owner needs `owner_key.json` in the app data folder with `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY`, or the same environment variables. Without the key, the panel stays read-only and shows the file to create.

<p align="right"><a href="#contents">Back to contents</a></p>

---

<a id="whats-new"></a>
### What is new in 3.5

| Feature | What it does |
| --- | --- |
| **Setup Check** | Checks the browser engine, Playwright driver, data folder, Keychain, disk space and app signature. Repair buttons install Chromium, clear stale browser locks and open the data folder. |
| **English / French UI** | Every screen, status line, dialog and menu follows the system language or your choice. Switch with EN/FR in the header, or in **Preferences**. |
| **Batch history** | The last 100 finished or stopped batches are saved. Open **History** to review them and export a CSV file. |
| **Presets** | **Quick 5**, **Focus 10** and **Marathon 25** set the activity count, minutes and accuracy in one click. |
| **Exact-slide resume** | The saved batch now includes the last question and part, so a relaunch can fast-forward to the right slide. |
| **Selector health** | The engine checks the GlobalExam page anchors and writes the result to the log and the support bundle. |
| **Automatic updates and cleanup** | After sign-in the app installs a newer GitHub release by itself and restarts when no batch is running. Choose Stable or Beta in **Preferences**. The old app bundle, old Windows exe files, `.previous` backups and staging folders are removed after the new version replaces them; user data stays. |
| **Notifications** | Optional desktop notifications for a finished batch, a stopped engine and a ready update. macOS uses `osascript`; Windows uses a native toast. |
| **Accessibility** | Controls have descriptive labels and keyboard focus, including the icon buttons; ⌘R starts or resumes, and ⇧⌘P pauses. **Reduce motion** turns off the progress animation. |

Installation is unchanged: DMG to Applications, sign in, log in to GlobalExam manually, then **Start batch**.

<p align="right"><a href="#contents">Back to contents</a></p>

---

<a id="what-you-need"></a>
## What you need

| Item | Details |
| --- | --- |
| Computer | macOS 11 Big Sur or newer (Apple silicon or Intel), or Windows 10/11 x64. |
| Network | Needed for licence checks, GlobalExam and update checks. |
| Account | The app username, app password and licence key provided by the app owner. |
| GlobalExam | Your own GlobalExam account. The app does not log in to GlobalExam for you. |
| Browser | Google Chrome is recommended. Microsoft Edge and Brave Browser also work. The app can install Chromium if no supported browser is present. |
| Disk | About 500 MB free for the app, browser profile and temporary update files. |
| Power | Keep the computer awake while a batch runs. Sleep stops the browser. |

macOS 10.15 Catalina and older cannot run the automated Chromium browser. The installer checks the version before it downloads anything and shows a clear message. Use a Mac with macOS 11 Big Sur or newer. The browser engine is pinned to the last Playwright release that supports Big Sur.

macOS uses Keychain plus an encrypted session file. Windows uses the encrypted session file in `%APPDATA%\OrbitAutoPilot`.

<p align="right"><a href="#contents">Back to contents</a></p>

---

<a id="installation"></a>
## Installation

**Windows 10/11?** Go directly to [Windows installation](#windows-installation). The steps below are for macOS.

### Step 1 — Download the verified release

Open the [latest release](https://github.com/adrien-h-hub/global-exam-mac/releases/latest).

Download these two files:

| File | Why |
| --- | --- |
| `Global-Exam-Bot-3.7.42-macOS.dmg` | The application. One DMG runs on Apple silicon and Intel. |
| `manifest.json` | The version, download URL and SHA-256 digest used by the updater and by the optional check below. |

The direct download link is:

```text
https://github.com/adrien-h-hub/global-exam-mac/releases/download/v3.7.42/Global-Exam-Bot-3.7.42-macOS.dmg
```

<details>
<summary><strong>Optional: verify the DMG before you open it</strong></summary>

Run these commands in Terminal from the folder that contains both downloaded files:

```bash
cd ~/Downloads
python3 - <<'PY'
import hashlib
import json
import pathlib

manifest = json.loads(pathlib.Path("manifest.json").read_text(encoding="utf-8"))
dmg = pathlib.Path(f"Global-Exam-Bot-{manifest['version']}-macOS.dmg")
digest = hashlib.sha256()
with dmg.open("rb") as handle:
    for chunk in iter(lambda: handle.read(1 << 20), b""):
        digest.update(chunk)

actual = digest.hexdigest()
print("expected:", manifest["sha256"])
print("actual:  ", actual)
print("OK" if actual == manifest["sha256"] else "MISMATCH")
PY
```

If the result is `MISMATCH`, delete the DMG and download it again. Do not open it.

</details>

### Step 2 — Install the application

```bash
open ~/Downloads/Global-Exam-Bot-3.7.42-macOS.dmg
```

Drag **Global Exam Bot** onto the **Applications** shortcut in the DMG window.

You can also copy it with Finder. Do not run the app from the DMG. Updates replace the installed copy in `/Applications` or, when that folder is not writable, in `~/Applications`.

### Step 3 — First launch

The public build is not signed with an Apple Developer ID unless the maintainer configured the five `APPLE_*` secrets. macOS may show one of these messages:

- “Apple could not verify Global Exam Bot is free of malware.”
- “Global Exam Bot cannot be opened because the developer cannot be verified.”

Use this sequence:

1. Open **Applications** in Finder.
2. Right-click **Global Exam Bot** and choose **Open**.
3. Click **Open** again in the dialog.

If macOS still blocks it, open **System Settings → Privacy & Security**, scroll to the security message for Global Exam Bot and click **Open Anyway**.

Do not disable Gatekeeper for the whole Mac. Do not use a downloaded copy from an unknown mirror. Verify the SHA-256 digest above if you are not sure.

<details>
<summary><strong>Why is the app unsigned?</strong></summary>

Signing and notarization need an Apple Developer certificate, an Apple ID, an app-specific password and a team ID. The release workflow uses them only when all five secrets are present. Without them, the DMG is published unsigned so the release can still be tested and installed.

The workflow still performs these checks on both architectures:

- the universal2 bundle contains arm64 and x86_64 slices;
- `Info.plist`, icon and minimum macOS version are present;
- the Keychain and encrypted session fallback work;
- the real DMG mounts, installs and passes `--smoke-test`;
- the updater replaces a staged installed bundle.

See [CONTRACTS.md](CONTRACTS.md) and [.github/workflows/build-releases.yml](.github/workflows/build-releases.yml).

</details>

### Windows installation

1. Download `Global-Exam-Bot-3.7.42-windows-x64.zip` from the release page.
2. Right-click the ZIP and choose **Extract All**. Do not run the exe from inside the ZIP.
3. Keep the extracted `Global Exam Bot.exe` in a folder you can write to, for example `%LOCALAPPDATA%\Global Exam Bot`. Do not put it in `Program Files`; the updater must replace the exe.
4. Run `Global Exam Bot.exe`. If SmartScreen appears, click **More info** then **Run anyway**. If an older copy is installed, the app moves this build into `%LOCALAPPDATA%\Global Exam Bot`, removes the old copy and old program folders, then restarts the new exe.
5. The installer and the updater create the Start Menu shortcut **Global Exam Bot** and the **Installed apps** entry, so Windows Search finds the app when you type "Global Exam".
6. Sign in, log in to GlobalExam manually, then click **Start batch**.

The Windows build is unsigned. The updater replaces the installed exe and removes old exe files, `.version` files, `.previous` copies and old program folders; settings, history, licence session and logs are kept.

### Step 4 — Keep the app up to date

After you sign in, the app checks the newest GitHub release on its own. When a newer version exists, a popup offers **Update now** or **Later** (closes it for this launch only; it shows again at each launch until the update is installed). The app downloads the update over HTTPS, checks the SHA-256 digest, replaces the installed file and restarts. If a batch is running, the restart waits until the batch ends. After restart, the app shows the version it runs. If the replacement fails, it shows a warning and a download link. Click **Updates** in the toolbar to check again. On Windows, the helper waits for the one-file exe and its bootloader to release the file, replaces the exe in `%LOCALAPPDATA%\Global Exam Bot`, removes old copies and legacy folders, and starts the new exe. On macOS, the helper replaces the bundle in `/Applications` or `~/Applications`, removes old bundles, `.previous` backups and staging folders, clears the quarantine flag and reopens the app. If the new app exits during startup, the helper puts the previous version back and reopens it. When you open the app from the DMG, Downloads or the Desktop, it copies itself into `/Applications` (or `~/Applications`), removes the old copy and restarts from that folder, like the Windows build.

You can also run the check without opening the window:

```bash
/Applications/Global Exam Bot.app/Contents/MacOS/Global Exam Bot --check-update
```

On Windows:

```bat
Global Exam Bot.exe --check-update
```

<p align="right"><a href="#contents">Back to contents</a></p>

---

<a id="first-run"></a>
## First run

### 1. Sign in to the app

Enter the three values from your app owner:

| Field | Meaning |
| --- | --- |
| Username | Your app account name. This is not your GlobalExam email. |
| Password | Your app account password. |
| Licence key | Your licence key. It allows 3 computers by default (1 to 5 set by the owner). |

The app verifies the licence with its licence service. On macOS it stores the app username and licence key in the Keychain and keeps an encrypted `session.bin` copy in sync. On Windows it uses the encrypted `session.bin` file. Both stay on this computer. It does not save your app password.

### 2. Wait for the browser

The app opens a separate Chromium browser window with its own profile. The first launch can take longer while the automation driver starts. If no supported browser is installed, Chromium is downloaded once.

The dashboard shows a status such as:

```text
Status: Browser detected: Google Chrome
```

On a French Mac the same line is `État : Navigateur détecté : Google Chrome`. If no supported browser is installed, the app tries to install Chromium. You can also install Google Chrome yourself. The first-run **Setup Check** opens automatically and reports what is missing.

### 3. Log in to GlobalExam manually

In the browser window:

1. Open the GlobalExam login page if it is not already open.
2. Log in with the GlobalExam account shown in the dashboard.
3. Open the first activity you want to process.
4. Close pop-ups, cookie banners and other windows that cover the activity.

The app never asks for your GlobalExam password. The browser keeps the GlobalExam session in its own profile.

### 4. Set the batch

| Control | Range | What it does |
| --- | --- | --- |
| Activities to Complete | 1 to 25 | Number of activities in this batch. |
| Time per Activity | 5 to 60 minutes | Pacing target. The app spreads the work across the activity. |
| Target Accuracy | 75% to 95% | The app intentionally misses some slides to stay near this target. A skipped question counts as a wrong answer, so the app does not miss extra slides on purpose. |
| Auto-Chain Activities | On or off | On: move to the next activity automatically. Off: pause after each result. |

The estimated time is an estimate, not a deadline. The real time depends on the activity and the browser.

### 5. Start the batch

Click **Start batch**.

The first activity must be open before you start. The dashboard then shows the current slide, the batch progress and the log.

<p align="right"><a href="#contents">Back to contents</a></p>

---

<a id="daily-use"></a>
## Daily use

| Button or control | Action |
| --- | --- |
| **Start batch** / **Resume batch** | Starts a new batch or resumes the saved batch. |
| **PAUSE** | Stops after the current wait. Progress is saved after every completed activity except the last, when the batch is cleared. |
| **Preset** | Applies **Quick 5**, **Focus 10** or **Marathon 25** to the three sliders and Auto-Chain. |
| **Restart** | Closes and reopens the browser. If the engine loop is alive, a running batch is marked to resume. After a hard stop, click **Resume batch**. |
| **Updates** | Checks for a newer version and opens the update popup. |
| **My devices** | Lists the computers on the licence and lets you remove one. |
| **Owner panel** | Accepts account requests and manages licences. Owner only. |
| **Support** | Writes a redacted ZIP with diagnostics, selector health and the recent log. |
| **Setup** | Opens the setup checklist and its repair actions. |
| **History** | Shows the last batches and exports them as CSV. |
| **⚙ Preferences** | Language, update channel, notifications, reduce motion and data folder. |

Keyboard shortcuts follow macOS: <kbd>⌘</kbd>+<kbd>R</kbd> starts or resumes, <kbd>⇧⌘</kbd>+<kbd>P</kbd> pauses, <kbd>⌘</kbd>+<kbd>Q</kbd> quits, <kbd>⌘</kbd>+<kbd>W</kbd> closes, <kbd>⌘</kbd>+<kbd>M</kbd> minimizes, and the standard edit shortcuts work in text fields.

### Resume after a pause, crash or reconnect

The app saves:

- the target number of activities;
- the completed count;
- the last GlobalExam activity URL;
- the last result URL, so a result page is not counted twice;
- the last question number and part id, for exact-slide resume.

When you open the app again, the dashboard shows `Batch Progress: 3 / 5 (saved)` and the button becomes **Resume batch**. The engine reopens the saved activity and fast-forwards to the saved slide. A manual **Restart** keeps a running batch marked for automatic resume only while the engine loop is alive. If the engine is fully stopped, the app reopens the saved activity and you click **Resume batch**.

If you change **Activities to Complete**, the saved batch is discarded because its target no longer matches. Set the same number to keep the saved batch.

<p align="right"><a href="#contents">Back to contents</a></p>

---

<a id="updates"></a>
## Updates

The app reads this manifest by default:

```text
https://github.com/adrien-h-hub/global-exam-mac/releases/latest/download/manifest.json
```

The manifest contains:

```json
{
  "version": "3.7.42",
  "macos_url": "https://github.com/adrien-h-hub/global-exam-mac/releases/download/v3.7.42/Global-Exam-Bot-3.7.42-macOS.dmg",
  "sha256": "<64 hex characters>",
  "min_macos": "11.0",
  "windows_url": "https://github.com/adrien-h-hub/global-exam-mac/releases/download/v3.7.42/Global-Exam-Bot-3.7.42-windows-x64.zip",
  "windows_sha256": "<64 hex characters>",
  "min_windows": "10",
  "signed": false,
  "notarized": false,
  "notes": "release notes"
}
```

An optional `beta` object with the same fields publishes a prerelease. **Preferences** lets you choose the Stable or Beta channel; Beta falls back to Stable when the manifest has no beta entry.

The updater refuses a manifest without HTTPS, a valid version or a 64-character SHA-256 digest. It downloads the artifact for this platform (DMG on macOS, ZIP on Windows), verifies the digest, extracts it and starts a detached helper. The helper stages and verifies the new copy, replaces the installed bundle, removes old bundles, `.previous` backups and staging folders, clears the quarantine attribute and relaunches it. It then checks that the new app stays running; if it exits during startup, the previous bundle is restored and reopened. A failed swap restores the previous bundle from its temporary backup before removing it. On macOS, an app started outside `/Applications` and `~/Applications` first copies itself into `/Applications` (or `~/Applications`), replaces the old copy there and restarts from that folder.

If the update fails, the installed app stays usable. Read the log or export a support bundle.

### Windows update source (Gist)

Windows users can keep a separate manifest, for example a GitHub Gist. Open **Preferences → Update source**, paste the **raw HTTPS link** to the manifest, and click **Apply**. The app uses that link for update checks and for the update itself. Leave the field empty for the default GitHub release manifest.

The release workflow refreshes that Gist automatically when the `WINDOWS_GIST_ID` and `WINDOWS_GIST_TOKEN` repository secrets are set. Leave them unset to update the Gist yourself.

You can also set it for a source run or a terminal check:

```bash
export ORBIT_WINDOWS_MANIFEST_URL="https://gist.githubusercontent.com/you/abc/raw/manifest.json"
```

A Windows manifest needs `windows_url` and `windows_sha256` (or a shared `sha256`). A macOS-only manifest makes Windows report that no Windows build is available. The optional `min_windows` field (for example `"10"`) makes the updater refuse a build that needs a newer Windows release.

For development, you can override the manifest URL on any platform:

```bash
export ORBIT_MANIFEST_URL="https://example.com/manifest.json"
python main.py --check-update
```

<p align="right"><a href="#contents">Back to contents</a></p>

---

<a id="troubleshooting"></a>
## Troubleshooting

```mermaid
flowchart TD
    A["Open the DMG"] --> B["Drag the app to Applications"]
    B --> C{"Does macOS block the first launch?"}
    C -- "Yes" --> D["Right-click the app, then Open"]
    C -- "No" --> E["Open the app"]
    D --> E
    E --> F["Sign in with the licence"]
    F --> G["The browser opens"]
    G --> H["Log in to GlobalExam manually"]
    H --> I["Open the first activity"]
    I --> J["Click Start batch"]
```

<details>
<summary><strong>Run the Setup Check first</strong></summary>

Open **Setup** in the dashboard, or **OrbitAutoPilot → Run Setup Check…** in the menu. It checks:

- the data folder is writable;
- Google Chrome, Microsoft Edge, Brave or Chromium is available;
- the Playwright driver is present;
- the Keychain is usable;
- at least 0.5 GB of disk is free;
- the app signature state (Developer ID, ad-hoc or unsigned).

Each fixable row has a **Repair** button: install Chromium, clear stale browser locks, or open the data folder. The log records the result. From Terminal, the same report is available as JSON:

```bash
"/Applications/Global Exam Bot.app/Contents/MacOS/Global Exam Bot" --health-check
```

</details>

<details>
<summary><strong>Windows SmartScreen blocks the exe</strong></summary>

1. Confirm that the ZIP came from this repository’s **Releases** page.
2. Click **More info**, then **Run anyway**. The build is unsigned until an Authenticode certificate is configured.
3. Keep the exe in a writable folder. An exe in `Program Files`, on a network share or inside the ZIP cannot update itself.
4. If the app starts but does not update, open **Preferences → Update source** and check the HTTPS link.

</details>

<details>
<summary><strong>macOS says the app cannot be checked or is damaged</strong></summary>

1. Confirm that the DMG came from this repository’s **Releases** page.
2. Verify the SHA-256 digest with the command in [Installation](#installation).
3. Right-click the app in **Applications** and choose **Open**.
4. If needed, use **System Settings → Privacy & Security → Open Anyway**.

Do not disable Gatekeeper globally and do not remove the quarantine attribute by hand. The release is unsigned until the maintainer adds the Apple signing secrets.

</details>

<details>
<summary><strong>The app says ge_secrets.json is missing</strong></summary>

This is normal for a source checkout. The file contains the private licence-service endpoint and is intentionally excluded from Git.

Ask the maintainer for the values and create `ge_secrets.json` in the repository root:

```json
{
  "SUPABASE_URL": "https://your-project.supabase.co",
  "SUPABASE_KEY": "sb_publishable_your-publishable-key"
}
```

Use the project's publishable key (`sb_publishable_...`). Legacy anon keys are disabled. Never use a privileged server key or a secret key here.

Never commit this file. It is already listed in `.gitignore`. The packaged DMG includes its own copy during the build.

</details>

<details>
<summary><strong>No compatible browser was found</strong></summary>

The app supports Google Chrome, Microsoft Edge and Brave Browser. It also tries to install Playwright Chromium when no supported browser is present.

- Install Google Chrome in `/Applications` and click **Restart**.
- Or open **Setup** and click **Install Chromium**.
- For a source run, install the fallback browser:

```bash
python -m playwright install chromium
```

- Then restart the app.

</details>

<details>
<summary><strong>“Connection closed while reading from the driver” or the engine stopped</strong></summary>

This is a Playwright driver disconnect, not a licence failure.

1. Wait a few seconds. The engine retries transient disconnects up to two times.
2. If the status stays red, click **Restart Engine**.
3. The saved batch reopens the last activity and keeps the completed count.
4. If it fails again, click **Support** and send the ZIP to support.

Warnings from a failed browser launch now stay in the log. The log line `[ENGINE] Browser connection lost` means the automatic recovery is working. `[FATAL] Engine stopped` means the retry budget is exhausted or the error was not transient. `[SEL] Page anchor missing` means the GlobalExam page changed; attach that log to the support ZIP.

</details>

<details>
<summary><strong>Start batch says the browser is still launching</strong></summary>

The click is queued. The engine starts the batch when the browser is ready. If the engine is stopped, the app restarts it first. Do not click START many times; one queued start is enough.

</details>

<details>
<summary><strong>The saved batch does not resume</strong></summary>

Check these points:

- **Activities to Complete** must have the same value as the saved batch. Changing it clears the save.
- The saved slide number is kept with the batch. If GlobalExam changed the activity structure, the engine logs `[RESUME] Could not fast-forward` and continues from the current slide.
- The saved batch is cleared after the final activity completes.
- If the app was closed during a result page, the result guard prevents a double count, but the app may reopen the previous activity. Finish that activity or open the next one.
- The saved batch does not store the GlobalExam account. If you switch account or browser profile, check the activity and completed count before you resume.

The state file is `batch.json` in the data folder. Do not edit it by hand.

</details>

<details>
<summary><strong>The login does not stick or the Keychain is locked</strong></summary>

Unlock the login keychain in **Keychain Access** and try again. The app uses the Keychain and also keeps an encrypted `session.bin` copy in sync for a locked Keychain. Both stay on this Mac.

If the app cannot write its data folder, it may use `~/Library/Preferences/OrbitAutoPilot`, `~/.orbitautopilot` or a temporary folder. Check `--diagnostics` for the actual path.

</details>

<details>
<summary><strong>The update check or download fails</strong></summary>

- Confirm that you can open the release page in a browser.
- A proxy, VPN or firewall can block the manifest or the 166 MB DMG.
- The app retries manifest reads and downloads, but a stable network is still required.
- Run the diagnostic check:

```bash
/Applications/Global Exam Bot.app/Contents/MacOS/Global Exam Bot --check-update
```

If the manifest is newer but the download fails, download the DMG from the release page and verify its SHA-256 manually.

</details>

<details>
<summary><strong>The app is slow, or the first launch takes a long time</strong></summary>

- The DMG is about 166 MB and includes the Playwright automation driver, but not a full browser. If no compatible browser is installed, Chromium is downloaded on first use.
- Close other Chromium, Chrome, Edge or Brave windows.
- Keep at least 500 MB free.
- On first launch, macOS verifies the unsigned bundle and the browser creates its profile.
- If the Mac sleeps, the batch stops. Keep it awake and connected to power.

</details>

<details>
<summary><strong>Where are the logs and diagnostics?</strong></summary>

Use the app menu or these commands:

```bash
/Applications/Global Exam Bot.app/Contents/MacOS/Global Exam Bot --version
/Applications/Global Exam Bot.app/Contents/MacOS/Global Exam Bot --diagnostics
/Applications/Global Exam Bot.app/Contents/MacOS/Global Exam Bot --export-support-bundle ~/Desktop
```

For a source run, replace the long path with `python main.py`.

The support ZIP contains `diagnostics.json`, `diagnostics.txt` and the recent log. It redacts the full hardware fingerprint and never contains a licence key or session token. Review it before you send it.

</details>

<p align="right"><a href="#contents">Back to contents</a></p>

---

<a id="data-and-privacy"></a>
## Data and privacy

The app keeps its state on your computer. The usual data folder is:

```text
macOS:   ~/Library/Application Support/OrbitAutoPilot/
Windows: %APPDATA%\OrbitAutoPilot\
```

| File or folder | Content |
| --- | --- |
| `settings.json` | Activities, time, accuracy and Auto-Chain settings. |
| `batch.json` | Saved target, completed count and the last GlobalExam page. |
| `session.bin` | Encrypted app username and licence key; written alongside the Keychain copy. |
| `window.json` | Last window position and size. |
| `bot_browser_profile_mac/` or `bot_browser_profile_win/` | Chromium profile, cookies and cache, including the GlobalExam session. |
| `orbitautopilot.log` | Rotating diagnostic log. Exam content is not written to it. |
| `engine_error.json` | Last unexpected engine failure, for the next support bundle. It does not contain exam content. |

The packaged app writes the log in the data folder. A source run writes it under the temporary folder.

Some installs use `~/Library/Preferences/OrbitAutoPilot`, `~/.orbitautopilot` or a temporary folder when Application Support is not writable. `--diagnostics` prints the real path.

On macOS the app stores the app username and licence key in the Keychain under the service `OrbitAutoPilot` and account `session`, and keeps an encrypted `session.bin` copy in sync. On Windows it uses only the encrypted file. The file is encrypted with a key derived from this computer’s hardware ID.

### Network connections

| Destination | Why |
| --- | --- |
| The licence service (Supabase) | Verifies the licence and sends a heartbeat while the app is signed in. The heartbeat contains the app username, hardware ID and `FARMING`/`IDLE`/`OFFLINE` status. |
| GlobalExam | The browser loads the site and submits activity answers. |
| GitHub Releases | Checks the manifest and downloads updates when you ask. |

The app does not upload your settings, batch state, browser profile or log. A support bundle leaves your computer only when you choose to send it.

<p align="right"><a href="#contents">Back to contents</a></p>

---

<a id="uninstall"></a>
## Uninstall

1. Quit OrbitAutoPilot.
2. macOS: drag `/Applications/Global Exam Bot.app` to the Trash. Windows: open **Settings → Apps → Installed apps**, find **Global Exam Bot** and click **Uninstall** (or run `"%LOCALAPPDATA%\Global Exam Bot\Global Exam Bot.exe" --uninstall`). This removes the Start Menu shortcut, the uninstall entry and the program folder.

The app, settings and saved progress are separate. To remove all local data, run:

```bash
# macOS
rm -rf "$HOME/Library/Application Support/OrbitAutoPilot"
rm -rf "$HOME/Library/Preferences/OrbitAutoPilot"
rm -rf "$HOME/.orbitautopilot"
rm -rf "${TMPDIR:-/tmp}/OrbitAutoPilot"
```

```powershell
# Windows
Remove-Item -Recurse -Force "$env:APPDATA\OrbitAutoPilot"
Remove-Item -Recurse -Force "$env:TEMP\OrbitAutoPilot"
```

> **Warning:** these commands delete saved login data, settings, batch progress and the browser profile. They cannot be undone.

To remove the saved login from the Keychain, open **Keychain Access**, search for `OrbitAutoPilot` and delete the `OrbitAutoPilot` / `session` item.

<p align="right"><a href="#contents">Back to contents</a></p>

---

<a id="run-from-source"></a>
## Run from source

Use this path to inspect the code or work on a fix. The published app is the supported install path for normal users.

### Requirements

- macOS 11 or newer.
- Python 3.11 recommended. The release workflow uses 3.11.
- Xcode Command Line Tools for the macOS tools used by the build and tests.
- Google Chrome, or Playwright Chromium.

```bash
xcode-select --install
python3 --version
python3 -c "import tkinter; print(tkinter.TkVersion)"
```

Use a Python 3.11 that includes Tk. The python.org installer includes Tk. If `python3` is older, use the `python3.11` command from the Python 3.11 installer.

### Set up the environment

```bash
git clone https://github.com/adrien-h-hub/global-exam-mac.git
cd global-exam-mac
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install pytest ruff pyyaml
python -m playwright install chromium
```

### Add the private licence configuration

Create `ge_secrets.json` in the repository root. Ask the maintainer for the endpoint and key. Add the owner's `DISCORD_WEBHOOK_URL` there too for support ticket alerts. Do not commit the file.

```json
{
  "SUPABASE_URL": "https://your-project.supabase.co",
  "SUPABASE_KEY": "sb_publishable_your-publishable-key"
}
```

Use the project's publishable key (`sb_publishable_...`). Legacy anon keys are disabled. Never use a privileged server key or a secret key here.

### Start the app

```bash
python main.py
```

Useful checks:

```bash
python main.py --version
python main.py --diagnostics
python main.py --check-update
python main.py --export-support-bundle ~/Desktop
```

### Run the tests

```bash
python -m pytest client/tests -q
python -m ruff check client scripts main.py --select E9,F --no-cache
for script in scripts/*.sh; do bash -n "$script"; done
```

The test suite includes a macOS end-to-end simulation. It uses executable shims for `ioreg`, `security`, `hdiutil` and `ditto`, a TLS manifest server and a complete update cycle.

<p align="right"><a href="#contents">Back to contents</a></p>

---

<a id="build-and-test"></a>
## Build and test

The macOS build must run on macOS because it uses Tk, Keychain, `lipo`, `hdiutil` and `codesign`. The Windows build must run on Windows because PyInstaller and Authenticode are platform-specific.

### Local app bundle

```bash
python -m pip install "pyinstaller>=6.10,<7"
python -m PyInstaller --noconfirm --clean --windowed \
  --name "Global Exam Bot" \
  --osx-bundle-identifier "com.orbitautopilot.app" \
  --icon "assets/OrbitAutoPilot.icns" \
  --add-data "ge_secrets.json:." \
  --add-data "client/VERSION:client" \
  --add-data "client/assets/fonts:client/assets/fonts" \
  --collect-data playwright \
  --collect-submodules playwright \
  main.py
python scripts/set_bundle_version.py "dist/Global Exam Bot.app" "$(cat client/VERSION)"
"dist/Global Exam Bot.app/Contents/MacOS/Global Exam Bot" --self-test
```

This local bundle has only the architecture of the Mac that built it.

### Local DMG

```bash
scripts/make_dmg.sh \
  "dist/Global Exam Bot.app" \
  "dist/Global-Exam-Bot-$(cat client/VERSION)-$(uname -m).dmg"
```

### Official universal2 release

The GitHub Actions workflow builds arm64 and x86_64 bundles, merges them with `lipo`, creates the DMG, writes `manifest.json`, runs the live DMG smoke test on both runner types and only then publishes the release.

The release job is gated on `smoke`. A broken DMG never becomes the artifact that installed clients download.

```text
.github/workflows/build-releases.yml
```

### Windows build

On Windows, with Python 3.11 and the runtime requirements installed:

```powershell
pip install "pyinstaller>=6.10,<7"
python scripts/build_windows.py
.\dist\Global Exam Bot.exe --self-test
```

The script generates `build/Global-Exam-Bot.ico` from `assets/icon_1024.png`, bundles `ge_secrets.json` and Playwright, and writes `dist/Global Exam Bot.exe`. The GitHub workflow builds the exe on a real Windows runner, runs `--self-test` and uploads `Global-Exam-Bot-<version>-windows-x64.zip` with the release. The manifest gets `windows_url` and `windows_sha256`.

The release contract is documented in [CONTRACTS.md](CONTRACTS.md). The version source of truth is `client/VERSION`. The release notes come from [RELEASE_NOTES.md](RELEASE_NOTES.md).

<details>
<summary><strong>Apple signing and notarization</strong></summary>

The workflow signs and notarizes only when all five secrets exist:

```text
APPLE_CERTIFICATE_P12
APPLE_CERTIFICATE_PASSWORD
APPLE_ID
APPLE_APP_SPECIFIC_PASSWORD
APPLE_TEAM_ID
```

Without them, the workflow publishes an unsigned but functional DMG and prints a notice. The stable manifest fields do not change; 3.5 adds the optional `beta`, `signed` and `notarized` fields.

</details>

<p align="right"><a href="#contents">Back to contents</a></p>

---

<a id="project-map"></a>
## Project map

The install path is deliberately small: `python main.py` or the app in `/Applications`. The rest of the tree supports that entry point.

```text
.
├── main.py                     # PyInstaller and source entry point
├── requirements.txt            # Runtime dependencies
├── client/
│   ├── VERSION                 # Single version source of truth
│   ├── app.py                  # Login, dashboard, dialogs, CLI and smoke test
│   ├── launcher.py             # Verified updater, channels and rollback
│   ├── orbit/
│   │   ├── auth.py             # Licence verification
│   │   ├── config.py           # Paths, version, logging sink
│   │   ├── engine.py           # Playwright browser, slide resume, selector health
│   │   ├── health.py           # Setup checks and safe self-repairs
│   │   ├── history.py          # Batch history and CSV export
│   │   ├── hwid.py             # Hardware fingerprint
│   │   ├── i18n.py             # English and French copy
│   │   ├── logging_setup.py    # Rotating file log
│   │   ├── macos.py            # Retina, shortcuts, native helpers
│   │   ├── net.py              # HTTPS retry helpers
│   │   ├── notify.py           # Desktop notifications (macOS/Windows)
│   │   ├── session.py          # Keychain and encrypted fallback
│   │   ├── state.py            # Settings, presets and batch persistence
│   │   ├── support.py          # Redacted diagnostics and support ZIP
│   │   └── ui.py               # Palette, cards, geometry, menus, a11y text
│   └── tests/                  # Unit and macOS simulation tests
├── scripts/
│   ├── make_dmg.sh             # DMG with Applications shortcut
│   ├── merge_universal2.sh     # arm64 + x86_64 merge
│   ├── sign_app.sh             # Hardened-runtime signing
│   ├── verify_bundle.sh        # Bundle, icon and slice checks
│   ├── set_bundle_version.py   # Info.plist version stamp
│   ├── build_windows.py        # One-file Windows exe and .ico
│   ├── dmg_smoke_test.py       # Real update cycle against a DMG
│   └── make_icons.py           # Reproducible .icns generator
├── assets/                     # Icon and entitlements
├── .github/workflows/          # Tests, builds, smoke and release
├── CONTRACTS.md                # Manifest and artifact contract
└── RELEASE_NOTES.md            # User-facing release notes
```

### Where to start reading

| If you want to change… | Read |
| --- | --- |
| The window, buttons or login | `client/app.py` |
| The UI language or a translated string | `client/orbit/i18n.py` |
| The setup checks or a repair action | `client/orbit/health.py` |
| How activities are solved or paced | `client/orbit/engine.py` |
| How settings, presets or progress are saved | `client/orbit/state.py` |
| How updates are downloaded and applied | `client/launcher.py` |
| How a release is built or published | `.github/workflows/build-releases.yml` |
| What a release must contain | `CONTRACTS.md` |

<p align="right"><a href="#contents">Back to contents</a></p>

---

<a id="branch-workflow"></a>
## Branch workflow

The current install and build paths are stable. Keep them stable when you add a feature:

- `main` holds release-ready code and tags such as `v3.7.42`.
- Create one branch per change: `feature/3.5-<name>`, `fix/<name>` or `docs/<name>`.
- Keep `main.py`, `requirements.txt` and the `client/` package at the same paths.
- Do not put `ge_secrets.json` in a branch.
- Run the tests, lint and shell checks before you open a pull request.
- Update `RELEASE_NOTES.md` and `CONTRACTS.md` when the release behaviour or manifest changes.

Branches separate work in progress. They do not replace modules. The application stays split by responsibility: UI in `app.py`, browser work in `engine.py`, persistence in `state.py`, updates in `launcher.py`.

<p align="right"><a href="#contents">Back to contents</a></p>

---

<a id="faq"></a>
## FAQ

<details>
<summary><strong>Does OrbitAutoPilot work on Windows or Linux?</strong></summary>

It works on macOS 11+ and Windows 10/11 x64. Linux is not a supported install target; the tests run there, but no Linux package is published.

On Windows, use the ZIP release in a writable folder. Windows uses an encrypted session file instead of Keychain. Updates replace the exe in `%LOCALAPPDATA%\Global Exam Bot` and remove old copies and legacy program folders. Windows users can set their own manifest in **Preferences → Update source** (for example a GitHub Gist).

</details>

<details>
<summary><strong>Does the app store my app password or my GlobalExam password?</strong></summary>

No. It stores the app username and licence key in the Keychain and keeps an encrypted `session.bin` copy in sync. The app password is used only for the login request. The GlobalExam session lives in the browser profile as cookies.

</details>

<details>
<summary><strong>Can I use one licence on two computers?</strong></summary>

Yes. Each licence has 3 slots by default (1 to 5). The first computer registers itself. A new computer needs an approval code from the owner. Two computers can run at the same time. Use **My devices** to remove a computer and free its slot.

</details>

<details>
<summary><strong>Why does the app ask for an approval code?</strong></summary>

This computer is not registered on the licence yet. The app shows a machine code. Send it to the app owner. The owner creates a one-time code that expires after 24 hours. Enter the code in **Approval code**, then click **Activate this computer**. If all slots are used, remove a computer in **My devices** or ask the owner for more slots.

</details>

<details>
<summary><strong>Does the app start a batch automatically when it opens?</strong></summary>

No. You must log in to GlobalExam manually, open the first activity and click **Start batch**. After a browser reconnect, a batch that was running can resume automatically.

</details>

<details>
<summary><strong>What happens if I change the number of activities?</strong></summary>

The saved batch is cleared if its target does not match the new number. This prevents a batch from silently continuing with the wrong target. Set the same number to keep the saved progress.

</details>

<details>
<summary><strong>Is the release signed?</strong></summary>

The macOS release is unsigned when the Apple signing secrets are not configured. **Setup Check** shows the signature state of the installed build. With the five `APPLE_*` secrets, the release workflow signs, notarizes and staples the DMG, and the manifest reports `"signed": true`. Without them, use the right-click **Open** flow on first launch. The Windows exe is unsigned; SmartScreen may warn on first launch.

</details>

<details>
<summary><strong>Where can I report a bug?</strong></summary>

Open an issue in [the repository](https://github.com/adrien-h-hub/global-exam-mac/issues). Include the app version, macOS version, the steps to reproduce and a support bundle if the problem is in the engine. Do not include your licence key or password.

</details>

<p align="right"><a href="#contents">Back to contents</a></p>

---

<p align="center">
  <a href="README.fr.md">Version française</a> ·
  <a href="https://github.com/adrien-h-hub/global-exam-mac/releases/latest">Download</a> ·
  <a href="#quick-start">Back to top</a>
</p>
