"""English/French copy for the dashboard, dialogs and engine status lines.

The app keeps one process-wide language so the engine can translate its own
status text without threading a translator through every call. ``t()`` never
raises: a missing key falls back to English, then to the key itself, because a
translation bug must not stop the UI.

The catalog is data only, so placeholder parity between languages can be tested
without a display.
"""

import locale
import os
import re
import subprocess

DEFAULT_LANGUAGE = "en"
LANGUAGES = ("en", "fr")
LANGUAGE_NAMES = {"auto": "Auto", "en": "English", "fr": "Français"}
_LANGUAGE = DEFAULT_LANGUAGE
_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)(?::[^}]*)?\}")

CATALOG = {
    "en": {
        # -- common -------------------------------------------------------
        "common.ok": "OK",
        "common.close": "Close",
        "common.cancel": "Cancel",
        "common.export": "Export CSV…",
        "common.refresh": "Refresh",
        "common.clear": "Clear",
        "common.ready": "Ready",
        "common.idle": "Idle",
        # -- login --------------------------------------------------------
        "login.window_title": "Auto-Pilot Auth (v{version})",
        "login.restricted": "RESTRICTED ACCESS",
        "login.username": "Username",
        "login.password": "Password",
        "login.license_key": "License Key",
        "login.show_password": "Show password",
        "login.hide_password": "Hide password",
        "login.show_short": "Show",
        "login.hide_short": "Hide",
        "login.authenticate": "AUTHENTICATE",
        "login.verifying": "VERIFICATION...",
        "login.fill_all": "Please fill in every field.",
        "login.server_error": "Server connection error.",
        "login.network_error": "Network or database error.",
        "login.session_warning": "Signed in, but the session was not saved.",
        "login.a11y_username": "Username",
        "login.a11y_password": "Account password",
        "login.a11y_key": "License key bound to this computer",
        "login.a11y_submit": "Verify the licence and sign in",
        "auth.no_hwid": "Hardware fingerprint unavailable.",
        "auth.banned": "ACCESS REVOKED (HWID BANNED)",
        "auth.invalid": "Invalid credentials or licence key.",
        "auth.bad_expiry": "Invalid licence expiry date.",
        "auth.expired": "This licence has expired.",
        "auth.other_machine": "Licence key locked to another computer.",
        "auth.secrets_missing": "{filename} is missing from the bundle.",
        "auth.secrets_unreadable": "{filename} cannot be read: {error}",
        "auth.secrets_invalid": "{filename} is invalid: expected a JSON object.",
        "auth.secrets_incomplete": "{filename} is incomplete: {missing} missing.",
        # -- dashboard chrome ---------------------------------------------
        "app.brand": "GLOBALEXAM AUTO-PILOT",
        "app.window_title": "GlobalExam Automation Suite v{version}",
        "app.subtitle": "Native automation console",
        "app.tagline": "Native automation console · v{version} · {platform}",
        "app.version": "v{version} · {machine}",
        "app.licence_locked": "Licence locked to: {email}",
        "tools.updates": "Updates",
        "tools.checking": "Checking…",
        "tools.support": "Support",
        "tools.setup": "Setup",
        "tools.restart": "Restart",
        "tools.preferences": "Preferences",
        "tools.preferences_short": "Prefs",
        "status.prefix": "Status:",
        "section.settings": "Automation",
        "section.batch": "Batch progress",
        "section.log": "Activity log",
        "preset.label": "Preset",
        "preset.custom": "Custom",
        "preset.quick": "Quick 5",
        "preset.focus": "Focus 10",
        "preset.marathon": "Marathon 25",
        "activities.label": "Activities to complete",
        "activities.value_one": "{count} activity",
        "activities.value_many": "{count} activities",
        "minutes.label": "Minutes per activity",
        "minutes.value": "{count} min",
        "accuracy.label": "Target accuracy",
        "accuracy.value": "{count}%",
        "auto_chain": "Auto-chain activities",
        "eta.label": "Time remaining",
        "progress.label": "Batch progress: {label}",
        "progress.status": "Activity {completed} / {total}",
        "progress.saved": "saved",
        "start": "▶  START BOT",
        "resume": "▶  RESUME BOT",
        "pause": "⏹  PAUSE",
        "stealth": "👁",
        "expand": "🔍",
        "history.button": "History",
        "log.empty": "",
        # -- batch history ------------------------------------------------
        "history.title": "Batch history",
        "history.empty": "No batch has finished yet.",
        "history.summary": "{batches} batches · {activities} activities · {minutes} min",
        "history.export": "Export CSV…",
        "history.export_title": "Export batch history",
        "history.exported": "History exported to:\n{path}",
        "history.export_failed": "Could not export the history:\n{message}",
        "history.clear": "Clear history",
        "history.cleared": "History cleared.",
        "history.confirm_clear": "Delete all saved batch history?",
        "history.row": "{date} · {completed}/{target} activities · {minutes} min · {accuracy}% · {status}",
        "history.status.completed": "completed",
        "history.status.stopped": "stopped",
        # -- setup check --------------------------------------------------
        "setup.title": "Setup check",
        "setup.subtitle": "Checks the browser engine, secure storage and this computer.",
        "setup.run": "Run checks",
        "setup.running": "Running checks…",
        "setup.repair": "Repair",
        "setup.repaired": "Repair finished: {detail}",
        "setup.repair_failed": "Repair failed: {detail}",
        "setup.all_ok": "Setup is complete. Sign in to GlobalExam, open an activity, then click START BOT.",
        "setup.problems": "Some checks need attention. Repair what you can, then run the checks again.",
        "setup.check.data_dir": "Data folder",
        "setup.check.browser": "Browser engine",
        "setup.check.driver": "Playwright driver",
        "setup.check.keychain": "Secure session",
        "setup.check.disk": "Free disk space",
        "setup.check.signature": "App signature",
        "setup.status.ok": "OK",
        "setup.status.warn": "WARN",
        "setup.status.fail": "FAIL",
        "setup.status.unknown": "UNKNOWN",
        "setup.open_data": "Open data folder",
        "setup.repair.install_chromium": "Install Chromium",
        "setup.repair.clear_locks": "Clear browser locks",
        "setup.repair.clear_locks_busy": "Stop the engine before you clear the browser locks. The running browser still uses them.",
        "setup.repair.open_data_dir": "Open folder",
        # -- preferences --------------------------------------------------
        "prefs.title": "Preferences",
        "prefs.language": "Language",
        "prefs.language.auto": "Auto (system)",
        "prefs.language.en": "English",
        "prefs.language.fr": "Français",
        "prefs.channel": "Update channel",
        "prefs.channel.stable": "Stable",
        "prefs.channel.beta": "Beta (prereleases)",
        "prefs.notifications": "Show desktop notifications",
        "prefs.reduce_motion": "Reduce motion",
        "prefs.update_source": "Update source",
        "prefs.update_source_hint": "Optional HTTPS link to a manifest (for example a GitHub Gist). Leave empty for the default source.",
        "prefs.update_source_apply": "Apply",
        "prefs.update_source_saved": "Update source saved.",
        "prefs.update_source_invalid": "The update source must start with https://",
        "prefs.history": "View batch history",
        "prefs.setup": "Run setup check",
        "prefs.open_data": "Open data folder",
        "prefs.data_path": "Data folder: {path}",
        "prefs.auto_save": "Changes save automatically.",
        "prefs.language_changed": "Language changed.",
        # -- updates ------------------------------------------------------
        "update.checking": "[UPDATE] Checking the release manifest...",
        "update.up_to_date": "{app} is up to date (v{version}).",
        "update.log_up_to_date": "[UPDATE] Up to date (v{version}).",
        "update.available_title": "Update available",
        "update.available_body": "v{version} is available (installed: v{current}).\n\nThe app will quit, install the verified update and restart.",
        "update.notes": "Notes for {version}:\n{notes}",
        "update.log_available": "[UPDATE] v{version} available.",
        "update.log_notes": "[UPDATE] Notes: {notes}",
        "update.downloading": "Downloading v{version}... {percent}% ({done:.0f} / {total:.0f} MB)",
        "update.downloading_unknown": "Downloading v{version}... {done:.1f} MB",
        "update.verifying": "Verifying v{version}...",
        "update.ready": "v{version} ready — restarting...",
        "update.log_downloading": "[UPDATE] Downloading v{version} (verified HTTPS + SHA-256)...",
        "update.log_ready": "[UPDATE] v{version} staged; restarting.",
        "update.failed_title": "Updates",
        "update.failed_body": "Could not check for updates.\n\n{message}\n\nThe app still works offline.",
        "rollback.menu": "Roll Back to Previous Version",
        "rollback.confirm": "Replace the current app with the previous version and restart?",
        "rollback.none": "No previous version is saved on this computer.",
        "rollback.failed": "Rollback failed:\n{message}",
        "rollback.started": "Rollback ready — the app will restart.",
        "rollback.title": "Rollback",
        "update.cli_failed": "[!] Update failed: {error}",
        "update.cli_ready": "Update {version} is ready; the app will restart.",
        # -- support and about --------------------------------------------
        "about.title": "About {app}",
        "about.body": "{app} v{version}\n{machine} · {system}\nData: {data}",
        "support.title": "Support bundle",
        "support.body": "Diagnostics exported to:\n{path}\n\nThe archive redacts the hardware fingerprint and never contains a licence key or session token.",
        "support.failed": "Export failed:\n{message}",
        "support.collecting": "[SUPPORT] Collecting diagnostics...",
        "support.written": "[SUPPORT] Bundle written: {path}",
        "support.failed_log": "[SUPPORT] Export failed: {message}",
        # -- engine status ------------------------------------------------
        "engine.browser_detected": "Browser detected: {names}",
        "engine.chromium_ready": "Chromium engine installed",
        "engine.no_browser": "No compatible browser found. Install Google Chrome, Microsoft Edge or Brave, or let OrbitAutoPilot download Chromium automatically.",
        "engine.no_browser_available": "No browser available. See logs.",
        "engine.launching": "Launching browser...",
        "engine.launching_log": "[SYSTEM] Preparing Browser environment...",
        "engine.waiting_login": "Waiting for manual sign-in...",
        "engine.reconnected": "Browser reconnected — click START BOT to resume.",
        "engine.restarting": "Restarting browser engine...",
        "engine.error_stopped": "Error: engine stopped — click Restart Engine or export a support bundle.",
        "engine.restarting_auto": "Browser engine disconnected — restarting automatically...",
        "engine.error_launch": "Error: Browser failed to launch. See logs.",
        "engine.running": "Running Auto-Pilot...",
        "engine.paused": "Paused — Click START BOT to resume",
        "engine.paused_next": "Paused — Click START BOT for next activity",
        "engine.completed": "Completed {completed}/{target} Activities!",
        "engine.crashed": "Error: engine crashed — click Restart Engine.",
        "engine.solving": "Activity {activity}/{target} — Solving Slide #{slide}/{total}",
        "engine.fast_forward": "[RESUME] Fast-forwarding to slide #{slide}...",
        "engine.fast_forward_failed": "[RESUME] Could not fast-forward to slide #{slide}; continuing from the current slide.",
        "engine.resume_slide": "[RESUME] Saved slide #{slide} will be reopened.",
        "engine.resume_open": "[RESUME] Reopening the last activity: {url}",
        "engine.resume_continue": "[RESUME] Continuing batch at {completed}/{target} completed activities.",
        "engine.manual_login": "[ATTENTION] Sign in MANUALLY with the account: {email}",
        "engine.manual_login_hint": "Open your first activity, close pop-ups, then click START BOT.",
        "engine.setup_installing": "Downloading Chromium (one time)...",
        "engine.start_queued_log": "[!] Browser still launching. START is queued until it is ready.",
        "engine.start_queued_status": "Waiting for the browser to finish launching...",
        "engine.start_restart_log": "[!] Engine is stopped. Restarting it; START will run when ready.",
        "engine.installing_status": "Installing Chromium...",
        "engine.chromium_installed": "Chromium installed.",
        "engine.chromium_failed": "Chromium download failed: {detail}",
        "engine.chromium_impossible": "Chromium download impossible: {error}",
        "engine.driver_missing": "Playwright CLI not found. Install Google Chrome, or run: python -m playwright install chromium",
        "engine.stale_locks": "[SYSTEM] Cleared stale browser lock(s): {names}",
        "engine.no_transition": "[!] Could not find transition button. Pausing.",
        "engine.accuracy_plan": "[ACCURACY PLAN] Target: {accuracy}% -> Will intentionally miss {wrong}/{total} slide(s).",
        "engine.engine_stopped": "[FATAL] Engine stopped unexpectedly: {message}",
        "engine.engine_stopped_after": "[FATAL] Engine stopped after {count} automatic restarts: {message}",
        "engine.restart_hint": "[FATAL] Click Restart Engine, or export a support bundle from the menu.",
        "engine.connection_lost": "[ENGINE] Browser connection lost ({message}). Restarting {count}/{max} in {delay:g}s...",
        "engine.restart_requested": "[ENGINE] Restart requested. Opening a fresh browser session...",
        "engine.selector_ok": "[SEL] Page anchors verified.",
        "engine.selector_missing": "[SEL] Page anchor missing: {names}. The GlobalExam page may have changed.",
        # -- notifications -----------------------------------------------
        "notify.batch_title": "Batch complete",
        "notify.batch_body": "All {completed}/{target} activities are done.",
        "notify.engine_title": "Engine stopped",
        "notify.engine_body": "Open OrbitAutoPilot and click Restart Engine.",
        "notify.update_title": "Update ready",
        "notify.update_body": "OrbitAutoPilot v{version} will restart now.",
        # -- accessibility ------------------------------------------------
        "a11y.activities": "Activities slider",
        "a11y.minutes": "Minutes per activity slider",
        "a11y.accuracy": "Target accuracy slider",
        "a11y.auto_chain": "Auto-chain activities switch",
        "a11y.preset": "Settings preset",
        "a11y.start": "Start or resume the activity queue",
        "a11y.pause": "Pause the activity queue",
        "a11y.stealth": "Collapse or expand the dashboard",
        "a11y.updates": "Query the release manifest",
        "a11y.support": "Zip diagnostics and recent logs",
        "a11y.setup": "Check and repair the local setup",
        "a11y.restart": "Reconnect the browser without restarting the app",
        "a11y.preferences": "Language, notifications and update channel",
        "a11y.history": "Open the finished batch history",
        "a11y.log": "Live engine and updater output",
        "a11y.progress": "Batch progress bar",
        "a11y.language": "Interface language",
        # -- native menu --------------------------------------------------
        "menu.about": "About {app} {version}",
        "menu.check_updates": "Check for Updates…",
        "menu.restart": "Restart Browser Engine",
        "menu.support": "Export Support Bundle…",
        "menu.history": "Batch History…",
        "menu.setup": "Run Setup Check…",
        "menu.preferences": "Preferences…",
        "menu.hide": "Hide {app}",
        "menu.quit": "Quit {app}",
        "menu.automation": "Automation",
        "menu.start": "Start / Resume",
        "menu.pause": "Pause",
        "menu.file": "File",
        "menu.edit": "Edit",
        "menu.window": "Window",
        "menu.undo": "Undo",
        "menu.redo": "Redo",
        "menu.cut": "Cut",
        "menu.copy": "Copy",
        "menu.paste": "Paste",
        "menu.select_all": "Select All",
        "menu.minimize": "Minimize",
        "menu.zoom": "Zoom",
        "menu.close": "Close Window",
        "menu.quit_plain": "Quit",
    },
    "fr": {
        "common.ok": "OK",
        "common.close": "Fermer",
        "common.cancel": "Annuler",
        "common.export": "Exporter en CSV…",
        "common.refresh": "Actualiser",
        "common.clear": "Effacer",
        "common.ready": "Prêt",
        "common.idle": "Inactif",
        "login.window_title": "Connexion Auto-Pilot (v{version})",
        "login.restricted": "ACCÈS RESTREINT",
        "login.username": "Nom d'utilisateur",
        "login.password": "Mot de passe",
        "login.license_key": "Clé de licence",
        "login.show_password": "Afficher le mot de passe",
        "login.hide_password": "Masquer le mot de passe",
        "login.show_short": "Afficher",
        "login.hide_short": "Masquer",
        "login.authenticate": "S'AUTHENTIFIER",
        "login.verifying": "VÉRIFICATION...",
        "login.fill_all": "Veuillez remplir tous les champs.",
        "login.server_error": "Erreur de connexion serveur.",
        "login.network_error": "Erreur réseau ou base de données.",
        "login.session_warning": "Connecté, mais session non mémorisée.",
        "login.a11y_username": "Nom d'utilisateur",
        "login.a11y_password": "Mot de passe du compte",
        "login.a11y_key": "Clé de licence liée à cet ordinateur",
        "login.a11y_submit": "Vérifier la licence et se connecter",
        "auth.no_hwid": "Empreinte matérielle indisponible.",
        "auth.banned": "ACCÈS RÉVOQUÉ (HWID BANNED)",
        "auth.invalid": "Identifiants ou clé invalides.",
        "auth.bad_expiry": "Date d'expiration de licence invalide.",
        "auth.expired": "Cette licence a expiré.",
        "auth.other_machine": "Clé verrouillée sur un autre ordinateur.",
        "auth.secrets_missing": "{filename} introuvable dans le bundle.",
        "auth.secrets_unreadable": "{filename} illisible : {error}",
        "auth.secrets_invalid": "{filename} invalide : objet JSON attendu.",
        "auth.secrets_incomplete": "{filename} incomplet : {missing} manquant(s).",
        "app.brand": "GLOBALEXAM AUTO-PILOT",
        "app.window_title": "Suite d'automatisation GlobalExam v{version}",
        "app.subtitle": "Console d'automatisation native",
        "app.tagline": "Console d'automatisation native · v{version} · {platform}",
        "app.version": "v{version} · {machine}",
        "app.licence_locked": "Licence : {email}",
        "tools.updates": "Mises à jour",
        "tools.checking": "Vérification…",
        "tools.support": "Support",
        "tools.setup": "Diagnostic",
        "tools.restart": "Redémarrer",
        "tools.preferences": "Préférences",
        "tools.preferences_short": "Préfs",
        "status.prefix": "État :",
        "section.settings": "Automatisation",
        "section.batch": "Progression du lot",
        "section.log": "Journal d'activité",
        "preset.label": "Préréglage",
        "preset.custom": "Personnalisé",
        "preset.quick": "Rapide 5",
        "preset.focus": "Focus 10",
        "preset.marathon": "Marathon 25",
        "activities.label": "Activités à compléter",
        "activities.value_one": "{count} activité",
        "activities.value_many": "{count} activités",
        "minutes.label": "Minutes par activité",
        "minutes.value": "{count} min",
        "accuracy.label": "Précision visée",
        "accuracy.value": "{count} %",
        "auto_chain": "Enchaîner les activités",
        "eta.label": "Temps restant",
        "progress.label": "Progression du lot : {label}",
        "progress.status": "Activité {completed} / {total}",
        "progress.saved": "enregistré",
        "start": "▶  DÉMARRER",
        "resume": "▶  REPRENDRE",
        "pause": "⏹  PAUSE",
        "stealth": "👁",
        "expand": "🔍",
        "history.button": "Historique",
        "log.empty": "",
        "history.title": "Historique des lots",
        "history.empty": "Aucun lot terminé pour le moment.",
        "history.summary": "{batches} lots · {activities} activités · {minutes} min",
        "history.export": "Exporter en CSV…",
        "history.export_title": "Exporter l'historique",
        "history.exported": "Historique exporté vers :\n{path}",
        "history.export_failed": "Export de l'historique impossible :\n{message}",
        "history.clear": "Effacer l'historique",
        "history.cleared": "Historique effacé.",
        "history.confirm_clear": "Supprimer tout l'historique des lots ?",
        "history.row": "{date} · {completed}/{target} activités · {minutes} min · {accuracy} % · {status}",
        "history.status.completed": "terminé",
        "history.status.stopped": "arrêté",
        "setup.title": "Diagnostic de configuration",
        "setup.subtitle": "Vérifie le moteur, le stockage sécurisé et cet ordinateur.",
        "setup.run": "Lancer le diagnostic",
        "setup.running": "Diagnostic en cours…",
        "setup.repair": "Réparer",
        "setup.repaired": "Réparation terminée : {detail}",
        "setup.repair_failed": "Échec de la réparation : {detail}",
        "setup.all_ok": "La configuration est prête. Connectez-vous à GlobalExam, ouvrez une activité, puis cliquez sur DÉMARRER.",
        "setup.problems": "Certaines vérifications demandent une action. Réparez ce qui est possible, puis relancez le diagnostic.",
        "setup.check.data_dir": "Dossier de données",
        "setup.check.browser": "Moteur de navigateur",
        "setup.check.driver": "Pilote Playwright",
        "setup.check.keychain": "Session sécurisée",
        "setup.check.disk": "Espace disque libre",
        "setup.check.signature": "Signature de l'app",
        "setup.status.ok": "OK",
        "setup.status.warn": "ATTENTION",
        "setup.status.fail": "ÉCHEC",
        "setup.status.unknown": "INCONNU",
        "setup.open_data": "Ouvrir le dossier",
        "setup.repair.install_chromium": "Installer Chromium",
        "setup.repair.clear_locks": "Effacer les verrous",
        "setup.repair.clear_locks_busy": "Arrêtez le moteur avant d'effacer les verrous. Le navigateur en cours les utilise encore.",
        "setup.repair.open_data_dir": "Ouvrir le dossier",
        "prefs.title": "Préférences",
        "prefs.language": "Langue",
        "prefs.language.auto": "Auto (système)",
        "prefs.language.en": "English",
        "prefs.language.fr": "Français",
        "prefs.channel": "Canal de mise à jour",
        "prefs.channel.stable": "Stable",
        "prefs.channel.beta": "Bêta (préversions)",
        "prefs.notifications": "Afficher les notifications du bureau",
        "prefs.reduce_motion": "Réduire les animations",
        "prefs.update_source": "Source de mise à jour",
        "prefs.update_source_hint": "Lien HTTPS facultatif vers un manifeste (par exemple un Gist GitHub). Laissez vide pour la source par défaut.",
        "prefs.update_source_apply": "Appliquer",
        "prefs.update_source_saved": "Source de mise à jour enregistrée.",
        "prefs.update_source_invalid": "La source doit commencer par https://",
        "prefs.history": "Voir l'historique des lots",
        "prefs.setup": "Lancer le diagnostic",
        "prefs.open_data": "Ouvrir le dossier de données",
        "prefs.data_path": "Dossier de données : {path}",
        "prefs.auto_save": "Les changements sont enregistrés automatiquement.",
        "prefs.language_changed": "Langue modifiée.",
        "update.checking": "[UPDATE] Vérification du manifeste de publication...",
        "update.up_to_date": "{app} est à jour (v{version}).",
        "update.log_up_to_date": "[UPDATE] À jour (v{version}).",
        "update.available_title": "Mise à jour disponible",
        "update.available_body": "v{version} est disponible (installée : v{current}).\n\nL'application va se fermer, installer la mise à jour vérifiée et redémarrer.",
        "update.notes": "Notes pour {version} :\n{notes}",
        "update.log_available": "[UPDATE] v{version} disponible.",
        "update.log_notes": "[UPDATE] Notes : {notes}",
        "update.downloading": "Téléchargement de la v{version}... {percent}% ({done:.0f} / {total:.0f} Mo)",
        "update.downloading_unknown": "Téléchargement de la v{version}... {done:.1f} Mo",
        "update.verifying": "Vérification de la v{version}...",
        "update.ready": "v{version} prête — redémarrage...",
        "update.log_downloading": "[UPDATE] Téléchargement de la v{version} (HTTPS + SHA-256 vérifiés)...",
        "update.log_ready": "[UPDATE] v{version} préparée ; redémarrage.",
        "update.failed_title": "Mises à jour",
        "update.failed_body": "Impossible de vérifier les mises à jour.\n\n{message}\n\nL'application reste utilisable hors ligne.",
        "rollback.menu": "Revenir à la version précédente",
        "rollback.confirm": "Remplacer l'application actuelle par la version précédente et redémarrer ?",
        "rollback.none": "Aucune version précédente n'est enregistrée sur cet ordinateur.",
        "rollback.failed": "Retour arrière impossible :\n{message}",
        "rollback.started": "Retour arrière prêt — l'application va redémarrer.",
        "rollback.title": "Retour arrière",
        "update.cli_failed": "[!] Mise à jour impossible : {error}",
        "update.cli_ready": "Mise à jour {version} prête ; l'application va redémarrer.",
        "about.title": "À propos de {app}",
        "about.body": "{app} v{version}\n{machine} · {system}\nDonnées : {data}",
        "support.title": "Archive de support",
        "support.body": "Diagnostics exportés vers :\n{path}\n\nL'archive masque l'empreinte matérielle et ne contient jamais de clé de licence ni de jeton de session.",
        "support.failed": "Export impossible :\n{message}",
        "support.collecting": "[SUPPORT] Collecte des diagnostics...",
        "support.written": "[SUPPORT] Archive écrite : {path}",
        "support.failed_log": "[SUPPORT] Échec de l'export : {message}",
        "engine.browser_detected": "Navigateur détecté : {names}",
        "engine.chromium_ready": "Moteur Chromium installé",
        "engine.no_browser": "Aucun navigateur compatible trouvé. Installez Google Chrome, Microsoft Edge ou Brave, ou laissez OrbitAutoPilot installer Chromium automatiquement.",
        "engine.no_browser_available": "Aucun navigateur disponible. Voir les logs.",
        "engine.launching": "Lancement du navigateur...",
        "engine.launching_log": "[SYSTEM] Préparation de l'environnement navigateur...",
        "engine.waiting_login": "En attente de connexion manuelle...",
        "engine.reconnected": "Navigateur reconnecté — cliquez sur DÉMARRER pour reprendre.",
        "engine.restarting": "Redémarrage du moteur de navigateur...",
        "engine.error_stopped": "Erreur : le moteur est arrêté — cliquez sur Redémarrer le moteur ou exportez une archive de support.",
        "engine.restarting_auto": "Moteur déconnecté — redémarrage automatique...",
        "engine.error_launch": "Erreur : le navigateur n'a pas pu démarrer. Voir les logs.",
        "engine.running": "Auto-Pilot en cours...",
        "engine.paused": "En pause — cliquez sur DÉMARRER pour reprendre",
        "engine.paused_next": "En pause — cliquez sur DÉMARRER pour l'activité suivante",
        "engine.completed": "{completed}/{target} activités terminées !",
        "engine.crashed": "Erreur : le moteur a planté — cliquez sur Redémarrer le moteur.",
        "engine.solving": "Activité {activity}/{target} — résolution de la diapositive #{slide}/{total}",
        "engine.fast_forward": "[RESUME] Avance rapide vers la diapositive #{slide}...",
        "engine.fast_forward_failed": "[RESUME] Avance rapide impossible vers la diapositive #{slide} ; reprise depuis la diapositive actuelle.",
        "engine.resume_slide": "[RESUME] La diapositive #{slide} sera rouverte.",
        "engine.resume_open": "[RESUME] Réouverture de la dernière activité : {url}",
        "engine.resume_continue": "[RESUME] Reprise du lot à {completed}/{target} activités terminées.",
        "engine.manual_login": "[ATTENTION] Connecte-toi MANUELLEMENT avec le compte : {email}",
        "engine.manual_login_hint": "Ouvre ta première activité, ferme les pop-ups, puis clique sur DÉMARRER.",
        "engine.setup_installing": "Téléchargement de Chromium (une seule fois)...",
        "engine.start_queued_log": "[!] Le navigateur démarre encore. DÉMARRER est mis en attente.",
        "engine.start_queued_status": "Attente de la fin du démarrage du navigateur...",
        "engine.start_restart_log": "[!] Le moteur est arrêté. Redémarrage ; DÉMARRER suivra dès qu'il sera prêt.",
        "engine.installing_status": "Installation de Chromium...",
        "engine.chromium_installed": "Chromium installé.",
        "engine.chromium_failed": "Téléchargement Chromium échoué : {detail}",
        "engine.chromium_impossible": "Téléchargement Chromium impossible : {error}",
        "engine.driver_missing": "Playwright CLI introuvable. Installez Google Chrome, ou lancez : python -m playwright install chromium",
        "engine.stale_locks": "[SYSTEM] Verrou(s) de navigateur obsolète(s) effacé(s) : {names}",
        "engine.no_transition": "[!] Bouton de transition introuvable. Mise en pause.",
        "engine.accuracy_plan": "[ACCURACY PLAN] Cible : {accuracy}% -> {wrong}/{total} diapositive(s) seront volontairement ratées.",
        "engine.engine_stopped": "[FATAL] Le moteur s'est arrêté de manière inattendue : {message}",
        "engine.engine_stopped_after": "[FATAL] Le moteur s'est arrêté après {count} redémarrages automatiques : {message}",
        "engine.restart_hint": "[FATAL] Cliquez sur Redémarrer le moteur, ou exportez une archive de support depuis le menu.",
        "engine.connection_lost": "[ENGINE] Connexion au navigateur perdue ({message}). Redémarrage {count}/{max} dans {delay:g}s...",
        "engine.restart_requested": "[ENGINE] Redémarrage demandé. Ouverture d'une nouvelle session navigateur...",
        "engine.selector_ok": "[SEL] Ancres de page vérifiées.",
        "engine.selector_missing": "[SEL] Ancre de page manquante : {names}. La page GlobalExam a peut-être changé.",
        "notify.batch_title": "Lot terminé",
        "notify.batch_body": "Les {completed}/{target} activités sont terminées.",
        "notify.engine_title": "Moteur arrêté",
        "notify.engine_body": "Ouvrez OrbitAutoPilot et cliquez sur Redémarrer le moteur.",
        "notify.update_title": "Mise à jour prête",
        "notify.update_body": "OrbitAutoPilot v{version} va redémarrer.",
        "a11y.activities": "Curseur du nombre d'activités",
        "a11y.minutes": "Curseur des minutes par activité",
        "a11y.accuracy": "Curseur de précision visée",
        "a11y.auto_chain": "Interrupteur d'enchaînement des activités",
        "a11y.preset": "Préréglage des réglages",
        "a11y.start": "Démarrer ou reprendre la file d'activités",
        "a11y.pause": "Mettre la file d'activités en pause",
        "a11y.stealth": "Réduire ou agrandir le tableau de bord",
        "a11y.updates": "Interroger le manifeste de publication",
        "a11y.support": "Compresser les diagnostics et les journaux récents",
        "a11y.setup": "Vérifier et réparer la configuration locale",
        "a11y.restart": "Reconnecter le navigateur sans relancer l'application",
        "a11y.preferences": "Langue, notifications et canal de mise à jour",
        "a11y.history": "Ouvrir l'historique des lots terminés",
        "a11y.log": "Sortie en direct du moteur et des mises à jour",
        "a11y.progress": "Barre de progression du lot",
        "a11y.language": "Langue de l'interface",
        "menu.about": "À propos de {app} {version}",
        "menu.check_updates": "Vérifier les mises à jour…",
        "menu.restart": "Redémarrer le moteur",
        "menu.support": "Exporter l'archive de support…",
        "menu.history": "Historique des lots…",
        "menu.setup": "Lancer le diagnostic…",
        "menu.preferences": "Préférences…",
        "menu.hide": "Masquer {app}",
        "menu.quit": "Quitter {app}",
        "menu.automation": "Automatisation",
        "menu.start": "Démarrer / Reprendre",
        "menu.pause": "Pause",
        "menu.file": "Fichier",
        "menu.edit": "Édition",
        "menu.window": "Fenêtre",
        "menu.undo": "Annuler",
        "menu.redo": "Rétablir",
        "menu.cut": "Couper",
        "menu.copy": "Copier",
        "menu.paste": "Coller",
        "menu.select_all": "Tout sélectionner",
        "menu.minimize": "Réduire",
        "menu.zoom": "Agrandir",
        "menu.close": "Fermer la fenêtre",
        "menu.quit_plain": "Quitter",
    },
}


