# OrbitAutoPilot release notes

## 3.5.0

- **Setup Check with self-repair.** A guided checklist verifies the browser engine, Playwright driver, data folder, Keychain, free disk and app signature. Repair buttons install Chromium, clear stale browser locks and open the data folder. It opens automatically on first run and is available as `--health-check`.
- **Full English and French UI.** The login, dashboard, status lines, dialogs, setup check, preferences and native menus follow the system language. Switch live with the EN/FR control or in Preferences; the choice is remembered.
- **Batch history and CSV export.** The last 100 completed or stopped batches are saved with date, activity count, minutes, accuracy and status. Export them from the History window.
- **Presets.** Quick 5, Focus 10 and Marathon 25 configure the queue in one click. Manual changes show as Custom.
- **Exact-slide resume.** Batch state now includes the last question and part id. A relaunch reopens the activity and fast-forwards to the saved slide, with a safe fallback if the page changed.
- **Selector health check.** The engine verifies the GlobalExam page anchors once per activity and adds the result to the log and the support bundle. Browser launch warnings are now kept in the rotating log too.
- **Update channels and rollback.** Choose Stable or Beta in Preferences. Updates keep the previous bundle as `OrbitAutoPilot.app.previous`; the menu item Roll Back to Previous Version restores it without a download, on macOS and Windows. The manifest now reports `signed`, `notarized` and `min_windows` fields.
- **Desktop notifications.** Optional notifications for a finished batch, a stopped engine and a ready update. They use `osascript` on macOS and a native Windows toast on Windows.
- **Windows 10/11 support.** The same dashboard, engine and updater run from `OrbitAutoPilot.exe`. Windows uses `%APPDATA%\OrbitAutoPilot` for data, the encrypted session file instead of Keychain, and a PowerShell update helper with an `OrbitAutoPilot.exe.previous` rollback copy. The helper waits for the one-file bootloader to release the exe and retries the copy. Windows users can set a Gist manifest in **Preferences → Update source**.
- **Engine failure evidence.** An unexpected engine stop now writes the exception type, traceback and selector health to `engine_error.json`. The support bundle includes the message, traceback and selector health even after an app restart, so the 3.4.9 stop can be explained without asking for the exact log lines again.
- **Accessibility.** Controls have descriptive labels, keyboard focus moves through sliders, switches and buttons, ⌘R starts or resumes, ⇧⌘P pauses, and Reduce motion disables the progress animation.

Installation on macOS is unchanged: open the DMG, drag the app to Applications, sign in, log in to GlobalExam manually, then click START BOT. On Windows, extract the ZIP to a writable folder, run `OrbitAutoPilot.exe`, then follow the same sign-in and START steps.

## 3.4.9

- The browser engine reconnects automatically after a driver disconnect and resumes the current batch.
- Your activity count, time per activity, accuracy target and Auto-Chain switch are remembered between launches.
- Batch progress is saved after every completed activity, so a quit or crash can resume where it stopped.
- The updater shows live download progress and the new release notes before installing.
- Added a Restart Engine button and menu item for manual recovery.

## 3.4.8

- Native macOS dashboard with system light/dark appearance, Retina scaling, status badges and native shortcuts.
- Redacted support bundle export, Keychain session storage and a verified SHA-256 updater.
- Universal2 arm64 and x86_64 DMG with live macOS runner smoke tests.
