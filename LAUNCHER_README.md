<p align="center">
  <img src="assets/launcher_logo.png" width="112" alt="Global Exam Bot setup logo">
</p>

<h1 align="center">Global Exam Bot Setup</h1>

<p align="center">
  <strong>A small starter that installs and opens the newest Global Exam Bot release on Windows and macOS.</strong><br>
  If the app is missing, the launcher downloads the official build, checks its SHA-256 and starts it.
</p>

<p align="center">
  <a href="LAUNCHER_README.fr.md">Lire en français</a> ·
  <a href="README.md">App guide</a> ·
  <a href="https://github.com/adrien-h-hub/global-exam-mac/releases/tag/launcher-mac-windows-v3.5">Download</a>
</p>

> Launcher 3.5.1 · installs the newest app release · Windows 10/11 x64 · macOS 11 Big Sur or newer

The launcher is optional. You can always download the app directly from the release page. Read the main [README.md](README.md) for the app itself.

---

## Contents

- [What the launcher does](#what-the-launcher-does)
- [Download](#download)
- [Windows](#windows)
- [macOS](#macos)
- [What happens on the first run](#what-happens-on-the-first-run)
- [Where the files go](#where-the-files-go)
- [Run the launcher from source](#run-the-launcher-from-source)
- [Build the launcher binaries](#build-the-launcher-binaries)
- [Troubleshooting](#troubleshooting)
- [Security](#security)

---

## What the launcher does

You double-click the launcher. An installer window opens with the logo, the version and a progress bar. There is no terminal window and no text to read. The window follows the light or dark mode of your system.

1. Looks for `Global Exam Bot.exe` next to the launcher and in `%LOCALAPPDATA%\OrbitAutoPilot`.
2. If the app is there, it starts the app. Nothing is downloaded.
3. If the app is missing, it reads the newest release manifest and downloads the current official app from this repository's release page.
4. It compares the SHA-256 digest of the download with the value in the release manifest.
5. If the digest matches, it extracts `Global Exam Bot.exe` and starts it.
6. If the digest does not match, it deletes the download and shows an error. It does not start anything.

On macOS the launcher opens `/Applications/Global Exam Bot.app`. When that app is missing, it downloads the DMG and opens it so you can install the app.

The launcher never asks for a password, a licence key or a GlobalExam account. It does not change the app settings.

---

## Download

Open the launcher release page:

```text
https://github.com/adrien-h-hub/global-exam-mac/releases/tag/launcher-mac-windows-v3.5
```

| File | Platform |
| --- | --- |
| `Global-Exam-Bot-Setup-3.5.1.exe` | Windows 10/11 x64 |
| `Global-Exam-Bot-Setup-3.5.1-macOS.zip` | macOS 11 or newer (Apple silicon and Intel) |

Both files are built by GitHub Actions from `launcher.py` at the root of this repository.

---

## Windows

1. Download `Global-Exam-Bot-Setup-3.5.1.exe`.
2. Put it in a folder you can write to, for example `%LOCALAPPDATA%\OrbitAutoPilot`.
3. Double-click the file.
4. If Windows SmartScreen appears, click **More info**, then **Run anyway**. The file is not signed with a paid certificate.
5. The installer window shows a progress bar and a percentage. Keep it open until the bar is full. Global Exam Bot then starts on its own.

The first run downloads about 64 MB. Later runs start at once because the app is already on the computer.

<details>
<summary><strong>Use the launcher from a terminal</strong></summary>

The window opens by default. Add `--console` to get plain text output instead:

```bat
Global-Exam-Bot-Setup-3.5.1.exe --console
```

```text
[...] Downloading Global Exam Bot 3.5.9
[ 42%] 26.9 MB / 64.0 MB
[ 84%] Global-Exam-Bot-3.5.9.zip
[...] Starting Global Exam Bot 3.5.9
```

An error appears in a message box and in the terminal.

</details>

---

## macOS

The launcher checks the macOS version before it downloads anything. macOS 11 Big Sur or newer is required: the automated Chromium browser cannot run on macOS 10.15 or older. On an older Mac the window explains the requirement and stops.

1. Download `Global-Exam-Bot-Setup-3.5.1-macOS.zip`.
2. Unzip it. You get `Global Exam Bot Setup.app`.
3. Right-click the app and choose **Open**, then **Open** again. The build is not notarized.
4. The launcher opens `/Applications/Global Exam Bot.app` when it exists.
5. When the app is missing, the installer window downloads the DMG, copies `Global Exam Bot.app` to **Applications** and starts it. If **Applications** is not writable, it uses `~/Applications`.

If macOS says the app cannot be checked, open **System Settings → Privacy & Security**, find the message for the launcher and click **Open Anyway**.

---

## What happens on the first run

| Step | Windows | macOS |
| --- | --- | --- |
| Find the app | `Global Exam Bot.exe` next to the launcher or in `%LOCALAPPDATA%\OrbitAutoPilot` | `/Applications/Global Exam Bot.app` |
| Download | `Global-Exam-Bot-<version>-windows-x64.zip` | `Global-Exam-Bot-<version>-macOS.dmg` |
| Check | SHA-256 of the ZIP | SHA-256 of the DMG |
| Start | `Global Exam Bot.exe` | `Global Exam Bot.app` copied to **Applications**, then opened |

The launcher checks the digest from the release manifest. Its pinned `ZIP_SHA256` value is only used when the manifest cannot be read.

---

## Where the files go

```text
Windows: %LOCALAPPDATA%\OrbitAutoPilot\Global Exam Bot.exe
macOS:   /Applications/Global Exam Bot.app
```

The launcher deletes the ZIP after it extracts the exe. The app keeps its own data in `%APPDATA%\OrbitAutoPilot` on Windows, as described in the main [README.md](README.md).

---

## Run the launcher from source

You need Python 3.8 or newer. The launcher uses only the standard library, with Tk for the window. On Linux, install `python3-tk` first.

```bash
git clone https://github.com/adrien-h-hub/global-exam-mac.git
cd global-exam-mac
python launcher.py
```

The same script is hosted in a public Gist:

```text
https://gist.githubusercontent.com/adrien-h-hub/6d49284a4009c6422ff48ccc261a1587/raw/launcher.py
```

```bash
curl -L -o launcher.py https://gist.githubusercontent.com/adrien-h-hub/6d49284a4009c6422ff48ccc261a1587/raw/launcher.py
python launcher.py
```

---

## Build the launcher binaries

The workflow `.github/workflows/build-launcher.yml` builds both binaries on GitHub runners. To run it:

1. Open **Actions → Build launcher binaries → Run workflow**.
2. Keep the branch `main`.
3. Set `release_tag` to `launcher-mac-windows-v3.5`.
4. Click **Run workflow**.

The workflow builds the exe on `windows-latest`, the `.app` on `macos-latest`, then attaches both files to the release tag. A release with that tag is created when it does not exist yet.

To build on your own computer:

```powershell
# Windows
python -m pip install "pyinstaller>=6.10,<7"
python -m PyInstaller --noconfirm --clean --onefile --windowed `
  --name "Global Exam Bot Setup" `
  --icon "assets/launcher.ico" `
  --add-data "assets/launcher_logo.png;assets" `
  launcher.py
```

```bash
# macOS
python3 -m pip install "pyinstaller>=6.10,<7"
python3 -m PyInstaller --noconfirm --clean --windowed \
  --name "Global Exam Bot Setup" \
  --icon "assets/OrbitAutoPilot.icns" \
  --add-data "assets/launcher_logo.png:assets" \
  launcher.py
cd dist && zip -r Global-Exam-Bot-Setup-3.5.1-macOS.zip "Global Exam Bot Setup.app"
```

The window icon and the exe icon come from `assets/launcher_logo.png` and `assets/launcher.ico`. Run `python scripts/build_launcher_assets.py` to draw them again. The script needs Pillow.

---

## Troubleshooting

<details>
<summary><strong>SmartScreen blocks the Windows exe</strong></summary>

Click **More info**, then **Run anyway**. The launcher is unsigned. Check that you downloaded it from the release page of this repository, not from a mirror.

</details>

<details>
<summary><strong>The download is damaged. Try again.</strong></summary>

The SHA-256 digest of the ZIP did not match. The launcher deleted the bad file and stopped.

1. Check your network or VPN. A proxy can change the file.
2. Run the launcher again.
3. If it fails again, download `OrbitAutoPilot-3.5.9-windows-x64.zip` from the release page, unzip it and run `OrbitAutoPilot.exe` directly.

</details>

<details>
<summary><strong>The launcher closes at once and nothing happens</strong></summary>

Start the launcher in console mode. The terminal then shows the error text.

```bat
Global-Exam-Bot-Setup-3.5.1.exe --console
```

Common causes: no internet, a firewall that blocks `github.com`, or an antivirus that blocks a new exe.

</details>

<details>
<summary><strong>The app does not start after the download</strong></summary>

1. Open `%LOCALAPPDATA%\OrbitAutoPilot`.
2. Check that `Global Exam Bot.exe` is there and larger than 1 KB.
3. Double-click it. If SmartScreen appears, click **More info → Run anyway**.
4. Delete the folder and run the launcher again to get a fresh copy.

</details>

<details>
<summary><strong>macOS says the launcher cannot be opened</strong></summary>

Right-click `Global Exam Bot Setup.app` and choose **Open**. If the message stays, open **System Settings → Privacy & Security → Open Anyway**.

</details>

<details>
<summary><strong>Which version does the launcher install?</strong></summary>

3.5.9, the newest published app. The launcher downloads the newest published release, so a normal update needs no new launcher. The launcher itself is version 3.5.1, the label in `launcher.py`. To change that label, edit `VERSION` and rebuild the binaries. The pinned `ZIP_URL`/`ZIP_SHA256` values are only a fallback when the release manifest cannot be read; they are refreshed in the next launcher build.

</details>

---

## Security

- The launcher downloads only from `github.com/adrien-h-hub/global-exam-mac/releases`.
- It uses HTTPS and checks the SHA-256 digest before it runs the Windows exe.
- It does not read your app data, your licence key or your browser profile.
- The source is small and public in `launcher.py`. Read it before you run it.
- OrbitAutoPilot is an independent tool. It is not affiliated with GlobalExam.

<p align="center">
  <a href="LAUNCHER_README.fr.md">Version française</a> ·
  <a href="README.md">App guide</a> ·
  <a href="https://github.com/adrien-h-hub/global-exam-mac/releases/tag/launcher-mac-windows-v3.5">Download</a>
</p>