def set_language(language):
    """Switch the process-wide copy; unknown values keep the current language."""
    global _LANGUAGE
    value = str(language or "").strip().lower()
    if value in LANGUAGES:
        _LANGUAGE = value
    return _LANGUAGE


def get_language():
    """The language currently used by :func:`t`."""
    return _LANGUAGE


def normalise_language(value, default="auto"):
    """Return ``auto``/``en``/``fr`` from arbitrary settings data."""
    text = str(value or "").strip().lower()
    return text if text in ("auto",) + LANGUAGES else default


def system_language(runner=subprocess.run, environ=None, is_mac=None):
    """Best-effort macOS (AppleLanguages) or POSIX locale, as ``en`` or ``fr``."""
    environ = os.environ if environ is None else environ
    if is_mac is None:
        is_mac = hasattr(os, "uname") and os.uname().sysname == "Darwin"
    if is_mac:
        try:
            completed = runner(
                ["defaults", "read", "-g", "AppleLanguages"],
                capture_output=True,
                text=True,
                check=False,
            )
            output = getattr(completed, "stdout", "") or ""
        except (OSError, subprocess.SubprocessError):
            output = ""
        match = re.search(r'"([A-Za-z]{2})', output)
        if match:
            return "fr" if match.group(1).lower() == "fr" else "en"
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = str(environ.get(name) or "").strip().lower()
        if value.startswith("fr"):
            return "fr"
        if value.startswith("en"):
            return "en"
    # Windows often leaves LANG empty; the C locale still carries the UI language.
    try:
        language = locale.getlocale()[0] or ""
    except (ValueError, TypeError):
        language = ""
    return "fr" if str(language).lower().startswith("fr") else "en"


def resolve_language(setting, detected=None):
    """``auto`` follows the system; ``en``/``fr`` is an explicit choice."""
    choice = normalise_language(setting)
    if choice in LANGUAGES:
        return choice
    value = str(detected if detected is not None else system_language()).strip().lower()
    return "fr" if value.startswith("fr") else "en"


def translate(language, key, **kwargs):
    """Translate one key with substitutions, falling back safely."""
    language = language if language in LANGUAGES else DEFAULT_LANGUAGE
    template = CATALOG.get(language, {}).get(key)
    if template is None:
        template = CATALOG["en"].get(key)
    if template is None:
        return str(key)
    try:
        return template.format(**kwargs)
    except (KeyError, IndexError, ValueError):
        return template


def t(key, **kwargs):
    """Translate a key into the current language."""
    return translate(_LANGUAGE, key, **kwargs)


def available_languages():
    return LANGUAGES


def placeholders(text):
    """Placeholder names in a template, used to keep the catalog in sync."""
    return set(_PLACEHOLDER_RE.findall(str(text or "")))


def missing_keys(language):
    """Keys that exist in English but not in ``language`` (for tests)."""
    if language not in LANGUAGES:
        return set(CATALOG["en"])
    return set(CATALOG["en"]) - set(CATALOG[language])
