# OrbitAutoPilot release notes

## 3.7.42

### Français

Cette version corrige deux défauts signalés par le testeur Mac : l'alerte Discord d'un nouveau ticket de support n'arrivait pas, et un lot restait bloqué sur « Récupération de la page après un problème (3/5)... » à l'activité 21 sur 25.

- **Alerte Discord des tickets.** Le webhook est bien présent et valide dans l'application (salon et guilde corrects). Le POST vers Discord utilisait `urllib` sans magasin de certificats : dans l'application macOS figée, `urllib` utilise OpenSSL et non le Keychain, donc la connexion TLS échouait, et l'erreur était avalée. L'alerte utilise maintenant le paquet de certificats `certifi` inclus dans l'application (comme Supabase). Le webhook est aussi lu même si la clé Supabase échoue à la validation, et la comparaison des clés ignore la casse. Un webhook Discord est maintenant obligatoire pour construire une version : une version sans webhook ne peut plus passer en silence.
- **Journal de l'alerte Discord.** Chaque étape écrit une ligne `[DISCORD]` dans le journal : webhook absent, erreur de construction, envoi réussi avec le code HTTP, ou échec avec la raison (`OSError`, `http_error 401`, etc.). Une exception du notifieur est aussi écrite dans le journal au lieu d'être ignorée.
- **Fin d'activité reconnue.** La page de fin d'activité (« Activité suivante », « Voir mes résultats », « Terminer l'activité », « Fin de l'activité »...) est reconnue comme page de résultat même quand son bouton remplace « Valider ». Le bouton « Activité suivante » est utilisé quand « Retour au parcours » ne quitte pas la page.
- **Récupération en lot : rechargement complet.** Quand les 5 tentatives de récupération sont épuisées pendant un lot, le bot ne s'arrête plus : il recharge complètement la page (accueil puis parcours), efface le message « Récupération... » et continue jusqu'à la fin du lot. La pause et l'arrêt l'interrompent tout de suite. Le clic « Continuer » / « Reprendre » de l'activité en cours est aussi plus robuste (carte « EN COURS », bouton « Reprendre », lien d'activité).
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.42-windows-x64.zip` et `Global-Exam-Bot-3.7.42-macOS.dmg`.

### English

This release fixes two defects reported by the Mac tester: the Discord alert for a new support ticket did not arrive, and a batch stayed stuck on "Recovering the page after a problem (3/5)..." at activity 21 of 25.

- **Discord ticket alert.** The webhook is present and valid in the app (correct channel and guild). The Discord POST used `urllib` with no certificate store: in the frozen macOS app, `urllib` uses OpenSSL, not the Keychain, so the TLS connection failed and the error was swallowed. The alert now uses the `certifi` certificate bundle included in the app (the same one Supabase uses). The webhook is also read even when the Supabase key fails validation, and key matching ignores case. A Discord webhook is now required to build a release: a build without a webhook can no longer ship silently.
- **Discord alert log.** Each step writes a `[DISCORD]` line in the log: missing webhook, payload error, successful send with the HTTP code, or failure with the reason (`OSError`, `http_error 401`, and so on). An exception from the notifier is also written to the log instead of being ignored.
- **End-of-activity page detected.** The end-of-activity page ("Activité suivante", "Voir mes résultats", "Terminer l'activité", "Fin de l'activité"...) is detected as a result page even when its button replaces "Valider". The "Activité suivante" button is used when "Retour au parcours" does not leave the page.
- **Batch recovery: full page reload.** When the 5 recovery attempts are used up during a batch, the bot no longer stops: it does a full page reload (home, then parcours), clears the "Recovering..." status message and continues to the end of the batch. Pause and stop interrupt it at once. The "Continuer" / "Reprendre" click for the current activity is also stronger ("EN COURS" card, "Reprendre" button, activity link).
- **Planned release files.** `Global-Exam-Bot-3.7.42-windows-x64.zip` and `Global-Exam-Bot-3.7.42-macOS.dmg`.

## 3.7.41

### Français

Cette version corrige des défauts trouvés par un test réel du moteur sur le site GlobalExam, avec le parcours « Jeux vidéo ».

- **Choix de mots dans les phrases à trous.** Sur une diapositive « Choose the corresponding term(s) to fill in the blank(s) », le moteur comptait 11 « trous » au lieu des 3 vrais, prenait un trou pour une case de remise en ordre, recliquait sans fin les mêmes mots puis passait la question. Il utilise maintenant les vrais contenants du site (`user-answer-container` et `exam-answer-container`). Les 3 mots sont posés, validés et la diapositive avance.
- **Remise en ordre des mots.** La phrase à reconstituer n'est plus confondue avec une phrase à trous : les mots sont posés dans l'ordre, la diapositive est validée.
- **Fenêtre de cookies.** La fenêtre de consentement Didomi (« OK pour moi ») bloquait parfois le bouton Valider et faisait passer une question. Le moteur essaie maintenant le fermeur général de fenêtres avant d'abandonner.
- **Test réel réutilisable.** `scripts/live_test.py` lance le vrai moteur, sans interface, sur le vrai site. Le mot de passe se lit dans `GLOBALEXAM_EMAIL` / `GLOBALEXAM_PASSWORD` ou dans le fichier `.live_test.env` ignoré par Git. Le script écrit un rapport JSON sans identifiants.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.41-windows-x64.zip` et `Global-Exam-Bot-3.7.41-macOS.dmg`.

### English

This release fixes defects found by a real live test of the engine on the GlobalExam site, with the "Jeux vidéo" parcours.

- **Word choice in gap-fill sentences.** On a "Choose the corresponding term(s) to fill in the blank(s)" slide, the engine counted 11 "blanks" instead of the 3 real ones, took one blank for a word-order box, clicked the same words again and again and then skipped the question. It now uses the real site containers (`user-answer-container` and `exam-answer-container`). The 3 words are placed, validated and the slide advances.
- **Word ordering.** The sentence to rebuild is no longer confused with a gap-fill sentence: the words are placed in order and the slide is validated.
- **Cookie dialog.** The Didomi consent dialog ("OK pour moi") sometimes blocked the Valider button and made the bot skip a question. The engine now tries the general pop-up closer before giving up.
- **Rerunnable live test.** `scripts/live_test.py` drives the real engine, headless, against the real site. The password is read from `GLOBALEXAM_EMAIL` / `GLOBALEXAM_PASSWORD` or from the git-ignored `.live_test.env` file. The script writes a JSON report with no credentials.
- **Planned release files.** `Global-Exam-Bot-3.7.41-windows-x64.zip` and `Global-Exam-Bot-3.7.41-macOS.dmg`.

## 3.7.40

### Français

Cette version corrige des défauts trouvés pendant une revue du code : la reprise d'un lot garde le score, la page de résultat reconnue par son texte est bien fermée, le parcours terminé donne une raison claire, le support ne contient plus le texte des réponses, la session reste lisible après une connexion sur un autre identifiant machine, le bandeau de renouvellement et la colonne licence montrent le même nombre de jours, et Setup affiche la vraie version installée. Tout reste gratuit, sans migration de base de données et sans nouvelle fenêtre. Les correctifs de la 3.7.39, 3.7.38, 3.7.37, 3.7.36, 3.7.35, 3.7.34, 3.7.33, 3.7.32, 3.7.31, 3.7.30, 3.7.29 et 3.7.28 restent en place. Le Cadran ne change pas.

- **Parcours terminé.** Quand toutes les activités du parcours sont déjà terminées ou verrouillées, le bot le dit tout de suite (« Every activity in the active parcours is already DONE. ») au lieu de cliquer une ligne terminée pendant 25 secondes puis d'échouer cinq fois.
- **Reprise d'un lot.** Une pause puis Démarrer, ou une reconnexion, dans le même lot garde le score, les réponses comptées et l'heure de début. Un objectif de score Farm n'est plus remis à zéro.
- **Fin de lot.** Le dernier événement de progression montre le bon total (25 / 25 au lieu de 0 / 25) et le bon nom d'activité.
- **Page de resultat reconnue par son texte.** La fenêtre « Passer à la suite » est fermée même quand l'adresse ressemble encore à une activité.
- **Reprise d'une diapositive avancée.** La reprise d'une activité de plus de 60 questions ne s'arrête plus au clic 60.
- **Temps restant.** Le temps restant affiche compte la pause entre les questions pour chaque question de l'activité.
- **Support.** Le fichier journal du paquet de support masque maintenant le texte des réponses et des options.
- **Session.** Après une connexion sur un autre identifiant machine (adresse MAC ou UUID), l'application retrouve la session enregistrée au lancement suivant.
- **Jours restants.** Le bandeau de renouvellement et la colonne licence utilisent la date de fin : ils montrent le même nombre de jours.
- **Licence refusee.** Toute licence refusée avant un lot met le badge LIC en erreur. Le démarrage 24-7 affiche le message clair pour « deux ordinateurs » et « nouvel ordinateur » au lieu de demander le mot de passe. Un état de licence inconnu n'est plus affiché comme actif.
- **Setup.** L'application Setup affiche la version installée (3.7.40) au lieu de 3.5.9.
- **Mise à jour.** Si deux sources de manifeste portent la même version, l'installateur prend celle qui contient le fichier pour cet ordinateur. Une mise à jour ratée ne supprime plus l'ancienne application portant l'ancien nom.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.40-windows-x64.zip` et `Global-Exam-Bot-3.7.40-macOS.dmg`.

### English

This release fixes defects found in a code review: a batch resume keeps the score, a result page recognised by its text is dismissed, a finished parcours gives a clear reason, the support bundle no longer contains answer text, the session stays readable after a login that matched another machine fingerprint, the renewal banner and the licence column show the same days left, and Setup shows the real installed version. Everything stays free, with no database migration and no new window. The 3.7.39, 3.7.38, 3.7.37, 3.7.36, 3.7.35, 3.7.34, 3.7.33, 3.7.32, 3.7.31, 3.7.30, 3.7.29 and 3.7.28 fixes remain in place. The Cadran does not change.

- **Finished parcours.** When every activity in the parcours is already DONE or LOCKED, the bot says so at once ("Every activity in the active parcours is already DONE.") instead of clicking a DONE row for 25 seconds and then failing five times.
- **Batch resume.** A pause then Start, or a reconnect, in the same batch keeps the score, the counted answers and the start time. A Farm score target is no longer reset to zero.
- **Batch end.** The last progress event shows the right numbers (25 / 25 instead of 0 / 25) and the right activity name.
- **Result page recognised by its text.** The "Passer a la suite" guide pop-in is dismissed even when the address still looks like an activity.
- **Resume on a late slide.** Resuming an activity with more than 60 questions no longer stops at click 60.
- **Time left.** The remaining-time label now counts the pause between questions for each question of the activity.
- **Support.** The log file in the support bundle now masks answer and option text.
- **Session.** After a login that matched another machine fingerprint (MAC address or UUID), the app finds the saved session at the next launch.
- **Days left.** The renewal banner and the licence column use the end date: they show the same number of days.
- **Refused licence.** Every licence refused before a batch sets the LIC badge to error. The 24-7 start shows the clear "two computers" and "new computer" messages instead of asking for the password. An unknown licence state is no longer shown as active.
- **Setup.** The Setup app shows the installed version (3.7.40) instead of 3.5.9.
- **Update.** When two manifest sources carry the same version, the installer picks the one with the build for this computer. A failed update no longer removes the old app that still carries the old name. The Gist manifest now gets the final manifest with the macOS DMG, the "notarized" flag reports the real Apple notarization, and the arm64 DMG smoke test runs on an available GitHub runner.
- **Planned release files.** `Global-Exam-Bot-3.7.40-windows-x64.zip` and `Global-Exam-Bot-3.7.40-macOS.dmg`.

## 3.7.39

### Français

Cette version corrige la récupération d'un lot qui ne trouve pas d'activité : chaque nouvelle tentative recharge maintenant la page du parcours avant de réessayer, et un lot Farm garde ses limites quand le navigateur se reconnecte. Les correctifs de la 3.7.38 (enchaînement des activités et temps par activité modifié), 3.7.37 (fenêtre de mise à jour à chaque lancement), 3.7.36, 3.7.35, 3.7.34, 3.7.33, 3.7.32, 3.7.31, 3.7.30, 3.7.29 et 3.7.28 restent en place. Le Cadran ne change pas.

- **Récupération de la page après un problème.** Quand le bot ne peut pas ouvrir l'activité au démarrage ou à la reprise d'un lot, il affiche « Récupération de la page après un problème (1/5)... ». Chaque nouvelle tentative recharge maintenant la page du parcours (rechargement ou retour au parcours, fermeture des pop-ups, reconnexion du compte si besoin) avant de réessayer. Cause : la récupération fermait seulement les pop-ups ; une page de parcours mal chargée restait identique pendant les 5 tentatives, puis le lot s'arrêtait. Une pause manuelle arrête aussi la récupération tout de suite. Après 5 tentatives, le lot s'arrête avec la raison claire « Lot arrêté : l'activité ne s'est pas ouverte » et la ligne `[BATCH STOP]` dans le journal.
- **Lot Farm après reconnexion.** Si le navigateur se reconnecte pendant un lot Farm, la reprise garde les limites Farm (nombre d'activités, score, temps par activité) et le nombre d'activités du lot. Cause : la reprise après reconnexion passait par un démarrage normal qui effaçait les limites Farm.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.39-windows-x64.zip` et `Global-Exam-Bot-3.7.39-macOS.dmg`.

### English

This release fixes the recovery of a batch that cannot open an activity: each new try now reloads the parcours page before it retries, and a Farm batch keeps its limits when the browser reconnects. The 3.7.38 fixes (activity chaining and changed time per activity), 3.7.37 fix (update popup at every launch), 3.7.36, 3.7.35, 3.7.34, 3.7.33, 3.7.32, 3.7.31, 3.7.30, 3.7.29 and 3.7.28 fixes remain in place. The Cadran does not change.

- **Recovering the page after a problem.** When the bot cannot open the activity at batch start or resume, it shows "Recovering the page after a problem (1/5)...". Each new try now reloads the parcours page (reload or return to the parcours, close pop-ups, sign in again if needed) before it retries. Cause: the recovery only closed pop-ups; a badly loaded parcours page stayed the same for all 5 tries, then the batch stopped. A manual pause now stops the recovery at once. After 5 tries, the batch stops with the clear reason "Batch stopped: the activity did not open" and the `[BATCH STOP]` line in the log.
- **Farm batch after a reconnect.** When the browser reconnects during a Farm batch, the resume keeps the Farm limits (activity count, score, time per activity) and the activity count of the batch. Cause: the resume after a reconnect went through a normal start that cleared the Farm limits.
- **Planned release files.** `Global-Exam-Bot-3.7.39-windows-x64.zip` and `Global-Exam-Bot-3.7.39-macOS.dmg`.

## 3.7.38

### Français

Cette version corrige deux bugs d'un lot Farm sur macOS et Windows : le lot passe maintenant tout seul à l'activité suivante, et un changement du temps par activité s'applique pendant le lot. Les correctifs de la 3.7.37 (fenêtre de mise à jour à chaque lancement), 3.7.36, 3.7.35, 3.7.34, 3.7.33, 3.7.32, 3.7.31, 3.7.30, 3.7.29 et 3.7.28 restent en place.

- **Le lot enchaîne les activités.** Un lot Farm avec plusieurs activités ouvre l'activité suivante sans nouveau clic sur **Démarrer le lot**. Le lot s'arrête seulement quand le nombre d'activités est atteint, quand le score est atteint, quand la durée limite est atteinte ou quand vous cliquez sur **Arrêter**. Cause : la 3.7.35 excluait l'activité terminée par son titre ; quand plusieurs activités du parcours ont le même titre, toutes les activités restantes étaient exclues et le lot se mettait en pause. Maintenant, le titre n'exclut une activité que s'il reste une autre activité à ouvrir ; l'activité comptée reste toujours exclue par son identifiant.
- **Temps par activité modifié pendant le lot.** Si vous changez le **Temps par activité (minutes)** pendant un lot Farm, la nouvelle valeur s'applique tout de suite et à l'activité suivante, sans nouveau clic sur **Démarrer le lot**. Le journal affiche « Temps par activité changé à … min ». Le nombre d'activités choisi au départ ne change pas. Cause : la valeur n'était lue qu'au démarrage du lot.
- **Chargement lent du parcours.** Entre deux activités, le bot utilise la même patience qu'au démarrage du lot avant de se mettre en pause.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.38-windows-x64.zip` et `Global-Exam-Bot-3.7.38-macOS.dmg`.

### English

This release fixes two Farm batch bugs on macOS and Windows: the batch now moves to the next activity by itself, and a changed time per activity applies during the batch. The 3.7.37 fix (update popup at every launch), 3.7.36, 3.7.35, 3.7.34, 3.7.33, 3.7.32, 3.7.31, 3.7.30, 3.7.29 and 3.7.28 fixes remain in place.

- **The batch chains activities.** A Farm batch with several activities opens the next activity without a new click on **Start batch**. The batch stops only when the activity count is reached, the score is reached, the time limit is reached or you click **Stop**. Cause: 3.7.35 excluded the finished activity by its title; when several activities of the parcours share the same title, every remaining activity was excluded and the batch paused. Now a title excludes an activity only while another activity stays available; the counted activity is still always excluded by its id.
- **Time per activity changed during the batch.** If you change **Time per activity (minutes)** during a Farm batch, the new value applies at once and to the next activity, without a new click on **Start batch**. The log shows "Time per activity changed to ... min". The activity count chosen at start does not change. Cause: the value was read only when the batch started.
- **Slow parcours load.** Between two activities, the bot uses the same patience as at batch start before it pauses.
- **Planned release files.** `Global-Exam-Bot-3.7.38-windows-x64.zip` and `Global-Exam-Bot-3.7.38-macOS.dmg`.

## 3.7.37

### Français

Cette version fait revenir la fenêtre de mise à jour à chaque lancement tant que la nouvelle version n'est pas installée. Tout reste gratuit, sans migration de base de données et sans nouvelle fenêtre. Les correctifs de la 3.7.36, 3.7.35, 3.7.34, 3.7.33, 3.7.32, 3.7.31, 3.7.30, 3.7.29 et 3.7.28 restent en place.

- **Fenêtre à chaque lancement.** Si une version plus récente est publiée, la fenêtre **Mettre à jour maintenant / Plus tard** s'ouvre à chaque démarrage de l'application, sous Windows comme sous macOS. **Plus tard** ferme la fenêtre pour ce lancement seulement ; elle revient au lancement suivant. Une ancienne mémoire de 24 heures enregistrée par une version précédente ne cache plus la fenêtre.
- **Rien ne s'installe seul.** La mise à jour ne démarre que quand vous cliquez sur **Mettre à jour maintenant**. Une fois la nouvelle version installée, la version publiée et la version utilisée sont égales et la fenêtre ne s'ouvre plus.
- **Démarrage non bloqué.** La vérification de la version se fait en arrière-plan, quelques secondes après l'ouverture. Si la connexion est lente ou coupée, l'application démarre normalement et la fenêtre n'apparaît que si la vérification trouve une version plus récente.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.37-windows-x64.zip` et `Global-Exam-Bot-3.7.37-macOS.dmg`.

### English

This release shows the update popup again at every launch until the new version is installed. Everything stays free, with no database migration and no new window. The 3.7.36, 3.7.35, 3.7.34, 3.7.33, 3.7.32, 3.7.31, 3.7.30, 3.7.29 and 3.7.28 fixes remain in place.

- **Popup at every launch.** When a newer version is published, the **Update now / Later** popup opens at each app launch, on Windows and on macOS. **Later** closes the popup for this launch only; it comes back at the next launch. An old 24-hour memory saved by a previous version no longer hides the popup.
- **Nothing installs by itself.** The update starts only when you click **Update now**. Once the new version is installed, the published version and the running version are equal and the popup no longer opens.
- **Start is not blocked.** The version check runs in the background, a few seconds after the window opens. If the connection is slow or offline, the app starts normally and the popup appears only when the check finds a newer version.
- **Planned release files.** `Global-Exam-Bot-3.7.37-windows-x64.zip` and `Global-Exam-Bot-3.7.37-macOS.dmg`.

## 3.7.36

### Français

Cette version rend clair le refus d'une deuxième copie et confirme la reprise d'un lot enregistré par une ancienne version. Tout reste gratuit, sans migration de base de données et sans nouvelle fenêtre. Les correctifs de la 3.7.35 (page de résultat débloquée, même activité non relancée), 3.7.34, 3.7.33, 3.7.32, 3.7.31, 3.7.30, 3.7.29 et 3.7.28 restent en place.

- **Deuxième copie.** Une seule copie tourne à la fois. Si une autre copie est déjà ouverte (par exemple la copie 24-7), la deuxième s'arrête tout de suite et affiche maintenant un message clair dans une fenêtre : « Global Exam Bot est déjà ouvert ». Le journal dit aussi « Global Exam Bot » au lieu d'OrbitAutoPilot. Deux copies ne peuvent donc pas se disputer le lot ni le profil du navigateur.
- **Ancien lot enregistré.** Un lot enregistré par une version plus ancienne (par exemple la 3.7.26, sans la liste des activités comptées) se reprend sans problème : l'activité terminée est reconnue par son adresse de résultat et n'est pas rouverte. Un lot arrêté au milieu d'une activité reprend cette activité.
- **Google Chrome.** Le repli sur Google Chrome quand Chromium n'est pas installé reste pris en charge, comme avant.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.36-windows-x64.zip` et `Global-Exam-Bot-3.7.36-macOS.dmg`.

### English

This release makes the refusal of a second copy clear and confirms the resume of a saved batch written by an older version. Everything stays free, with no database migration and no new window. The 3.7.35 fixes (result page unblocked, same activity not reopened), 3.7.34, 3.7.33, 3.7.32, 3.7.31, 3.7.30, 3.7.29 and 3.7.28 remain in place.

- **Second copy.** Only one copy runs at a time. If another copy is already open (for example the 24-7 copy), the second one stops at once and now shows a clear message in a window: "Global Exam Bot is already open". The log also says "Global Exam Bot" instead of OrbitAutoPilot. Two copies cannot fight over the batch or the browser profile.
- **Old saved batch.** A batch saved by an older version (for example 3.7.26, without the counted-activity list) resumes normally: the finished activity is recognized by its result address and is not reopened. A batch stopped in the middle of an activity resumes that activity.
- **Google Chrome.** The fallback to Google Chrome when Chromium is not installed stays supported, as before.
- **Planned release files.** `Global-Exam-Bot-3.7.36-windows-x64.zip` and `Global-Exam-Bot-3.7.36-macOS.dmg`.

## 3.7.35

### Français

Cette version corrige le blocage sur la page de résultat et la même activité relancée en boucle. Tout reste gratuit, sans migration de base de données et sans nouvelle fenêtre. Les correctifs de la 3.7.34 (temps du Farm par activité, temps total affiché), 3.7.33 (mise à jour Mac comme Windows), 3.7.32, 3.7.31, 3.7.30, 3.7.29 et 3.7.28 restent en place. Les lots normaux, le planificateur et le Farm fonctionnent de la même façon sous Windows et macOS.

- **Page de résultat débloquée.** Après « Bravo pour ce résultat ! », le bot quitte toujours la page : il clique sur « Passer à la suite », puis sur « Retour au parcours », et ouvre l'activité suivante. Une page de résultat reconnue par son texte, même si l'adresse ressemble encore à une activité, n'est plus traitée comme une activité. Le bot ne reste plus bloqué sur cette page et ne relance plus la même activité.
- **Même activité relancée.** Le bot retient les activités déjà comptées dans le lot (y compris après un arrêt ou un redémarrage) et ne les rouvre plus depuis le parcours. Une activité terminée mais encore marquée « En cours » sur le site est donc ignorée au profit de la suivante. Cela vaut aussi quand la limite de temps du Farm est atteinte.
- **État enregistré.** Le fichier de lot garde la liste des activités comptées. Les anciens fichiers sans cette liste restent lisibles.
- **Tests.** Texte de résultat sur une adresse d'activité, parcours qui renvoie la même activité, reprise avec une page de résultat déjà comptée, et état de lot.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.35-windows-x64.zip` et `Global-Exam-Bot-3.7.35-macOS.dmg`.

### English

This release fixes the stop on the result page and the same activity reopened in a loop. Everything stays free, with no database migration and no new window. The 3.7.34 fixes (Farm time per activity and total time shown), 3.7.33 fix (Mac update like Windows), 3.7.32, 3.7.31, 3.7.30, 3.7.29 and 3.7.28 remain in place. Normal batches, the planner and Farm work the same way on Windows and macOS.

- **Result page unblocked.** After "Bravo pour ce résultat !", the bot always leaves the page: it clicks "Passer à la suite", then "Retour au parcours", and opens the next activity. A result page recognized by its text, even when the address still looks like an activity, is no longer treated as an activity. The bot no longer stays stuck on this page and no longer restarts the same activity.
- **Same activity reopened.** The bot remembers the activities already counted in the batch (including after a stop or a restart) and never reopens them from the parcours. A finished activity that the site still shows as in progress is skipped for the next one. This also applies when the Farm time limit is reached.
- **Saved state.** The batch file keeps the list of counted activities. Older files without this list still load.
- **Tests.** Result text at an activity address, a parcours that returns the same activity, a resume with a result page already counted, and the batch state.
- **Planned release files.** `Global-Exam-Bot-3.7.35-windows-x64.zip` and `Global-Exam-Bot-3.7.35-macOS.dmg`.

## 3.7.34

### Français

Cette version corrige le temps du Farm : le temps choisi est maintenant une limite pour chaque activité, et non plus une limite pour tout le lot. Tout reste gratuit, sans migration de base de données et sans nouvelle fenêtre. Les correctifs de la 3.7.33 (mise à jour Mac comme Windows), 3.7.32 (une question passée compte comme une mauvaise réponse), 3.7.31 (le lot ne s'arrête plus tout seul), 3.7.30 (questions d'association, « Passer » pour un type inconnu), 3.7.29 (récupération automatique, journal clair) et 3.7.28 (toutes les tuiles de mots placées avant « Terminer ») restent en place. Les lots normaux et le planificateur ne changent pas.

- **Le temps est par activité.** Le champ « Temps par activité (minutes) » s'applique à chaque activité. Par exemple, 5 activités avec 30 minutes : le bot travaille jusqu'à 30 minutes sur une activité, puis ouvre l'activité suivante. Le lot ne s'arrête plus après 30 minutes au total.
- **Limite atteinte sur une activité.** Quand le temps d'une activité est écoulé, le journal écrit une ligne « Limite de temps atteinte pour cette activité », l'activité compte comme une activité du lot, et le bot ouvre l'activité suivante depuis le parcours. Le lot s'arrête quand le nombre d'activités ou l'objectif de score est atteint.
- **Temps total affiché.** L'onglet Farm affiche le temps total prévu, calculé avec ce qui est saisi : nombre d'activités × temps par activité (par exemple « Temps total : 5 × 30 min par activité = 2 h 30 min »). L'affichage reste compact et fonctionne en français et en anglais, avec des grands nombres sans débordement.
- **Suivi du temps.** La ligne de temps montre le temps de l'activité en cours par rapport à la limite de cette activité.
- **Tests.** Calcul du temps par activité et du temps total, texte total en français et en anglais, limite de temps respectée sur une activité simulée qui passe à l'activité suivante, et vérification que les lots normaux et le planificateur ne changent pas.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.34-windows-x64.zip` et `Global-Exam-Bot-3.7.34-macOS.dmg`.

### English

This release fixes the Farm time field: the chosen time is now a limit for each activity, not a limit for the whole batch. Everything stays free, with no database migration and no new window. The 3.7.33 fixes (Mac update like Windows), 3.7.32 fix (a skipped question counts as a wrong answer), 3.7.31 fix (the batch no longer stops by itself), 3.7.30 fixes (matching questions, "Passer" for an unknown type), 3.7.29 fixes (automatic recovery and clear stop logs) and 3.7.28 fix (all word tiles placed before "Terminer") remain in place. Normal batches and the planner do not change.

- **Time is per activity.** The "Time per activity (minutes)" field applies to each activity. For example, 5 activities with 30 minutes: the bot works up to 30 minutes on one activity, then opens the next activity. The batch no longer stops after 30 minutes in total.
- **Activity time limit reached.** When an activity reaches its time limit, the log writes one line, "Time limit reached for this activity", the activity counts as one activity of the batch, and the bot opens the next activity from the parcours. The batch stops when the activity count or the score target is reached.
- **Total time shown.** The Farm tab shows the planned total time, computed from the typed values: activity count × time per activity (for example "Total time: 5 × 30 min per activity = 2 h 30 min"). The display stays compact, works in French and English, and handles large numbers without overflow.
- **Time tracking.** The time row shows the current activity time against the limit for that activity.
- **Tests.** Per-activity time and total time calculation, total text in French and English, the time limit on a simulated activity that moves to the next activity, and a check that normal batches and the planner do not change.
- **Planned release files.** `Global-Exam-Bot-3.7.34-windows-x64.zip` and `Global-Exam-Bot-3.7.34-macOS.dmg`.

## 3.7.33

### Français

Cette version fait en sorte que l'application Mac se mette à jour exactement comme la version Windows. Tout reste gratuit, sans migration de base de données et sans nouvelle fenêtre. Les correctifs de la 3.7.32 (une question passée compte comme une mauvaise réponse), de la 3.7.31 (le lot ne s'arrête plus tout seul), de la 3.7.30 (questions d'association, « Passer » pour un type inconnu), de la 3.7.29 (récupération automatique, journal clair) et de la 3.7.28 (toutes les tuiles de mots placées avant « Terminer ») restent en place. Le code de mise à jour Windows ne change pas.

- **Vérification de la version.** L'application Mac lit le manifeste publié sur GitHub (`releases/latest/download/manifest.json`) après la connexion, comme la version Windows. Si une version plus récente existe, la même fenêtre propose **Mettre à jour maintenant** ou **Plus tard** (report de 24 heures). Rien ne s'installe sans votre accord.
- **Installation sans Terminal.** Après **Mettre à jour maintenant**, l'application télécharge le DMG, vérifie l'empreinte SHA-256, extrait la nouvelle application et lance un assistant détaché sans fenêtre Terminal. L'application continue de fonctionner pendant le téléchargement. Le redémarrage attend la fin d'un lot en cours.
- **Remplacement dans `/Applications`.** L'assistant remplace l'ancienne application installée dans `/Applications` (ou `~/Applications` si `/Applications` n'est pas accessible en écriture), supprime les anciens bundles, les sauvegardes `.previous` et les dossiers temporaires, retire l'attribut de quarantaine, puis rouvre l'application.
- **Même départ que Windows.** Si vous ouvrez l'application directement depuis le DMG, Téléchargements ou le Bureau, elle s'installe elle-même dans `/Applications` (ou `~/Applications`), remplace l'ancienne copie, supprime les anciens bundles et redémarre depuis cet emplacement. Comme sous Windows, l'application ne reste donc pas bloquée sur une copie temporaire ou en lecture seule.
- **Contrôle après redémarrage.** L'assistant Mac vérifie que la nouvelle application reste ouverte, comme l'assistant Windows vérifie que le nouvel exe démarre. Si la nouvelle version s'arrête au démarrage, l'ancienne version est remise en place et rouverte, et l'application affiche un message clair avec le lien de téléchargement.
- **Tests.** Relayage de l'installation macOS vers `/Applications` (remplacement, copie plus récente conservée, échec sans perte), assistant Mac avec nouvelle application stable puis arrêtée au démarrage, manifeste et fenêtre de mise à jour, et vérification que l'assistant Windows reste inchangé.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.33-windows-x64.zip` et `Global-Exam-Bot-3.7.33-macOS.dmg`.

### English

This release makes the Mac app update itself in the same way as the Windows build. Everything stays free, with no database migration and no new window. The 3.7.32 fix (a skipped question counts as a wrong answer), the 3.7.31 fix (the batch no longer stops by itself), the 3.7.30 fixes (matching questions, "Passer" for an unknown type), the 3.7.29 fixes (automatic recovery and clear stop logs) and the 3.7.28 fix (all word tiles placed before "Terminer") remain in place. The Windows update code does not change.

- **Version check.** The Mac app reads the published GitHub manifest (`releases/latest/download/manifest.json`) after sign-in, like the Windows build. When a newer version exists, the same popup offers **Update now** or **Later** (24-hour snooze). Nothing installs without your choice.
- **Install without a Terminal window.** After **Update now**, the app downloads the DMG, checks the SHA-256 digest, extracts the new app and starts a detached helper with no Terminal window. The app keeps working during the download. The restart waits until a running batch ends.
- **Replace the copy in `/Applications`.** The helper replaces the installed app in `/Applications` (or `~/Applications` when `/Applications` is not writable), removes old bundles, `.previous` backups and staging folders, clears the quarantine flag and reopens the app.
- **Same start as Windows.** When you open the app straight from the DMG, Downloads or the Desktop, it installs itself in `/Applications` (or `~/Applications`), replaces the old copy, removes old bundles and restarts from that folder. Like on Windows, the app is not left on a temporary or read-only copy.
- **Check after restart.** The Mac helper checks that the new app stays running, like the Windows helper checks that the new exe starts. If the new version exits during startup, the previous version is put back and reopened, and the app shows a clear message with the download link.
- **Tests.** macOS install relocation to `/Applications` (replacement, newer copy kept, failure without loss), Mac helper with a stable new app and with a new app that exits at startup, manifest and update popup, and a check that the Windows helper stays unchanged.
- **Planned release files.** `Global-Exam-Bot-3.7.33-windows-x64.zip` and `Global-Exam-Bot-3.7.33-macOS.dmg`.

## 3.7.32

### Français

Cette version compte chaque question passée comme une mauvaise réponse dans le plan de précision du lot. Tout reste gratuit, sans migration de base de données et sans nouvelle fenêtre. Les correctifs de la 3.7.31 (le lot ne s'arrête plus tout seul), de la 3.7.30 (questions d'association, « Passer » pour un type inconnu), de la 3.7.29 (récupération automatique, journal clair) et de la 3.7.28 (toutes les tuiles de mots placées avant « Terminer ») restent en place.

- **Une question passée compte comme une mauvaise réponse.** Quand le bot clique « Passer » (ou « Suivant ») sur une question qu'il ne peut pas répondre, la question compte comme une mauvaise réponse dans l'activité. Le journal écrit une ligne « Question passée comptée comme mauvaise réponse » avec le total de l'activité.
- **Le mode erreur volontaire tient compte des questions passées.** La précision visée (75 % à 95 %) fait rater volontairement quelques diapositives. Chaque question passée utilise une place de ce budget : quand les questions passées remplissent déjà le nombre de fautes prévu, le bot ne rate plus aucune autre diapositive exprès. Il répond correctement aux diapositives suivantes.
- **Cause.** Le plan de précision choisissait ses diapositives ratées uniquement par numéro de position. Les questions passées n'étaient pas comptées, donc le bot pouvait passer une question puis rater en plus une autre diapositive exprès, avec plus de fautes que la cible.
- **Règle.** Pour chaque activité, le bot calcule le nombre de fautes permis : total des diapositives × (1 − précision visée / 100), arrondi. Les questions passées et les erreurs volontaires partagent ce nombre. Le bot ne rate une diapositive prévue que si le total des fautes déjà faites est sous ce nombre.
- **Tests.** De bout en bout sur une activité simulée : une question inconnue est passée, elle compte comme une faute, puis le plan n'ajoute plus d'erreur volontaire quand le budget est utilisé.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.32-windows-x64.zip` et `Global-Exam-Bot-3.7.32-macOS.dmg`.

### English

This release counts each skipped question as a wrong answer in the batch accuracy plan. Everything stays free, with no database migration and no new window. The 3.7.31 fixes (the batch no longer stops by itself), the 3.7.30 fixes (matching questions, "Passer" for an unknown type), the 3.7.29 fixes (automatic recovery and clear stop logs) and the 3.7.28 fix (all word tiles placed before "Terminer") remain in place.

- **A skipped question counts as a wrong answer.** When the bot clicks "Passer" (or "Suivant") on a question it cannot answer, the question counts as a wrong answer in the activity. The log writes one line, "Skipped question counted as a wrong answer", with the activity total.
- **The intentional error mode accounts for skipped questions.** Target accuracy (75% to 95%) makes the bot miss a few slides on purpose. Each skipped question uses one slot of that budget: when skipped questions already fill the planned number of wrong answers, the bot stops missing other slides on purpose. It answers the next slides correctly.
- **Cause.** The accuracy plan picked its wrong slides by position number only. Skipped questions were not counted, so the bot could skip a question and also miss another slide on purpose, with more wrong answers than the target.
- **Rule.** For each activity, the bot computes the allowed number of wrong answers: total slides × (1 − target accuracy / 100), rounded. Skipped questions and intentional errors share that number. The bot misses a planned slide only while the number of wrong answers already made is below that number.
- **Tests.** End to end on a simulated activity: an unknown question is skipped, it counts as a wrong answer, and the plan adds no more intentional errors when the budget is used.
- **Planned release files.** `Global-Exam-Bot-3.7.32-windows-x64.zip` and `Global-Exam-Bot-3.7.32-macOS.dmg`.

## 3.7.31

### Français

Cette version corrige le bot qui répondait à une seule question puis arrêtait le lot. Tout reste gratuit, sans migration de base de données et sans nouvelle fenêtre. Les correctifs de la 3.7.30 (questions d'association, « Passer » pour un type inconnu), de la 3.7.29 (récupération automatique, journal clair) et de la 3.7.28 (toutes les tuiles de mots placées avant « Terminer ») restent en place.

- **Une question ne peut plus arrêter le lot.** Quand une question ne peut pas être répondue ou validée (type inconnu, association incomplète, mots restés dans la réserve, bouton Valider sans effet), le bot clique « Passer » (ou « Suivant ») et passe à la question suivante. Il n'arrête le lot que sur demande, à la fin de l'activité, ou sur un vrai blocage de la page après plusieurs essais.
- **Diapositive bloquée après validation.** Si la page reste sur une question déjà marquée comme répondue, le bot s'en aperçoit en quelques secondes et la retraite au lieu d'attendre le chien de garde.
- **Nouvelle question reconnue même si le numéro JSON retarde.** Le bot lit aussi le compteur visible (« 2/12 ») et le texte de la question. Un changement de question compte comme un progrès pour la validation et pour le chien de garde.
- **Une seule ligne pour diagnostiquer un arrêt.** Quand le lot s'arrête, une ligne `[BATCH STOP]` donne la raison, le numéro de question, l'URL et l'état de la page (boutons visibles, champs de réponse, association, page de résultat).
- **Cause.** Plusieurs chemins arrêtaient le lot pour une seule question : une réponse non enregistrée, un bouton Valider sans effet ou des contrôles modifiés déclenchaient l'arrêt après trois essais de récupération. De plus, après une validation, le bot refusait de retraiter la même diapositive ; si le numéro de question du JSON retardait ou si la page revenait sur la question précédente, il attendait puis s'arrêtait.
- **Tests de bout en bout.** Le flux complet est testé sur une activité simulée : question d'association, question à choix unique, type inconnu, puis page de résultat, sans arrêt du lot.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.31-windows-x64.zip` et `Global-Exam-Bot-3.7.31-macOS.dmg`.

### English

This release fixes the bot that answered one question and then stopped the batch. Everything stays free, with no database migration and no new window. The 3.7.30 fixes (matching questions, "Passer" for an unknown type), the 3.7.29 fixes (automatic recovery and clear stop logs) and the 3.7.28 fix (all word tiles placed before "Terminer") remain in place.

- **One question can no longer stop the batch.** When a question cannot be answered or validated (unknown type, incomplete matching, words left in the pool, Valider button with no effect), the bot clicks "Passer" (or "Suivant") and goes to the next question. It stops the batch only on request, at the end of the activity, or on a real page block after several tries.
- **Slide stuck after validation.** When the page stays on a question already marked as answered, the bot notices within seconds and handles it again instead of waiting for the watchdog.
- **New question seen even when the JSON number lags.** The bot also reads the visible counter ("2/12") and the question text. A new question counts as progress for validation and for the watchdog.
- **One line to diagnose a stop.** When the batch stops, one `[BATCH STOP]` line gives the reason, the question number, the URL and the page state (visible controls, answer controls, matching layout, result page).
- **Cause.** Several paths stopped the batch for a single question: an unregistered answer, a Valider button with no effect or changed controls triggered a stop after three recovery tries. Also, after a validation the bot refused to handle the same slide again; when the question number in the JSON lagged or the page returned to the previous question, it waited and then stopped.
- **End-to-end tests.** The full flow is tested on a simulated activity: matching question, single choice question, unknown type, then the result page, with no batch stop.
- **Planned release files.** `Global-Exam-Bot-3.7.31-windows-x64.zip` and `Global-Exam-Bot-3.7.31-macOS.dmg`.

## 3.7.30

### Français

Cette version corrige le bot qui se figeait sur les questions « Associer les phrases » (par exemple « Match the phrases to create a logical sentence: » à la question 1/12 de l'activité User Interface). Tout reste gratuit, sans migration de base de données et sans nouvelle fenêtre. Les correctifs de la 3.7.29 (récupération automatique, journal clair) et de la 3.7.28 (toutes les tuiles de mots placées avant « Terminer ») restent en place.

- **Questions d'association répondues.** Le bot lit les phrases de gauche, les cases en pointillés et les tuiles en dessous. Il associe chaque phrase à la bonne tuile avec les données de la question, puis clique la phrase à gauche et la tuile à droite. Si le site attend un autre geste, il essaie aussi tuile puis case, case puis tuile, et le glisser-déposer de la tuile sur la case. Il fonctionne avec n'importe quel nombre de paires.
- **Toutes les cases vérifiées.** Le bot contrôle que chaque case contient la bonne tuile avant de valider. Si le site valide automatiquement après la dernière paire, il passe à la question suivante sans cliquer « Valider ». Sinon, il cherche le vrai bouton de validation. Il ne clique jamais « Passer » pour sauter une question d'association qui peut être répondue.
- **Type de question inconnu.** Si un type de question n'est pas reconnu et qu'aucune réponse ne peut être posée, le bot clique « Passer » et passe à la question suivante au lieu de bloquer le lot.
- **Cause.** Une question ASSOCIATE était envoyée au solveur de mots à placer. Les clics ne remplissaient aucune case, donc le bot réessayait, rechargeait l'activité puis s'arrêtait. Une question inconnue arrêtait aussi le lot.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.30-windows-x64.zip` et `Global-Exam-Bot-3.7.30-macOS.dmg`.

### English

This release fixes the bot freezing on match-the-phrases questions (for example "Match the phrases to create a logical sentence:" on question 1/12 of the User Interface activity). Everything stays free, with no database migration and no new window. The 3.7.29 fixes (automatic recovery and clear stop logs) and the 3.7.28 fix (all word tiles placed before "Terminer") remain in place.

- **Matching questions are answered.** The bot reads the left phrases, the dashed boxes and the tiles below. It pairs each phrase with the right tile from the question data, then clicks the left phrase and the right tile. If the site expects another gesture, it also tries tile then box, box then tile, and dragging the tile onto the box. It works with any number of pairs.
- **Every box is checked.** The bot checks that every box holds its right tile before it validates. When the site validates automatically after the last pair, the bot moves on without clicking "Valider". Otherwise it looks for the real validation button. It never clicks "Passer" to skip a matching question that can be answered.
- **Unknown question type.** When a question type is not recognised and no answer can be placed, the bot clicks "Passer" and goes to the next question instead of blocking the batch.
- **Cause.** An ASSOCIATE question went to the word-placement solver. The clicks filled no box, so the bot retried, reloaded the activity and stopped. An unknown question also stopped the batch.
- **Planned release files.** `Global-Exam-Bot-3.7.30-windows-x64.zip` and `Global-Exam-Bot-3.7.30-macOS.dmg`.

## 3.7.29

### Français

Cette version corrige le bot qui s'arrêtait tout seul pendant un lot. Tout reste gratuit, sans migration de base de données et sans nouvelle fenêtre. Les fonctions et correctifs de la 3.7.28 restent en place, y compris toutes les tuiles de mots placées avant « Terminer ».

- **Récupération automatique avant l'arrêt.** Avant d'arrêter un lot, le bot attend, ferme les pop-ups, se reconnecte si le compte est déconnecté, recharge la page ou rouvre l'activité. Il réessaie plusieurs fois avant de s'arrêter. Une page lente, une pop-up, une navigation ou un type de question inattendu ne suffit plus à arrêter le lot.
- **Erreurs de navigation et de délai récupérées.** Les délais dépassés, les rechargements de page, les navigation et les pertes de session navigateur relancent automatiquement la session au lieu d'arrêter le moteur. Le lot reprend à la diapositive enregistrée.
- **Journal clair.** Si le lot s'arrête quand même, une ligne `[BATCH STOP]` dit pourquoi : activité qui ne s'ouvre pas, compte déconnecté, page bloquée, pop-up, réponse non enregistrée, validation bloquée, page modifiée ou mots encore dans la réserve.
- **Cause.** Plusieurs chemins arrêtaient le lot sans récupération : l'ouverture d'activité au lancement, le chien de garde (page bloquée, pop-up inconnue, compte déconnecté), une réponse non enregistrée (type de question inattendu) et une validation bloquée. Certaines erreurs de navigation ou de délai étaient aussi classées comme fatales.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.29-windows-x64.zip` et `Global-Exam-Bot-3.7.29-macOS.dmg`.

### English

This release fixes the bot that stopped by itself during a batch. Everything stays free, with no database migration and no new window. The 3.7.28 features and fixes remain in place, including placing every word tile before "Terminer".

- **Automatic recovery before stopping.** Before stopping a batch, the bot waits, closes pop-ups, signs in again if the account is signed out, reloads the page or reopens the activity. It retries several times before it stops. A slow page, a pop-up, a navigation or an unexpected question type no longer stops the batch by itself.
- **Navigation and timeout errors recovered.** Timeouts, page reloads, navigations and lost browser sessions restart the browser session automatically instead of stopping the engine. The batch resumes at the saved slide.
- **Clear log.** If the batch still stops, a `[BATCH STOP]` line says why: activity did not open, account signed out, page stuck, pop-up, answer not registered, validation stuck, page changed or words still in the pool.
- **Cause.** Several paths stopped the batch without recovery: opening the activity at launch, the watchdog (stuck page, unknown pop-up, signed-out account), a missing answer (unexpected question type) and a stuck validation. Some navigation or timeout errors were also classified as fatal.
- **Planned release files.** `Global-Exam-Bot-3.7.29-windows-x64.zip` and `Global-Exam-Bot-3.7.29-macOS.dmg`.

## 3.7.28

### Français

Cette version corrige les questions « Organisez les mots pour créer une phrase » où le bot s'arrêtait à la dernière question avec des mots encore dans la réserve. Tout reste gratuit, sans migration de base de données. Les fonctions et correctifs de la 3.7.27 et de la 3.7.26 restent en place.

- **Tous les mots placés avant de valider.** Le bot lit la réserve de mots et la boîte de réponse. La question n'est terminée que quand la réserve est vide et que tous les mots sont placés dans l'ordre de la phrase. Les tuiles numérotées (1, 2, 3…) restent visibles.
- **Tuiles mal placées coupées.** Si un mot est dans la mauvaise position, le bot clique sur la tuile pour la renvoyer dans la réserve, puis reconstruit la phrase dans le bon ordre.
- **« Terminer » seulement après la réponse complète.** À la dernière question, le bouton du bas dit « Terminer » au lieu de « Valider ». Le bot l'utilise comme bouton de validation, uniquement quand tous les mots sont placés. Il ne l'utilise jamais pour passer une question incomplète. Ensuite il gère la page de résultat (« Bravo pour ce résultat ! »), la pop-in « Information Overload » / « Passer à la suite » / « Retour au parcours », et ouvre l'activité suivante du lot.
- **Cause.** Le contrôle de fin comptait seulement les cases déjà remplies et ignorait les mots restés dans la réserve. À la dernière question, « Terminer » était aussi utilisé comme bouton de passage, donc l'activité se terminait avec une réponse incomplète.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.28-windows-x64.zip` et `Global-Exam-Bot-3.7.28-macOS.dmg`.

### English

This release fixes the "Organize the words below to create a sentence" questions where the bot stopped on the last question while words were still in the pool. Everything stays free, with no database migration. The 3.7.27 and 3.7.26 features and fixes remain in place.

- **All words placed before validating.** The bot reads the word pool and the answer box. A question is complete only when the pool is empty and every word is placed in sentence order. The numbered tiles (1, 2, 3...) stay visible.
- **Wrong tiles cut back.** If a word is in the wrong place, the bot clicks the tile to send it back to the pool, then builds the sentence again in the correct order.
- **"Terminer" only after the answer is complete.** On the last question, the footer button says "Terminer" instead of "Valider". The bot uses it as the validation button only when every word is placed. It never uses it to skip an incomplete question. After that it handles the result page ("Bravo pour ce résultat !"), the "Information Overload" pop-in with "Passer à la suite" and "Retour au parcours", then opens the next activity of the batch.
- **Cause.** The completion check counted only the already filled boxes and ignored the words left in the pool. On the last question, "Terminer" was also used as a next/skip button, so the activity ended with an incomplete answer.
- **Planned release files.** `Global-Exam-Bot-3.7.28-windows-x64.zip` and `Global-Exam-Bot-3.7.28-macOS.dmg`.

## 3.7.27

### Français

Cette version corrige le lot de plusieurs activités qui s'arrêtait à la dernière question de la première activité. Tout reste gratuit, sans migration de base de données. Les fonctions et correctifs de la 3.7.26 restent en place, y compris le remplissage de tous les blancs avant Valider.

- **Fin d'activité reconnue.** À la dernière question, le bouton ne dit plus « Question suivante » : il mène à la page de résultat ou à l'activité suivante. Le bot reconnaît maintenant ces boutons (« Activité suivante », « Terminer l'activité », « Voir les résultats », etc.) et détecte aussi la page de résultat par son texte « Bravo pour ce résultat ! ».
- **Suite du lot sans arrêt.** Après la dernière validation, le bot gère la page de résultat : il clique sur « Passer à la suite » dans la pop-in « Information Overload », clique sur « Retour au parcours », puis ouvre l'activité suivante du lot. Il ne s'arrête pas et ne recharge pas l'écran de départ entre les activités. Le lot de 5 activités va jusqu'au bout.
- **Cause.** Le bot cherchait seulement un bouton « Suivant » ou « Question suivante » après la validation. Sur la dernière question, le bouton avait changé de texte. Le bot attendait, puis s'arrêtait.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.27-windows-x64.zip` et `Global-Exam-Bot-3.7.27-macOS.dmg`.

### English

This release fixes a batch of several activities that stopped on the last question of the first activity. Everything stays free, with no database migration. The 3.7.26 features and fixes remain in place, including filling every blank before Valider.

- **End of activity detected.** On the last question, the button no longer says "Next question": it leads to the result page or the next activity. The bot now recognizes those buttons ("Activité suivante", "Terminer l'activité", "Voir les résultats", and others) and also detects the result page by its "Bravo pour ce résultat !" text.
- **Batch keeps going.** After the last validation, the bot handles the result page: it clicks "Passer à la suite" in the "Information Overload" pop-in, clicks "Retour au parcours", then opens the next activity of the batch. It does not stop or reload the start screen between activities. The 5-activity batch runs to the end.
- **Cause.** The bot looked only for a "Suivant" or "Question suivante" button after validation. On the last question, the button text had changed. The bot waited, then stopped.
- **Planned release files.** `Global-Exam-Bot-3.7.27-windows-x64.zip` and `Global-Exam-Bot-3.7.27-macOS.dmg`.

## 3.7.26

### Français

Cette version corrige les questions à trous où le bot cliquait sur Valider avant de remplir tous les blancs. Tout reste gratuit, sans migration de base de données. Les fonctions et correctifs de la 3.7.25 restent en place.

- **Tous les blancs remplis avant Valider.** Le bot compte maintenant chaque blanc rempli. Il ne confirme la question que quand tous les blancs contiennent un terme choisi. Si un blanc reste vide, il rouvre ce blanc et replace le terme manquant, puis confirme la saisie et clique sur **Valider**.
- **Cause.** Un clic de terme comptait comme placé même quand le troisième terme ne s'était pas posé. Le contrôle acceptait aussi un remplissage partiel (au moins un blanc rempli), donc le bot passait à la validation avec un blanc vide.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.26-windows-x64.zip` et `Global-Exam-Bot-3.7.26-macOS.dmg`.

### English

This release fixes fill-in-the-blank questions where the bot clicked Valider before every blank was filled. Everything stays free, with no database migration. The 3.7.25 features and fixes remain in place.

- **Every blank filled before Valider.** The bot now counts each filled blank. It confirms the question only when every blank holds a chosen term. If a blank stays empty, it reopens that blank and places the missing term, then confirms the fill and clicks **Valider**.
- **Cause.** A term click counted as placed even when the third term did not land. The check also accepted a partial fill (at least one blank filled), so the bot went to validation with an empty blank.
- **Planned release files.** `Global-Exam-Bot-3.7.26-windows-x64.zip` and `Global-Exam-Bot-3.7.26-macOS.dmg`.

## 3.7.25

### Français

Cette version corrige le fond gris qui restait sur un onglet du rail Cadran après un clic. Tout reste gratuit, sans migration de base de données. Les fonctions et correctifs de la 3.7.24 restent en place.

- **Rail Cadran net.** Le reflet blanc du clic ne reste plus bloqué quand la souris quitte l'icône ou quand on change d'onglet. Après un changement d'onglet, seul l'onglet actif garde le fond jaune pâle ; les autres icônes reviennent au rail sombre sans cadre. Le survol n'affiche un fond que pendant que la souris est sur l'icône.
- **Cause.** L'effet de clic et le survol partageaient la même animation. Quand la souris quittait l'icône, l'effet de clic s'arrêtait avant la fin et laissait un mélange blanc, visible comme un cadre gris.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.25-windows-x64.zip` et `Global-Exam-Bot-3.7.25-macOS.dmg`.

### English

This release fixes the grey background that stayed on a Cadran rail tab after a click. Everything stays free, with no database migration. The 3.7.24 features and fixes remain in place.

- **Clean Cadran rail.** The white click ripple no longer stays stuck when the pointer leaves the icon or when you switch tabs. After a tab switch, only the active tab keeps the pale yellow background; the other icons return to the plain dark rail with no box. Hover shows a background only while the pointer is over the icon.
- **Cause.** The click effect and the hover effect shared one animation. When the pointer left the icon, the click effect stopped before it finished and left a white blend, seen as a grey box.
- **Planned release files.** `Global-Exam-Bot-3.7.25-windows-x64.zip` and `Global-Exam-Bot-3.7.25-macOS.dmg`.

## 3.7.24

### Français

Cette version corrige le raccourci Windows disparu après une mise à jour. Tout reste gratuit, sans migration de base de données. Les fonctions et correctifs de la 3.7.23 restent en place.

- **Raccourci Menu Démarrer retrouvé.** Le programme d’installation et le programme de mise à jour créent maintenant le raccourci **Global Exam Bot** dans le Menu Démarrer (`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Global Exam Bot.lnk`). Il pointe vers `%LOCALAPPDATA%\Global Exam Bot\Global Exam Bot.exe`. Les anciens raccourcis sont aussi repointer vers cet exe. La recherche Windows trouve donc l’application quand on tape « Global Exam ».
- **Entrée Applications installées.** L’application est enregistrée dans **Applications installées** (clé `HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\GlobalExamBot`) avec le nom, la version, le dossier et l’icône. La désinstallation passe par **Paramètres → Applications → Applications installées** ou par `Global Exam Bot.exe --uninstall`. Elle retire le raccourci, l’entrée de désinstallation et le dossier du programme ; les données utilisateur restent.
- **Cause.** L’ancienne version ne créait aucun raccourci et aucune entrée de désinstallation. La mise à jour remplaçait l’exe et supprimait l’ancien dossier de programme, donc une recherche « Global Exam » ne trouvait plus rien. Le nouvel exe recrée le raccourci et l’entrée à chaque installation et à chaque mise à jour.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.24-windows-x64.zip` et `Global-Exam-Bot-3.7.24-macOS.dmg`.

### English

This release fixes the Windows shortcut that disappeared after an update. Everything stays free, with no database migration. The 3.7.23 features and fixes remain in place.

- **Start Menu shortcut restored.** The installer and the in-app updater now create the **Global Exam Bot** Start Menu shortcut (`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Global Exam Bot.lnk`). It points to `%LOCALAPPDATA%\Global Exam Bot\Global Exam Bot.exe`. Old shortcuts are also repointed to that exe. Windows Search now finds the app when you type "Global Exam".
- **Installed apps entry.** The app is registered in **Installed apps** (`HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\GlobalExamBot`) with its name, version, folder and icon. Uninstall runs from **Settings → Apps → Installed apps** or from `Global Exam Bot.exe --uninstall`. It removes the shortcut, the uninstall entry and the program folder; user data stays.
- **Cause.** The old version created no shortcut and no uninstall entry. The update replaced the exe and removed the old program folder, so a search for "Global Exam" found nothing. The new exe creates the shortcut and the entry at each install and each update.
- **Planned release files.** `Global-Exam-Bot-3.7.24-windows-x64.zip` and `Global-Exam-Bot-3.7.24-macOS.dmg`.

## 3.7.23

### Français

Cette version corrige la qualité de l'écran du bot et le blocage sur la page de résultat. Tout reste gratuit, sans migration de base de données. Les fonctions et correctifs de la 3.7.22 restent en place.

- **Écran du bot net.** La capture du navigateur est maintenant prise en pleine résolution sans perte (PNG), puis affichée à la taille réelle de la zone d'affichage. L'image n'est jamais agrandie : elle est seulement réduite avec un filtre de haute qualité (Lanczos) quand la fenêtre est plus petite que la page. La fenêtre « Écran du bot » est plus grande et la capture suit la taille réelle des pixels à 100 %, 125 %, 150 % et 200 %. La conscience DPI Windows est aussi appliquée à la fenêtre d'installation.
- **Page de résultat débloquée.** Sur la page « Bravo pour ce résultat ! », le bot clique sur « Passer à la suite » dans la pop-in de guide, ferme les autres pop-ins de continuation, puis revient au parcours et ouvre l'activité suivante. Le lot ne s'arrête plus sur cette page.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.23-windows-x64.zip` et `Global-Exam-Bot-3.7.23-macOS.dmg`.

### English

This release fixes the Bot screen image quality and the stop on the activity result page. Everything stays free, with no database migration. The 3.7.22 features and fixes remain in place.

- **Sharp Bot screen.** The browser screenshot is now taken at full resolution without loss (PNG), then shown at the real size of the display area. The image is never upscaled: it is only downscaled with a high-quality filter (Lanczos) when the window is smaller than the page. The "Bot screen" window is larger and the frame follows the real pixel size at 100%, 125%, 150% and 200%. Windows DPI awareness is also applied to the installer window.
- **Result page unblocked.** On the "Bravo pour ce résultat !" page, the bot clicks "Passer à la suite" in the guide pop-in, closes other continue pop-ins, then goes back to the parcours and opens the next activity. The batch no longer stops on this page.
- **Planned release files.** `Global-Exam-Bot-3.7.23-windows-x64.zip` and `Global-Exam-Bot-3.7.23-macOS.dmg`.

## 3.7.22

### Français

Cette version corrige deux problèmes signalés sur la 3.7.21. Tout reste gratuit, sans migration de base de données. Les fonctions et correctifs de la 3.7.21 restent en place.

- **Le lot continue après la première activité.** Un objectif Farm plus court ne remplace plus le nombre d'activités du lot normal ou du planificateur. Après Farm, le nombre d'activités choisi est restauré. Le planificateur et Cadran enchaînent aussi les activités même si un ancien fichier de réglages avait désactivé l'enchaînement automatique.
- **Saisie des nombres dans Farm.** Les raccourcis de changement d'onglet ignorent maintenant les touches tapées dans un champ de texte ou de nombre. Taper un chiffre dans Farm ne change plus d'onglet.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.22-windows-x64.zip` et `Global-Exam-Bot-3.7.22-macOS.dmg`.

### English

This release fixes two bugs reported on 3.7.21. Everything stays free, with no database migration. The 3.7.21 features and fixes remain in place.

- **The batch keeps going after the first activity.** A shorter Farm target no longer overwrites the activity count of a normal batch or a planner batch. After Farm, the chosen activity count is restored. The planner and Cadran also chain activities even if an old settings file turned auto-chain off.
- **Typing numbers in Farm.** The tab shortcuts now ignore key presses in a text or number entry. Typing a digit in Farm no longer changes the tab.
- **Planned release files.** `Global-Exam-Bot-3.7.22-windows-x64.zip` and `Global-Exam-Bot-3.7.22-macOS.dmg`.

## 3.7.21

### Français

Cette version ajoute l'onglet Farm et corrige le rendu haute résolution (DPI). Tout reste gratuit, sans migration de base de données. Les fonctions et correctifs de la 3.7.20 restent en place.

- **Onglet Farm.** Un nouvel onglet dans Cadran permet de choisir un objectif sans utiliser le planificateur : nombre d'activités, score visé en pourcentage, temps en minutes. Un, deux ou trois objectifs peuvent être remplis ; un champ vide est ignoré. L'objectif choisi et la progression s'affichent pendant le lot. Le bouton **Démarrer le farm** lance un lot et le bot s'arrête dès que tous les objectifs choisis sont atteints. Le planificateur et le bouton Démarrer existant fonctionnent comme avant.
- **Rendu net en haute résolution.** Sur Windows, l'application est maintenant consciente du DPI par écran (v2) pour les échelles 100 %, 125 %, 150 % et 200 %. Les polices, les boutons, les barres, les graphiques, les images et la taille de la fenêtre suivent l'échelle de l'écran. Le contenu des onglets reste accessible dans la taille normale et la taille minimale, avec défilement vertical si la fenêtre est petite. Le rendu Retina macOS est conservé.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.21-windows-x64.zip` et `Global-Exam-Bot-3.7.21-macOS.dmg`.

### English

This release adds the Farm tab and fixes high-DPI rendering. Everything stays free, with no database migration. The 3.7.20 features and fixes remain in place.

- **Farm tab.** A new tab in Cadran lets the user choose a target without using the planner: number of activities, target score in percent and time in minutes. One, two or all three targets can be filled; an empty field is ignored. The chosen target and progress show while the batch runs. The **Start farm** button starts a batch and the bot stops as soon as all chosen targets are reached. The planner and the existing Start button work as before.
- **Sharp high-resolution rendering.** On Windows, the app is now per-monitor DPI aware (v2) for 100%, 125%, 150% and 200% display scaling. Fonts, buttons, bars, charts, images and window size follow the display scale. Tab content stays reachable at normal and minimum window sizes, with vertical scrolling when the window is small. macOS Retina rendering is kept.
- **Planned release files.** `Global-Exam-Bot-3.7.21-windows-x64.zip` and `Global-Exam-Bot-3.7.21-macOS.dmg`.

## 3.7.20

### Français

Cette version corrige les questions à trous (« Choose the corresponding term(s) to fill in the blank(s) »). Tout reste gratuit, sans migration de base de données. Les fonctions et correctifs de la 3.7.19 restent en place.

- **Questions à trous réparées.** Les mots étaient placés dans les blancs, mais le bot ne comptait que les boutons radio et les cases à cocher comme réponse enregistrée. Il annonçait alors « Aucune réponse n'est enregistrée sur cette question » et s'arrêtait avant de cliquer sur **Valider**. Le bot lit maintenant les blancs remplis, confirme les mots placés, clique sur **Valider**, puis avance normalement vers la question ou l'activité suivante.
- **Nouvelle tentative puis passage.** Si les mots ne sont pas dans les blancs, le bot essaie une seconde fois. Si aucun blanc n'est rempli après cette tentative, il écrit clairement la raison dans le journal, essaie **Valider**, puis **Suivant** ou **Passer** pour ne pas bloquer le lot. **Suivant** et **Passer** ne sont jamais cliqués quand une réponse peut être donnée.
- **Garde des questions à choix inchangée.** Les questions à bouton radio ou à case à cocher gardent le contrôle strict avant **Valider**. Le bouton Pause et les identifiants GlobalExam enregistrés fonctionnent comme avant.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.20-windows-x64.zip` et `Global-Exam-Bot-3.7.20-macOS.dmg`.

### English

This release fixes fill-in-the-blank questions ("Choose the corresponding term(s) to fill in the blank(s)"). Everything stays free, with no database migration. The 3.7.19 features and fixes remain in place.

- **Fill-in-the-blank questions fixed.** The words were placed in the blanks, but the bot counted only radio buttons and checkboxes as a registered answer. It then logged "No answer is registered on this question" and stopped before clicking **Valider**. The bot now reads the filled blanks, confirms the placed words, clicks **Valider** and moves on to the next question or activity.
- **One retry, then move on.** If the words are not in the blanks, the bot tries once more. If no blank is filled after that retry, it logs a clear reason, tries **Valider**, then **Suivant** or **Passer** so the batch does not freeze. **Suivant** and **Passer** are never clicked when an answer can be given.
- **Choice answer guard unchanged.** Radio and checkbox questions keep the strict check before **Valider**. The Pause button and saved GlobalExam credentials work as before.
- **Planned release files.** `Global-Exam-Bot-3.7.20-windows-x64.zip` and `Global-Exam-Bot-3.7.20-macOS.dmg`.

## 3.7.19

### Français

Cette version ajoute une vérification GlobalExam sans réponse, améliore le rattrapage du planificateur et renforce les contrôles de publication. Tout reste gratuit, sans migration de base de données. Les fonctions et correctifs de la 3.7.18 restent en place.

- **Vérification GlobalExam en lecture seule.** La commande `python main.py --live-check` relit le compte GlobalExam enregistré, ouvre une session dans un profil de navigateur temporaire, se connecte et ouvre une activité. Elle s'arrête ensuite sans répondre à aucune question et sans cliquer sur Valider. Le résultat donne l'étape en échec : lancement du navigateur, connexion ou ouverture de l'activité. Un bouton Tester la connexion GlobalExam dans Réglages lance la même vérification sur le compte enregistré et affiche l'étape, le résultat et l'heure de la dernière vérification.
- **Rattrapage plus souple.** Un créneau manqué peut être déplacé vers un jour vide du planning. Plusieurs créneaux manqués sont répartis sur des créneaux de rattrapage distincts. Le déplacement est complet ou refusé, pour ne jamais perdre de temps. Le Planificateur affiche les rattrapages prévus et faits, et l'Historique marque les jours de rattrapage avec un résumé.
- **Vérification automatique des versions publiées.** Un script et une tâche GitHub vérifient, après publication, le manifeste, le ZIP Windows, le DMG macOS, les empreintes SHA-256 et le lien de la dernière version. La tâche échoue clairement si un fichier manque ou si une empreinte est différente.
- **Tests réels de l'interface Cadran.** La CI installe Chromium et lance les tests du navigateur. Les tests d'interface ouvrent une vraie fenêtre sous Xvfb en français et en anglais, en thème clair et sombre, puis contrôlent les cadres, les chevauchements et les captures.
- **Alerte de l'Oeil de garde hors de l'onglet Activité.** Les alertes de compte déconnecté, de page bloquée ou de fenêtre inconnue envoient aussi une notification de bureau. Cliquer la notification ramène la fenêtre, ouvre l'onglet Activité et affiche la carte de l'Oeil de garde ; Windows utilise le protocole `orbitautopilot:` et macOS propose un bouton Ouvrir.
- **Sauvegarde et restauration.** Les Réglages, le Planificateur et l'Historique se sauvegardent dans un fichier JSON et se restaurent depuis l'onglet Réglages. Le fichier est vérifié et prévisualisé avant confirmation, et les fichiers précédents reviennent si l'écriture échoue. Aucun mot de passe, clé de licence ou identifiant de navigateur n'est inclus.
- **Clavier et accessibilité.** Les boutons et interrupteurs Cadran reçoivent le focus au clavier et s'activent avec Entrée ou Espace, avec un anneau de focus visible et un nom accessible. Ctrl+1 à Ctrl+5 (Cmd sur macOS) ouvre les onglets et les flèches ne changent plus d'onglet pendant la saisie. Le thème clair atteint le contraste WCAG AA.
- **Journal de diagnostic plus sûr.** Les tests vérifient la taille du message Discord et le masquage des réponses, des réglages et des lignes `labels:`. Le journal envoyé à Discord est masqué avant d'être coupé.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.19-windows-x64.zip` et `Global-Exam-Bot-3.7.19-macOS.dmg`.

### English

This release adds a read-only GlobalExam check, improves planner catch-up and strengthens release checks. Everything stays free, with no database migration. The 3.7.18 features and fixes remain in place.

- **Read-only GlobalExam check.** The command `python main.py --live-check` reads the saved GlobalExam account, opens a session in a temporary browser profile, signs in and opens one activity. It then stops without answering any question and without clicking Validate. The result names the failing stage: browser launch, sign-in or activity opening. A Test GlobalExam connection button in Settings runs the same saved-account check and shows the stage, the result and the last check time.
- **More flexible catch-up.** A missed slot can move to an empty planner day. Several missed slots are split into separate one-off catch-up slots. A move is complete or refused, so no time is lost. The Planner shows planned and finished catch-up counts, and History marks catch-up days with a summary.
- **Automatic check for published releases.** A script and a GitHub job check the manifest, Windows ZIP, macOS DMG, SHA-256 digests and latest-version link after publishing. The job fails clearly when a file is missing or a digest differs.
- **Real Cadran interface tests.** CI installs Chromium and runs the browser tests. The interface tests open a real window under Xvfb in French and English, light and dark, then check widget bounds, overlaps and screenshots.
- **Watchdog alert outside the Activity tab.** Logged-out, stuck-page and unknown-popup alerts also send a desktop notification. Clicking the notification restores the window, opens the Activity tab and shows the guard card; Windows uses the `orbitautopilot:` protocol and macOS shows an Open button.
- **Backup and restore.** Settings, Planner and History export to one JSON file and restore from the Settings tab. The file is checked and previewed before confirmation, and previous files come back if a write fails. No password, licence key or browser profile is included.
- **Keyboard and accessibility.** Cadran buttons and switches take keyboard focus and activate with Return or Space, with a visible focus ring and an accessible name. Ctrl+1 to Ctrl+5 (Cmd on macOS) opens tabs and arrow keys no longer switch tabs while typing. The light theme meets WCAG AA contrast.
- **Safer diagnostic log.** Tests check the Discord message size and the masking of answers, settings and `labels:` lines. The log sent to Discord is masked before it is shortened.
- **Planned release files.** `Global-Exam-Bot-3.7.19-windows-x64.zip` and `Global-Exam-Bot-3.7.19-macOS.dmg`.

## 3.7.18

### Français

Cette version ajoute le tableau de bord Cadran et trois fonctions gratuites, sans migration de base de données. Les correctifs 3.7.14 (mise à jour Windows), 3.7.15 (planificateur), 3.7.16 (activité, mot de passe + coche, Assistance, calendrier horaire, objectifs) et 3.7.17 (Pause, identifiants GlobalExam, relance Windows) restent en place.

- **Tableau de bord Cadran.** Nouvelle interface avec les onglets Activité, Planificateur, Historique, Réglages et Assistance, en français et en anglais, avec thème clair et thème sombre.
- **Oeil de garde.** Pendant un lot, l'application surveille trois signes : compte GlobalExam déconnecté, même page inchangée pendant 5 minutes, ou fenêtre inconnue qui bloque la page. Le lot s'arrête proprement et une seule carte s'affiche dans l'onglet Activité avec le bouton adapté : Se reconnecter, Réessayer ou Fermer.
- **Rattrapage de créneau.** Quand un créneau planifié est manqué (ordinateur éteint ou application fermée), une offre apparaît au prochain démarrage dans le Planificateur. L'utilisateur peut rattraper maintenant, déplacer le créneau au prochain jour libre ou l'ignorer. Le créneau de rattrapage est ajouté une seule fois, sans modifier les créneaux hebdomadaires.
- **Journal de diagnostic caché.** Chaque demande d'assistance envoie automatiquement un journal de diagnostic masqué avec le ticket et l'alerte Discord du propriétaire. Le journal n'est affiché nulle part dans l'application.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.18-windows-x64.zip` et `Global-Exam-Bot-3.7.18-macOS.dmg`.

### English

This release adds the Cadran dashboard and three free features, with no database migration. The 3.7.14 Windows update fix, the 3.7.15 planner, the 3.7.16 features (activity, password + tick, Support, hourly calendar, goals) and the 3.7.17 fixes (Pause, GlobalExam credentials, Windows relaunch) remain in place.

- **Cadran dashboard.** A new interface with Activity, Planner, History, Settings and Support tabs, in French and English, with light and dark themes.
- **Oeil de garde watchdog.** During a batch, the app watches three signs: GlobalExam signed out, the same page unchanged for 5 minutes, or an unknown pop-up blocking the page. The batch stops cleanly and one card appears in the Activity tab with the right button: Reconnect, Retry or Close.
- **Missed-slot catch-up.** When a planned slot is missed (computer off or app closed), an offer appears at the next start in the Planner. The user can catch up now, move the slot to the next free day or ignore it. The catch-up slot is added once and does not change the weekly slots.
- **Hidden diagnostic log.** Each support request automatically sends a masked diagnostic log with the ticket and the owner's Discord alert. The log is not shown anywhere in the app.
- **Planned release files.** `Global-Exam-Bot-3.7.18-windows-x64.zip` and `Global-Exam-Bot-3.7.18-macOS.dmg`.

## 3.7.17

### Français

Cette version corrige les trois problèmes signalés après la 3.7.16. Tout reste gratuit, sans migration de base de données. Les correctifs 3.7.14 (mise à jour Windows), 3.7.15 (planificateur) et 3.7.16 (activité, mot de passe + coche, Assistance, calendrier horaire, objectifs) restent en place.

- **Bouton Pause de retour.** Le bouton Pause était relégué sous la carte de progression, hors de la zone visible sur Windows. Il est de nouveau dans la rangée d'actions principale, juste à côté de Démarrer, avec le même libellé Pause en français et en anglais et la même commande d'arrêt du bot.
- **Identifiants GlobalExam enregistrés.** L'ancienne version relancée après la mise à jour ne contenait pas l'enregistrement permanent, et la 3.7.16 pouvait afficher la coche ✓ même si le stockage était absent. L'enregistrement chiffré `globalexam.bin` est maintenant relu pour vérifier l'écriture ; un échec enlève la coche et affiche l'erreur. Au démarrage, le compte est rechargé depuis le dossier de données utilisateur (Windows `%APPDATA%\OrbitAutoPilot\globalexam.bin`, macOS Trousseau + `globalexam.bin`), avec repli sur les empreintes matérielles candidates si l'empreinte principale change.
- **Relance la nouvelle version sous Windows.** Le programme d'installation Windows remplaçait l'exe canonique mais ne mettait pas à jour les raccourcis du Bureau, du menu Démarrer, de la barre des tâches ni la clé de démarrage `OrbitAutoPilot`, qui pouvaient encore pointer vers une ancienne copie. Le helper repointe maintenant ces raccourcis et la clé vers le nouvel exe installé, supprime l'ancienne copie ciblée, nettoie les fichiers obsolètes et conserve la réinitialisation de l'environnement PyInstaller 3.7.14 ainsi que le retour arrière en cas d'échec.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.17-windows-x64.zip` et `Global-Exam-Bot-3.7.17-macOS.dmg`.

### English

This release fixes the three problems reported after 3.7.16. Everything stays free, with no database migration. The 3.7.14 Windows update fix, the 3.7.15 planner and the 3.7.16 features (activity, password + tick, Support, hourly calendar, goals) remain in place.

- **Pause button restored.** The Pause button had been pushed below the progress card, out of the visible area on Windows. It is back in the main action row, right beside Start, with the same Pause label in French and English and the same bot stop command.
- **GlobalExam credentials saved.** The old version relaunched after the update did not contain persistent storage, and 3.7.16 could show the ✓ tick even when the store was missing. The encrypted `globalexam.bin` file is now read back to verify the write; a failure clears the tick and shows an error. On restart, the account is reloaded from the user data folder (Windows `%APPDATA%\OrbitAutoPilot\globalexam.bin`, macOS Keychain + `globalexam.bin`), with fallback to candidate hardware fingerprints if the primary one changes.
- **Windows relaunch starts the new version.** The Windows update helper replaced the canonical exe but did not update Desktop, Start Menu or taskbar shortcuts or the `OrbitAutoPilot` Run key, which could still point to an old copy. The helper now repoints those shortcuts and the Run key to the newly installed exe, removes the old targeted copy, cleans obsolete files and keeps the 3.7.14 PyInstaller environment reset and startup rollback.
- **Planned release files.** `Global-Exam-Bot-3.7.17-windows-x64.zip` and `Global-Exam-Bot-3.7.17-macOS.dmg`.

## 3.7.16

### Français

Cette version corrige la fermeture immédiate de l'activité et ajoute les réglages demandés par le propriétaire. Tout reste gratuit ; aucune migration de base de données, et le correctif de mise à jour Windows 3.7.14 comme le planificateur 3.7.15 restent en place.

- **Activité qui se fermait seule.** Les sélecteurs génériques de fermeture de pop-up (dont le X de la page d'activité) ne sont plus cliqués sur une page d'activité ou de résultat. Seuls les vrais pop-ups sont fermés. L'activité reste ouverte, le bouton « Continuer » démarre toujours l'activité et la fermeture des pop-ups reste active.
- **Mot de passe GlobalExam.** Le champ mot de passe a un bouton Afficher/Masquer. Après l'enregistrement, une coche ✓ confirme que le mot de passe est enregistré. Le compte GlobalExam est stocké de façon chiffrée sur cet ordinateur (fichier local `globalexam.bin`) pour être réutilisé après un redémarrage.
- **Bouton Assistance.** Un bouton Assistance visible dans l'en-tête ouvre le formulaire de ticket existant, en français et en anglais.
- **Calendrier de lancement auto.** Le Planning affiche une grille de 24 heures pour chaque jour de la semaine. L'utilisateur clique les heures où le bot peut démarrer en mode auto ; les heures sélectionnées deviennent des créneaux libres, enregistrés dans `planner.json` et utilisés par le lancement automatique.
- **Objectif du semestre.** Le Planning permet d'indiquer le nombre d'activités, le temps en heures et un score cible global (par exemple 80 %). La progression affiche les activités faites, le temps fait et le score obtenu par rapport au total. Le calcul du planning utilise le temps restant et le nombre d'activités restantes, et un avertissement s'affiche si le score est sous la cible.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.16-windows-x64.zip` et `Global-Exam-Bot-3.7.16-macOS.dmg`.

### English

This release fixes the activity closing immediately and adds the settings requested by the owner. Everything stays free; there is no database migration, and the 3.7.14 Windows update fix and 3.7.15 planner remain in place.

- **Activity closing by itself.** Generic pop-up close selectors (including the activity page X) are no longer clicked on an activity or result page. Only real pop-ups are closed. The activity stays open, the “Continuer” start still works, and pop-up closing remains active.
- **GlobalExam password.** The password field has a Show/Hide button. After saving, a ✓ tick confirms the password is saved. The GlobalExam account is stored encrypted on this computer (local `globalexam.bin` file) so it can be reused after a restart.
- **Support button.** A visible Support button in the header opens the existing ticket form, in French and English.
- **Auto-launch calendar.** Planning shows a 24-hour grid for each weekday. The user clicks the hours when the bot may start in auto mode; selected hours become free slots, saved in `planner.json` and used by auto-launch.
- **Semester goal.** Planning lets the user enter the number of activities, the time in hours and an overall target score (for example 80%). Progress shows activities done, time done and the score against the total. The planning calculation uses remaining time and remaining activities, and a warning appears when the score is below the target.
- **Planned release files.** `Global-Exam-Bot-3.7.16-windows-x64.zip` and `Global-Exam-Bot-3.7.16-macOS.dmg`.

## 3.7.15

### Français

Cette version ajoute le planificateur de semestre, gratuit et sans service payant. Aucun changement de base de données ni de migration, et le correctif de mise à jour Windows 3.7.14 reste en place.

- **Onglet Planning.** Une nouvelle section dans la barre latérale permet de saisir la date de fin du semestre, le temps total nécessaire en heures, les jours libres et les heures de début et de fin de chaque jour libre. L'interface est disponible en français et en anglais.
- **Calcul automatique du planning.** L'application calcule le temps libre restant entre maintenant et la date de fin, puis répartit le travail nécessaire sur chaque créneau libre : travail par jour, par séance, créneau actuel, prochain créneau et barre de progression. Le calcul tient compte du temps déjà fait et du temps restant dans un créneau en cours.
- **Avertissements clairs.** Si la date de fin est trop proche, passée, ou s'il manque des heures libres, un message indique les heures disponibles, le travail restant et le temps manquant.
- **Lancement automatique aux créneaux libres.** Quand le planificateur est activé, le bot démarre seul au début de chaque créneau libre, travaille la durée prévue et s'arrête à la fin du créneau ou quand l'objectif est atteint. Il fonctionne aussi quand l'application est masquée dans la zone de notification ou la barre des menus. Si un lot est déjà en cours, le planificateur compte son travail pour ce créneau sans l'arrêter. Si un lot se termine avant la fin du créneau, un nouveau lot démarre pour le reste du créneau. Si l'utilisateur met le bot en pause pendant un créneau, le planificateur ne le relance pas dans ce créneau et continue au créneau suivant.
- **Application fermée, ordinateur en veille, créneau manqué.** Si l'application est fermée ou l'ordinateur dort, les créneaux terminés sont marqués comme manqués à la réouverture et leur temps n'est pas compté. Si un créneau est en cours à l'ouverture, le bot démarre immédiatement pour le temps restant. Un créneau terminé pendant que l'ordinateur dormait n'est compté que jusqu'à la fin du créneau. Le réglage existant « Démarrer avec l'ordinateur » est réutilisé (gratuit) pour garder les créneaux après un redémarrage.
- **Sauvegarde.** Le planning, la progression, les sessions terminées, les créneaux manqués et l'état du lancement automatique sont enregistrés dans `planner.json` dans le dossier de données de l'utilisateur. Ils survivent aux redémarrages, aux mises à jour et aux redémarrages de l'ordinateur.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.15-windows-x64.zip` et `Global-Exam-Bot-3.7.15-macOS.dmg`.

### English

This release adds the semester planner, free and with no paid service. No database or migration change, and the 3.7.14 Windows update fix stays in place.

- **Planning section.** A new sidebar section lets the user enter the semester end date, the total time needed in hours, the free weekdays and the start and end hours for each free day. The interface is available in French and English.
- **Automatic schedule calculation.** The app calculates the free time left between now and the end date, then splits the needed work across the free slots: work per day, per session, current slot, next slot and a progress bar. The calculation accounts for completed work and the remaining time of a slot already in progress.
- **Clear warnings.** If the end date is too close, in the past, or there are not enough free hours, a message shows the available hours, the remaining work and the missing time.
- **Auto-launch at free slots.** When the planner is on, the bot starts by itself at each free slot, works for the planned time and stops at the end of the slot or when the goal is reached. It keeps working when the app is in background or tray mode. If a batch is already running, the planner counts its work for that slot without stopping it. If a batch finishes early in an owned slot, another batch starts for the rest of the slot. If the user pauses the bot during a slot, the planner does not restart it in that slot and continues at the next slot.
- **App closed, laptop asleep, missed slot.** If the app is closed or the laptop sleeps, finished slots are marked missed when the app opens again and their time is not counted. If a slot is active when the app opens, the bot starts immediately for the remaining time. A slot that ended while the laptop slept is counted only until the end of the slot. The existing free "Start with the computer" setting is reused to keep slots after a reboot.
- **Saved data.** The schedule, progress, finished sessions, missed slots and auto-launch state are saved in `planner.json` in the user data folder. They survive restarts, updates and computer reboots.
- **Planned release files.** `Global-Exam-Bot-3.7.15-windows-x64.zip` and `Global-Exam-Bot-3.7.15-macOS.dmg`.

## 3.7.14

### Français

Cette version corrige la mise à jour Windows qui empêchait l'application de démarrer après le passage de la 3.7.12 à la 3.7.13. Aucun changement de base de données ni de migration.

- **Cause du blocage.** L'application 3.7.12 transmettait au programme d'installation une variable interne de PyInstaller qui désignait son ancien dossier temporaire `_MEI`. Le nouvel exe 3.7.13 croyait donc être un sous-processus de l'ancienne version et essayait de charger ses fichiers dans ce dossier temporaire, supprimé dès la fermeture de l'ancienne application. L'application ne pouvait plus démarrer.
- **Correction de la mise à jour.** Le programme d'installation efface maintenant les variables PyInstaller héritées et force un démarrage propre du nouvel exe. La version 3.7.14 est aussi construite avec un bootloader compatible avec les anciens programmes d'installation 3.7.12 et 3.7.13, pour que la mise à jour depuis ces versions fonctionne aussi.
- **Retour arrière automatique.** Si le nouvel exe s'arrête immédiatement au démarrage, le programme d'installation restaure l'ancienne version, relance l'application et affiche un message clair avec le lien de téléchargement.
- **Erreur de démarrage lisible.** Si l'application échoue avant l'ouverture de la fenêtre, elle écrit l'erreur dans son journal et affiche une boîte de dialogue au lieu de se fermer sans rien dire.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.14-windows-x64.zip` et `Global-Exam-Bot-3.7.14-macOS.dmg`.

### English

This release fixes the Windows update that left the app unable to start after updating from 3.7.12 to 3.7.13. No database or migration change.

- **Root cause.** The 3.7.12 app passed an internal PyInstaller variable to the update helper that pointed to its old `_MEI` temporary folder. The new 3.7.13 exe therefore treated itself as a subprocess of the old version and tried to load its files from that temporary folder, which was deleted when the old app closed. The app could not start.
- **Update fix.** The update helper now clears inherited PyInstaller variables and forces a clean start of the new exe. Version 3.7.14 is also built with a bootloader compatible with the old 3.7.12 and 3.7.13 helpers, so updating from those versions works too.
- **Automatic rollback.** If the new exe exits immediately during startup, the helper restores the previous version, relaunches the app and shows a clear message with the download link.
- **Readable startup error.** If the app fails before its window opens, it writes the error to its log and shows a dialog instead of closing silently.
- **Planned release files.** `Global-Exam-Bot-3.7.14-windows-x64.zip` and `Global-Exam-Bot-3.7.14-macOS.dmg`.

## 3.7.13

### Français

Cette version ajoute cinq fonctions gratuites, sans service payant et sans changement de base de données.

- **Alerte Discord des tickets de support.** Après l'enregistrement d'un ticket, l'application envoie un court message au salon Discord du propriétaire, avec une mention du propriétaire, le numéro, le nom, la version, le système et les 200 premiers caractères de la description. L'URL du webhook reste dans `ge_secrets.json` à côté des clés Supabase. Si Discord échoue, le ticket reste créé.
- **Écran du bot en direct.** Un bouton « Voir l'écran du bot » ouvre une petite fenêtre avec une capture du navigateur du bot environ une fois par seconde et une ligne indiquant l'action en cours. La capture ne tourne que lorsque la fenêtre est ouverte.
- **Mode arrière-plan.** Fermer la fenêtre principale masque l'application dans la zone de notification (Windows) ou la barre des menus (macOS). Le bot continue. Le menu de l'icône ou le bouton Quitter arrête vraiment l'application.
- **Connexion GlobalExam automatique et navigateur invisible.** L'utilisateur saisit son email et son mot de passe GlobalExam dans Réglages. Le bot se connecte seul dans un navigateur sans fenêtre. La connexion de licence, les emplacements d'appareil et le mode multi restent inchangés.
- **Navigation automatique dans les activités.** Depuis la page d'accueil GlobalExam, le bot ouvre le parcours actif, ferme les fenêtres cookies/tutoriel/feedback, choisit une activité non terminée (même sans bouton Continuer), lit la réponse dans le JSON de la page et répond comme avant. Les URL, sélecteurs CSS et textes de boutons réels sont regroupés dans `client/orbit/globalexam.py`.
- **Fichiers de version prévus.** `Global-Exam-Bot-3.7.13-windows-x64.zip` et `Global-Exam-Bot-3.7.13-macOS.dmg`.

### English

This version adds five free features, with no paid service and no database change.

- **Discord alert for support tickets.** After a ticket is saved, the app posts a short message to the owner's Discord channel, mentions the owner, and includes the ticket number, username, version, OS and the first 200 characters of the description. The webhook URL stays in `ge_secrets.json` next to the Supabase keys. If Discord fails, the ticket is still created.
- **Live Bot screen.** A "Bot screen" button opens a small window with a screenshot of the bot browser about once per second and one line for the current action. Screenshots stop when the window is closed.
- **Background mode.** Closing the main window hides the app to the Windows notification area or the macOS menu bar. The bot keeps working. The tray menu or the Quit button really stops the app.
- **Automatic GlobalExam sign-in and invisible browser.** The user enters the GlobalExam email and password in Settings. The bot signs in by itself in a headless browser. Licence login, device slots and multi mode are unchanged.
- **Automatic activity navigation.** From the GlobalExam home page, the bot opens the active parcours, closes cookie/tutorial/feedback pop-ups, picks a not-DONE activity (even without a Continuer button), reads the right answer from the page JSON and answers as before. The real URLs, CSS selectors and button texts live in `client/orbit/globalexam.py`.
- **Planned release files.** `Global-Exam-Bot-3.7.13-windows-x64.zip` and `Global-Exam-Bot-3.7.13-macOS.dmg`.

## 3.7.12

### Français

Cette version fait en sorte qu’une mise à jour ou une nouvelle installation remplace ou supprime l’ancienne version sur Windows et macOS. Les réglages, l’historique, la session de licence et les journaux sont conservés.

- **Mise à jour Windows.** Le nouvel exe remplace l’ancienne installation dans `%LOCALAPPDATA%\Global Exam Bot`. Les anciens exe, fichiers `.version`, copies `.previous`, archives et dossiers de version sont supprimés, y compris les anciens dossiers `OrbitAutoPilot` et `Global Exam Bot` de `%LOCALAPPDATA%` et `%LOCALAPPDATA%\Programs`. Les fichiers de données inconnus restent en place.
- **Installation manuelle depuis le ZIP Windows.** Si l’utilisateur décompresse le nouveau ZIP et lance l’exe, l’application copie la nouvelle version dans le dossier standard, supprime l’ancienne copie et tous les anciens dossiers de programme, puis redémarre le nouvel exe. L’ancien exe décompressé est supprimé après la fermeture.
- **Installateur Gist et lanceur Windows.** `scripts/gist_installer.py` et le lanceur installent dans `%LOCALAPPDATA%\Global Exam Bot` et nettoient les anciens dossiers et fichiers.
- **Mise à jour et DMG macOS.** Le nouveau bundle remplace l’ancien dans `/Applications` ou `~/Applications`, dans le dossier `Global Exam Bot.app`. L’ancien bundle `OrbitAutoPilot.app`, les copies en double, les sauvegardes `.previous`, les dossiers `.new` et les dossiers temporaires `.orbit-update.*` sont supprimés. Au démarrage, l’application nettoie aussi les anciennes copies.
- **Fichiers de version.** `Global-Exam-Bot-3.7.12-windows-x64.zip` et `Global-Exam-Bot-3.7.12-macOS.dmg`.

### English

This release makes an update or a new installation replace or remove the old version on Windows and macOS. Settings, history, the licence session and logs are kept.

- **Windows update.** The new exe replaces the old install in `%LOCALAPPDATA%\Global Exam Bot`. Old exe files, `.version` files, `.previous` copies, archives and version folders are removed, including old `OrbitAutoPilot` and `Global Exam Bot` folders under `%LOCALAPPDATA%` and `%LOCALAPPDATA%\Programs`. Unknown user data files stay in place.
- **Windows manual ZIP install.** If the user unzips the new ZIP and runs the exe, the app copies the new version into the canonical folder, removes the old copy and old program folders, and restarts the new exe. The old extracted exe is deleted after it exits.
- **Gist installer and Windows launcher.** `scripts/gist_installer.py` and the launcher install into `%LOCALAPPDATA%\Global Exam Bot` and clean old folders and files.
- **macOS update and DMG install.** The new bundle replaces the old one in `/Applications` or `~/Applications` as `Global Exam Bot.app`. The old `OrbitAutoPilot.app` bundle, duplicate copies, `.previous` backups, `.new` copies and `.orbit-update.*` staging folders are removed. Startup also cleans old copies.
- **Release files.** `Global-Exam-Bot-3.7.12-windows-x64.zip` and `Global-Exam-Bot-3.7.12-macOS.dmg`.

## 3.7.11

### Français

Cette version corrige le plantage au démarrage de la version 3.7.10. Aucun autre comportement n’est modifié.

- **Démarrage Windows et macOS.** La carte « Actions » des réglages mélangeait deux gestionnaires de disposition Tk (`pack` et `grid`) dans le même cadre. Le tableau de bord ne pouvait pas se construire et l’application s’arrêtait à l’ouverture. Les boutons sont maintenant placés dans un cadre enfant dédié, avec la même grille à deux colonnes, les mêmes largeurs, espacements et libellés.
- **Fichiers de version.** `Global-Exam-Bot-3.7.11-windows-x64.zip` et `Global-Exam-Bot-3.7.11-macOS.dmg`.

### English

This release fixes the startup crash in version 3.7.10. No other behaviour changes.

- **Windows and macOS startup.** The settings Actions card mixed two Tk layout managers (`pack` and `grid`) in the same frame. The dashboard could not build and the app stopped during startup. The buttons now sit in a dedicated child frame, with the same two-column grid, widths, spacing and labels.
- **Release files.** `Global-Exam-Bot-3.7.11-windows-x64.zip` and `Global-Exam-Bot-3.7.11-macOS.dmg`.

## 3.7.10

### Français

Cette version corrige la fermeture immédiate de l’application sur macOS après une connexion réussie. Windows n’est pas modifié.

- **Passage connexion → tableau de bord sur macOS.** La fenêtre de connexion n’est plus détruite avant l’ouverture du tableau de bord. Elle est masquée et gardée en vie, comme l’écran de démarrage, pour éviter le plantage de Tk Aqua quand une fenêtre racine est détruite puis qu’une nouvelle est créée.
- **Erreur de démarrage visible et journalisée.** Si le tableau de bord ne s’ouvre pas après la connexion, l’erreur complète est écrite dans le journal de l’application et la fenêtre de connexion revient avec un message clair, au lieu de laisser l’application disparaître.
- **Fichiers de version.** `Global-Exam-Bot-3.7.10-windows-x64.zip` et `Global-Exam-Bot-3.7.10-macOS.dmg`.

**Mise à jour depuis une version macOS précédente.** L’application se ferme après la connexion sur les versions touchées : téléchargez `Global-Exam-Bot-3.7.10-macOS.dmg` depuis la page des versions, ouvrez le DMG et glissez **Global Exam Bot** dans **Applications** pour remplacer l’ancienne version. Sur Windows, la mise à jour intégrée reste identique.

### English

This release fixes the app closing immediately after a successful login on macOS. Windows is unchanged.

- **Login to dashboard handover on macOS.** The login window is no longer destroyed before the dashboard opens. It is hidden and kept alive, like the loading screen, to avoid the Tk Aqua crash when a root window is destroyed and a new one is created.
- **Startup errors are visible and logged.** If the dashboard does not open after login, the full error is written to the app log and the login window comes back with a clear message, instead of the app disappearing.
- **Release files.** `Global-Exam-Bot-3.7.10-windows-x64.zip` and `Global-Exam-Bot-3.7.10-macOS.dmg`.

**Update from a previous macOS version.** The app closes after login on affected versions: download `Global-Exam-Bot-3.7.10-macOS.dmg` from the release page, open the DMG and drag **Global Exam Bot** to **Applications** to replace the old version. Windows updates are unchanged.

## 3.7.9

### Français

Cette version publie quatre corrections ciblées, sans changement du moteur, des migrations SQL ni du design B.

- **Écrasement d’une licence dans l’espace propriétaire.** Quand l’acceptation d’une demande renvoie l’erreur « nom d’utilisateur déjà utilisé », une confirmation nomme le nom conflictuel et propose de remplacer la licence. Seule une confirmation explicite envoie `decide_account` avec le drapeau d’écrasement ; le choix par défaut est non. Textes en français et en anglais.
- **Essai de mise à jour Windows.** Le test CI Windows installe le ZIP publié précédent, exécute le nouvel assistant de mise à jour masqué, vérifie le fichier `.version` et la version de l’exécutable après redémarrage. Si l’ancienne version ne peut pas être téléchargée, le test est ignoré avec un message clair.
- **Petites corrections de mise en page.** La fenêtre de connexion garde la géométrie adaptée à l’écran au lieu d’être forcée en `960x700`. Les boutons d’action de licence de 150 px s’affichent sur deux colonnes dans la carte de 600 px au lieu d’être coupés.
- **Documentation de sécurité à jour.** `SECURITY.md` décrit maintenant les fichiers stockés, le chiffrement de la session, l’empreinte matérielle, les journaux, les rapports et tickets, les appels réseau et la clé propriétaire.
- **Fichiers de version.** `Global-Exam-Bot-3.7.9-windows-x64.zip` et `Global-Exam-Bot-3.7.9-macOS.dmg`.

**Mise à jour depuis la 3.7.8.** Cliquez sur **Mettre à jour maintenant** dans l’onglet **Mise à jour**.

### English

This release publishes four contained fixes. The engine, SQL migrations and design B are unchanged.

- **Licence overwrite in the owner panel.** When accepting a request returns the "username already used" error, a confirmation names the conflicting username and offers to replace the licence. Only an explicit confirmation calls `decide_account` with the overwrite flag; the default answer is no. Text is in French and English.
- **Windows update smoke test.** The Windows CI check installs the previous published ZIP, runs the new hidden update helper, verifies the `.version` sidecar and checks the executable version after restart. If the previous release cannot be downloaded, the check is skipped with a clear message.
- **Small layout fixes.** The login window keeps the screen-fitted geometry instead of being forced to `960x700`. The 150 px licence action buttons wrap into a two-column grid inside the 600 px card instead of being cut off.
- **Security documentation refreshed.** `SECURITY.md` now describes the local files, session encryption, device fingerprint, logs, reports and tickets, network calls and the owner key.
- **Release files.** `Global-Exam-Bot-3.7.9-windows-x64.zip` and `Global-Exam-Bot-3.7.9-macOS.dmg`.

**Update from 3.7.8.** Click **Update now** in the **Update** tab.

## 3.7.8

### Français

Cette version répare la mise à jour intégrée sur macOS. Seul le lanceur change ; le reste de l’application reste identique à la 3.7.7.

- **Mise à jour macOS fiabilisée.** Le DMG est monté, la nouvelle application est copiée dans un dossier temporaire à côté de l’application installée, sa version est vérifiée avant de toucher à l’ancienne, puis elle est remplacée par un déplacement atomique.
- **Signature et quarantaine nettoyées.** Les attributs de quarantaine et d’état de signature de l’ancienne application sont effacés sur la nouvelle copie avant la relance.
- **Retour arrière automatique.** Si la copie, la vérification, le remplacement ou la relance échoue, l’ancienne application est restaurée et un message clair en français ou en anglais s’affiche avec le lien de téléchargement. Aucune fenêtre de terminal n’est ouverte.
- **Essai réel en CI.** Le test de fumée installe le DMG publié précédent (3.7.7), applique la mise à jour avec le nouveau DMG, vérifie la version 3.7.8 et relance l’application avec `open`.
- **Fichiers de version.** `Global-Exam-Bot-3.7.8-windows-x64.zip` et `Global-Exam-Bot-3.7.8-macOS.dmg`.

**Mise à jour depuis la 3.7.7.** Cliquez sur **Mettre à jour maintenant** dans l’onglet **Mise à jour**. Les utilisateurs bloqués sur une version plus ancienne (3.6.0 ou 3.7.0) téléchargent le DMG 3.7.8 depuis la page des versions.

### English

This release fixes the in-app update on macOS. Only the launcher changes; the rest of the application is the same as 3.7.7.

- **Reliable macOS update.** The DMG is mounted, the new app is copied to a staging folder beside the installed app, its version is verified before the old app is touched, and it is swapped in with an atomic move.
- **Signature and quarantine cleared.** Quarantine and signature-state attributes from the old app are removed on the new copy before relaunching.
- **Automatic rollback.** If staging, verification, the swap or the relaunch fails, the previous app is restored and a clear French or English message shows the download link. No terminal window is opened.
- **Real CI smoke test.** The smoke test installs the previous published DMG (3.7.7), runs the updater with the new DMG, verifies version 3.7.8 and relaunches the app with `open`.
- **Release files.** `Global-Exam-Bot-3.7.8-windows-x64.zip` and `Global-Exam-Bot-3.7.8-macOS.dmg`.

**Update from 3.7.7.** Click **Update now** in the **Update** tab. Users on older versions (3.6.0 or 3.7.0) download the 3.7.8 DMG from the release page.

## 3.7.7

### Français

Cette version publie de nouveau le DMG macOS Universal2 avec le ZIP Windows.

- **DMG macOS rétabli.** La compilation macOS repasse sur le runner Intel `macos-15-intel`, où la fusion des composants universal2 fonctionne pour Apple silicon et Intel.
- **Aucun changement de l’application.** Le comportement, l’interface et les migrations SQL restent ceux de la 3.7.6.
- **Fichiers de version.** `Global-Exam-Bot-3.7.7-windows-x64.zip` et `Global-Exam-Bot-3.7.7-macOS.dmg`.

**Mise à jour depuis la 3.7.6.** Cliquez sur **Mettre à jour maintenant** dans l’onglet **Mise à jour**. Les utilisateurs Mac peuvent installer le DMG 3.7.7.

### English

This release publishes the Universal2 macOS DMG again together with the Windows ZIP.

- **macOS DMG restored.** The macOS build uses the Intel runner `macos-15-intel` again, where the universal2 wheel merge works for Apple silicon and Intel.
- **No application changes.** Behaviour, UI and SQL migrations are the same as 3.7.6.
- **Release files.** `Global-Exam-Bot-3.7.7-windows-x64.zip` and `Global-Exam-Bot-3.7.7-macOS.dmg`.

**Update from 3.7.6.** Click **Update now** in the **Update** tab. Mac users can install the 3.7.7 DMG.

## 3.7.6

### Français

Cette version termine la revue de code de la 3.7.3 et ajoute trois outils gratuits.

- **Lanceur et mise à jour plus sûrs.** Le script d’aide macOS protège la sauvegarde et la relance finale : un piège `EXIT` écrit un marqueur d’échec et rouvre l’application, et la commande `open` finale est vérifiée.
- **Retour arrière complet.** Le fichier `.version` est restauré avec l’exécutable. Il est écrit dans le ZIP Windows pendant la compilation et le contrôle de version échoue s’il manque.
- **Installation sur une plateforme sans fichier.** Un manifeste sans URL macOS n’installe plus l’ancien DMG 3.5.9 et un manifeste Windows sans empreinte ne compare plus le mauvais fichier : un message clair « pas encore disponible pour cette plateforme » s’affiche. Téléchargements temporisés, écriture atomique `os.replace` et message « fermez l’application et relancez Setup » si le fichier est verrouillé.
- **Version du lanceur.** `APP_VERSION` vient de `client/VERSION`. `launcher.py` est vérifié par `ruff` en CI et l’écriture dans la release est limitée aux tâches de publication.
- **Journaux plus sûrs.** Les libellés entre guillemets des lignes `[CLICK]`, `[CLICK TEXT]` et `[VALIDATE]` sont masqués. Le dossier des journaux est en 0700 et les fichiers en 0600.
- **Verrous nettoyés partout.** L’action « effacer les verrous » vide aussi ceux de `profiles/compte-1` et `profiles/compte-2`.
- **`multi.json` strict.** Seuls les vrais booléens sont acceptés.
- **Renouvellement en HTTPS.** L’URL de renouvellement doit commencer par `https://`, côté client et côté SQL.
- **Réseau plus juste.** Les erreurs de certificat TLS ne sont plus réessayées et les messages passent en i18n.
- **Clé propriétaire.** La variable d’environnement gagne sur le fichier, `SUPABASE_KEY` n’est plus accepté et la clé doit être une clé service role.
- **SQL plus sûr.** L’identifiant matériel principal est utilisé pour la connexion et les codes ; `register_device` est limité contre les essais répétés ; `request_account` a un plafond horaire global et un plafond de demandes en attente ; les compteurs de postes verrouillent la licence `for update` ; `decide_account` refuse d’écraser une licence d’un autre nom sauf demande explicite ; `redeem_discount_code` est révoqué pour `anon`.
- **Détection de champs et clics de texte.** La détection des champs reste dans la zone de question et dépend du type de question. Les clics texte visent uniquement les options de réponse, cliquent le conteneur une fois et ne coupent pas les mots des questions à cases à cocher.
- **Mode multi plus fiable.** L’attachement CDP est réessayé 12 s, une erreur est temporaire tant que le navigateur vit, et la bonne page est choisie par son URL. Le navigateur visible n’utilise plus les options de fenêtre cachée, avec `DEVNULL`, `close_fds`, contrôle des ports 9222 et 9223 et attente du processus et du point de débogage. Au démarrage, un mode multi resté actif est remis à désactivé avec un message clair ; l’arrêt du moteur du compte 2 est géré et le redémarrage relance les deux comptes.
- **Auto-test du mode multi.** Bouton sur la page Mode multi : navigateurs, profils, ports 9222 et 9223, verrous anciens et point de débogage par compte, une ligne pass/fail par contrôle, et « Copier le rapport ».
- **Analyseur de page à sec.** Dans Réglages, « Analyser cette page » lit la question sans cliquer : type, options trouvées, état de Valider, sélecteurs et éléments manquants, avec copie et enregistrement.
- **Suivi des tickets.** Nouvelle fonction SQL `list_my_support_tickets`, vérifiée par l’appareil enregistré, et affichage du numéro, du statut, de la réponse et des dates sur la page Support.
- **Propriétaire : licences qui expirent.** Compteur « Expire dans 7 jours », filtre dédié et boutons « Prolonger de 7 jours » et « Prolonger de 30 jours ».
- **Fichiers de version.** `Global-Exam-Bot-3.7.6-windows-x64.zip` et `Global-Exam-Bot-3.7.6-macOS.dmg` quand elle est publiée.

**Mise à jour depuis la 3.7.5.** Cliquez sur **Mettre à jour maintenant** dans l’onglet **Mise à jour**. Le propriétaire doit appliquer la migration SQL `20261216120000_review_376.sql` après les migrations existantes.

### English

This release finishes the v3.7.3 code review and adds three free tools.

- **Safer launcher and updater.** The macOS helper script guards the backup and final relaunch: an `EXIT` trap writes a failure marker and reopens the app, and the final `open` is checked.
- **Complete rollback.** The `.version` sidecar is restored with the executable. It is written into the Windows ZIP during the build and staged version verification fails when it is missing.
- **Setup on an unsupported platform.** A manifest without a macOS URL no longer installs the old 3.5.9 DMG, and a Windows manifest without a digest no longer compares the wrong file: a clear "not available for this platform yet" message is shown. Downloads have timeouts, writes use `os.replace`, and a locked file shows "close the app and run Setup again".
- **Launcher version.** `APP_VERSION` comes from `client/VERSION`. CI lints `launcher.py`, and `contents: write` is limited to publish jobs.
- **Safer logs.** Quoted labels in `[CLICK]`, `[CLICK TEXT]` and `[VALIDATE]` lines are redacted. The log directory is 0700 and files are 0600.
- **All locks cleared.** Clear locks also removes locks in `profiles/compte-1` and `profiles/compte-2`.
- **Strict `multi.json`.** Only real booleans are accepted.
- **HTTPS renewal.** The renewal URL must start with `https://`, in the client and in SQL.
- **Fairer network retries.** TLS certificate errors are not retried, and strings use i18n.
- **Owner key.** The environment variable wins over the file, `SUPABASE_KEY` is dropped, and the key must be a service-role key.
- **Hardened SQL.** The primary hardware id is used for login and approval codes; `register_device` shares the password-attempt lockout; `request_account` has a global hourly cap and a pending-row cap; slot counting locks the licence `for update`; `decide_account` rejects overwriting another username's licence unless explicitly asked; `redeem_discount_code` is revoked from `anon`.
- **Field detection and text clicks.** Field detection stays inside the question area and follows the question type. Text clicks target answer options only, click the option container once, and do not word-split checkbox questions.
- **More reliable multi mode.** CDP attach retries for 12 s, a failure stays transient while the browser process is alive, and the page matching the start URL is chosen. The visible browser no longer uses hidden-window flags, uses `DEVNULL` and `close_fds`, checks ports 9222 and 9223, and polls the process and debugging endpoint. On startup, a leftover multi session resets to disabled with a clear message; account 2 `engine_stopped` restarts it, and manual restart restarts both accounts.
- **Multi-mode self-test.** Button on the Mode multi page: browsers, profiles, ports 9222 and 9223, stale locks and per-account debug endpoint, one pass/fail line per check, and "Copy report".
- **Dry-run page analyzer.** In Settings, "Analyze this page" reads the current page without clicking: question type, found options, Valider state, matched selectors and missing pieces, with copy and save.
- **Ticket follow-up.** New SQL function `list_my_support_tickets`, checked against the registered device, shown on the Support page with ticket number, status, reply and dates.
- **Owner expiring licences.** "Expiring in 7 days" count, filter, and "Extend 7 days" and "Extend 30 days" buttons.
- **Release files.** `Global-Exam-Bot-3.7.6-windows-x64.zip` and `Global-Exam-Bot-3.7.6-macOS.dmg` when published.

**Update from 3.7.5.** Click **Update now** in the **Update** tab. The owner must apply SQL migration `20261216120000_review_376.sql` after the existing migrations.

## 3.7.5

### Français

Cette version corrige les points remontés par la revue de code de la 3.7.3 et ajoute trois petits outils gratuits.

- **Mise à jour Windows plus fiable.** Le programme d’installation caché n’abandonne plus après 180 s quand un lot tourne encore. Il attend la fermeture réelle de l’application. L’attente couvre aussi le mode multi.
- **Intégration Windows sans version figée.** Le test de mise à jour réelle Windows choisit tout seul la version actuelle et la version publiée précédente, et se saute proprement s’il n’y a pas de version précédente.
- **Bouton propriétaire visible tout de suite.** Le bouton étoile est créé pour tout le monde puis affiché dès que la licence propriétaire est connue, y compris après une connexion ou une reprise automatique.
- **Mode multi sans blocage.** Activer le mode multi redémarre le moteur en place au lieu de réinitialiser un moteur encore actif.
- **Cache de licence hors ligne protégé.** Le cache est lié à une empreinte de la clé de licence, vérifie tous ses champs et refuse les dates futures, `NaN` et `Infinity`.
- **Validation plus stricte.** Un bouton Valider disparu ne compte plus comme accepté, et une page de correction ou de résultat déjà ouverte ne compte pas comme un passage. Les pages de correction et d’introduction réessaient une fois avant de s’arrêter.
- **Bonnes réponses reconnues.** Les options marquées `is_correct` ou `correct` sont acceptées. Si aucune option n’est marquée correcte et que le mode erreur volontaire est désactivé, le bot s’arrête avec un message clair au lieu de cliquer partout.
- **Boutons Démarrer et Pause synchronisés.** Ils se remettent à jour à la fin d’un lot, à l’arrêt du moteur et dans le mode multi.
- **Interface sans appels Tk depuis les fils de fond.** Les mises à jour passent par une seule file lue par la boucle principale.
- **Fenêtre adaptée à la grille.** La taille vient des constantes du design (1120 × 760, minimum 1080 × 620) et une géométrie mémorisée est ramenée dans l’écran.
- **Historique fidèle.** Une ligne arrêtée est remplacée par la version reprise puis terminée du même lot.
- **Fichiers de réglages et de lot protégés.** `NaN` et `Infinity` ne bloquent plus le démarrage.
- **Formulaire de compte lisible.** Le thème clair utilise le fond des champs et la couleur discrète du design.
- **Garde « Arrêter, ne pas passer ».** Activée par défaut dans **Réglages**, elle refuse Valider et tout bouton suivant sans réponse confirmée, met le lot en pause sur la question avec un message clair et un bouton **Réessayer**.
- **Résumé de fin de lot.** Une carte montre les activités terminées, les réponses, le score, la durée et la raison de l’arrêt, avec **Voir l’historique** et **Lancer un autre lot**.
- **Filtre de compte dans l’historique.** En mode multi, l’historique propose **Tous / Compte 1 / Compte 2** et affiche les totaux par compte.
- **Fichiers de version.** `Global-Exam-Bot-3.7.5-windows-x64.zip` et `Global-Exam-Bot-3.7.5-macOS.dmg` quand elle est publiée.

**Mise à jour depuis la 3.7.4.** Cliquez sur **Mettre à jour maintenant** dans l’onglet **Mise à jour**. Sur Windows, le programme d’installation caché remplace le fichier et redémarre la nouvelle version.

### English

This release fixes the points from the v3.7.3 code review and adds three small free tools.

- **More reliable Windows update.** The hidden installer no longer gives up after 180 s while a batch is still running. It waits until the app really exits. The busy check now includes multi mode.
- **Windows CI without a fixed version.** The real Windows update check picks the current and previous published versions by itself and skips cleanly when no previous release exists.
- **Owner button shown on handoff.** The star button is created for everyone and packed as soon as an owner licence is known, including after sign-in and automatic resume.
- **Multi mode no longer wedges account 1.** Turning it on asks a live engine to restart in place instead of resetting a controller that is still running.
- **Offline licence cache hardened.** The cache is bound to a hash of the licence key, validates every field and rejects future times, `NaN` and `Infinity`.
- **Stricter validation.** A vanished Valider button no longer counts as accepted, and an already-open correction or result page does not count as advancing. Correction and intro pages retry once before stopping.
- **More right-answer fields.** `is_correct` and `correct` are accepted. When no option is marked right and sabotage is off, the bot stops with a clear message instead of clicking every option.
- **Start and Pause stay in sync.** Buttons refresh at batch completion, engine stop and in multi mode.
- **No Tk calls from worker threads.** UI updates go through one queue drained by the main thread.
- **Window fits the grid.** Size comes from the design constants (1120 × 760, minimum 1080 × 620) and remembered geometry is clamped on screen.
- **History keeps completed row.** A stopped row is replaced by the resumed and completed row with the same batch id.
- **Settings and batch files hardened.** `NaN` and `Infinity` no longer crash startup.
- **Account request form readable.** The light theme uses the surface field colour and muted placeholder colour.
- **Stop, do not skip guard.** On by default in **Settings**. It refuses Valider and any next control without a confirmed answer, pauses on the current slide with a clear message and a **Retry** button.
- **Post-batch summary card.** Shows activities completed, answers given, score, duration and stop reason, with **View history** and **Start another batch**.
- **History account filter.** In multi mode, **All / Account 1 / Account 2** filters the history and shows totals per account.
- **Release files.** `Global-Exam-Bot-3.7.5-windows-x64.zip` and `Global-Exam-Bot-3.7.5-macOS.dmg` when published.

**Update from 3.7.4.** Click **Update now** in the **Update** tab. On Windows, the hidden installer replaces the file and restarts the new version.

## 3.7.4

### Français

Cette version corrige les questions passées sans réponse sur Windows.

- **Réponse vérifiée avant validation.** Le bot sélectionne la réponse, vérifie qu’un bouton radio ou une case à cocher est bien coché, puis clique sur **Valider** et sur le bouton suivant.
- **Aucune question passée sans réponse.** Si aucune réponse ne s’enregistre, le bot écrit la raison dans le journal, met le lot en pause et ne clique ni sur **Suivant**, ni sur **Passer**, ni sur **Passer la question**.
- **Contrôles de passage protégés.** Les boutons **Passer** et **Passer la question** ne peuvent plus être confondus avec **Suivant** ou avec un ancien sélecteur enregistré.
- **Suite du correctif 3.7.3.** La mise à jour Windows cachée, l’absence de fenêtre de terminal, l’onglet **Mise à jour** et le redémarrage sur la nouvelle version restent inchangés.
- **Fichiers de version.** `Global-Exam-Bot-3.7.4-windows-x64.zip` et `Global-Exam-Bot-3.7.4-macOS.dmg` quand elle est publiée.

**Mise à jour depuis la 3.7.3.** Cliquez sur **Mettre à jour maintenant** dans l’onglet **Mise à jour**. Sur Windows, le programme d’installation caché remplace le fichier et redémarre la nouvelle version.

### English

This release fixes questions that were skipped without an answer on Windows.

- **Answer confirmed before validation.** The bot selects the answer, confirms that a radio button or checkbox is checked, then clicks **Valider** and the next button.
- **No question skipped without an answer.** If no answer registers, the bot logs the reason, pauses the batch, and clicks neither **Suivant**, **Passer**, nor **Passer la question**.
- **Protected navigation controls.** **Passer** and **Passer la question** can no longer be matched as **Suivant** or as an old saved selector.
- **Follows 3.7.3 update work.** The hidden Windows updater, no terminal window, the **Update** tab and restart on the new version are unchanged.
- **Release files.** `Global-Exam-Bot-3.7.4-windows-x64.zip` and `Global-Exam-Bot-3.7.4-macOS.dmg` when published.

**Update from 3.7.3.** Click **Update now** in the **Update** tab. On Windows, the hidden installer replaces the file and restarts the new version.

## 3.7.3

### Français

Cette version corrige la mise à jour Windows et ajoute l’onglet **Mise à jour** approuvé.

- **Mise à jour Windows fiable.** Le programme d’installation est lancé entièrement caché : aucune fenêtre de terminal ni de PowerShell n’apparaît, sur Windows comme sur macOS. Il attend la fermeture réelle de l’application, remplace le fichier `.exe`, vérifie le SHA-256 et la version, puis redémarre automatiquement la nouvelle application. L’application force sa fermeture si la fenêtre ne répond plus, pour que l’installation ne reste jamais bloquée.
- **Erreurs claires.** En cas d’échec, l’ancienne version est restaurée et relancée. L’écran **Mise à jour** affiche l’erreur exacte avec le bouton **Télécharger la 3.7.3**.
- **Nouvel onglet Mise à jour.** Une icône **↻** dans la barre de gauche ouvre l’écran **Mise à jour** : carte de progression de 600 px, barre de progression réelle en octets reçus, pourcentage, quatre étapes (vérification, téléchargement, installation, redémarrage automatique), pastille **3.7.3 disponible**, cartes **ÉTAT** et **EN CAS D’ÉCHEC**. Les textes sont identiques en français et en anglais.
- **Bouton Mettre à jour maintenant.** Quand une nouvelle version est trouvée, l’écran affiche **Mettre à jour maintenant** ; quand elle est installée, il affiche **Tu as la dernière version (3.7.3)**.
- **Fichiers de version.** `Global-Exam-Bot-3.7.3-windows-x64.zip` et `Global-Exam-Bot-3.7.3-macOS.dmg` quand elle est publiée.

**Ce que vous devez faire depuis la 3.7.2.** La 3.7.2 ne sait pas installer sa propre mise à jour correctement : téléchargez une seule fois `Global-Exam-Bot-3.7.3-windows-x64.zip` depuis la page des versions, décompressez-le et remplacez `Global Exam Bot.exe` dans votre dossier par le nouveau fichier, puis lancez-le. Les mises à jour suivantes se feront seules depuis l’onglet **Mise à jour**. Sur macOS, ouvrez le DMG et glissez **Global Exam Bot** dans **Applications**.

### English

This release fixes the Windows updater and adds the approved **Update** tab.

- **Reliable Windows update.** The installer helper now runs fully hidden: no console, terminal or PowerShell window appears, on Windows or macOS. It waits for the app to actually close, replaces the `.exe`, verifies SHA-256 and the version, then restarts the new app automatically. The app forces its own exit if the window ever stalls, so an update cannot hang half-closed.
- **Clear errors.** On failure, the previous version is restored and relaunched. The **Update** screen shows the exact error with a **Download 3.7.3** button.
- **New Update tab.** A **↻** icon in the left rail opens the **Update** screen: a 600 px progress card, a real progress bar driven by received bytes, a percentage, four steps (version check, download, installation, automatic restart), a **3.7.3 available** pill, and the **STATE** and **IF IT FAILS** cards. French and English texts are identical in layout and width.
- **Update now button.** When a new version is found, the screen shows **Update now**; when installed, it shows **You have the latest version (3.7.3)**.
- **Release files.** `Global-Exam-Bot-3.7.3-windows-x64.zip` and `Global-Exam-Bot-3.7.3-macOS.dmg` when published.

**What to do from 3.7.2.** The 3.7.2 updater cannot install its own update reliably: download `Global-Exam-Bot-3.7.3-windows-x64.zip` once from the release page, extract it and replace `Global Exam Bot.exe` in your folder with the new file, then run it. Later updates install themselves from the **Update** tab. On macOS, open the DMG and drag **Global Exam Bot** to **Applications**.

## 3.7.2

### Français

Cette version installe l’interface Design B, le mode multi et un bouton de mise à jour qui répond toujours.

- **Écrans Design B.** Une bande d’icônes, deux colonnes et des largeurs fixes en français comme en anglais : rien ne bouge quand on change de langue.
- **Historique sur 14 jours.** Le graphique montre les 14 derniers jours avec la ligne des scores.
- **Mode multi.** Deux comptes GlobalExam sur un même ordinateur avec Edge et Chrome, un profil par navigateur.
- **Bouton de mise à jour toujours actif.** Le bouton de l’en-tête n’est jamais grisé. Il affiche **Version 3.7.2**, puis **Mise à jour 3.7.2** quand une version est disponible. Un clic vérifie la mise à jour et affiche **Vérification…**, puis **Vous avez la dernière version (3.7.2)** ou la fenêtre **Mettre à jour maintenant / Plus tard**. Après **Plus tard**, un nouveau clic rouvre la fenêtre.
- **Journal de mise à jour détaillé.** Le journal écrit une ligne par étape : vérification, manifeste trouvé, pourcentage de téléchargement, SHA-256 vérifié, programme d’installation lancé, redémarrage. En cas d’échec, l’erreur s’affiche avec le bouton **Télécharger la 3.7.2**.
- **Nettoyage de la 3.7.1.** Aucun code de réduction, aucun menu en haut, aucune fenêtre de terminal, et les boutons de longueur **Court · 10**, **Normal · 20**, **Tout l’examen** et **Autre nombre…**.
- **Fichiers de version.** `Global-Exam-Bot-3.7.2-windows-x64.zip` et `Global-Exam-Bot-3.7.2-macOS.dmg` quand elle est publiée.

**Ce que vous devez faire pour mettre à jour.** Cliquez sur le bouton de mise à jour dans l’en-tête, puis sur **Mettre à jour maintenant**. Sinon, téléchargez le ZIP Windows depuis la page des versions, décompressez-le dans un dossier accessible en écriture et lancez `Global Exam Bot.exe`. Sur macOS, ouvrez le DMG et glissez **Global Exam Bot** dans **Applications**.

### English

This release ships the Design B screens, multi mode and an update button that always answers.

- **Design B screens.** An icon strip, two columns and fixed widths in French and English keep everything in place when you switch language.
- **14-day history chart.** The chart shows the last 14 days with the score line.
- **Mode multi.** Two GlobalExam accounts on one computer with Edge and Chrome, one profile per browser.
- **Update button always active.** The header button is never greyed out. It shows **Version 3.7.2**, then **Update 3.7.2** in the accent colour when an update is available. A click checks for updates and shows **Checking…**, then **You have the latest version (3.7.2)** or the **Update now / Later** popup. After **Later**, another click reopens the popup.
- **Detailed update log.** The log writes one line per step: check, manifest found, download percent, SHA-256 verified, helper started, restart. On failure, the error is shown with a **Download 3.7.2** button.
- **3.7.1 cleanup.** No discount code, no top menus, no terminal window, and the batch-length buttons **Short · 10**, **Normal · 20**, **Whole exam** and **Other number…**.
- **Release files.** `Global-Exam-Bot-3.7.2-windows-x64.zip` and `Global-Exam-Bot-3.7.2-macOS.dmg` when published.

**What to do to update.** Click the update button in the header, then **Update now**. Or download the Windows ZIP from the release page, extract it to a writable folder and run `Global Exam Bot.exe`. On macOS, open the DMG and drag **Global Exam Bot** to **Applications**.

## 3.7.1

### Français

Cette version rend les mises à jour fiables, installe la nouvelle interface avec le mode multi et ajoute les comptes approuvés, les appareils, le renouvellement, les tickets de support, le rythme humain et l’espace propriétaire.

- **Un seul bouton de mise à jour.** Le bouton de mise à jour est dans l’en-tête. La fenêtre propose **Mettre à jour maintenant** ou **Plus tard**.
- **Code de réduction retiré.** Le code de réduction est retiré partout dans l’application.
- **Menus déplacés dans Réglages.** Les trois menus en haut à gauche sont retirés ; tout est déplacé dans **Réglages**.
- **Nouvelle interface.** Une bande d’icônes, deux colonnes et des largeurs fixes : rien ne bouge quand on passe de FR à EN.
- **Longueur du lot.** Trois boutons **Court · 10**, **Normal · 20** et **Tout l’examen**, plus **Autre nombre…**.
- **Historique sur 14 jours.** Le graphique montre les 14 derniers jours avec la ligne des scores.
- **Mode multi.** Deux comptes GlobalExam sur un même ordinateur avec Edge et Chrome, un profil par navigateur.
- **Aucune fenêtre de terminal.** L’application n’ouvre pas de fenêtre de terminal sur Windows ni sur macOS.
- **Mise à jour corrigée.** L’ancienne version remplace maintenant vraiment le fichier installé. Après le redémarrage, l’application vérifie et affiche la version qu’elle utilise. Une fenêtre propose la nouvelle version ; **Plus tard** la reporte de 24 heures.
- **Créer un compte.** Le bouton **Créer un compte** sur l’écran de connexion envoie une demande au propriétaire. Vous pouvez vous connecter après son accord. Une demande refusée reste visible avec son motif.
- **Mes appareils.** Chaque licence a 3 emplacements par défaut (1 à 5). Le premier ordinateur s’enregistre seul. Un nouvel ordinateur affiche un code machine ; le propriétaire vous donne un code à usage unique, valable 24 heures. **Mes appareils** liste les ordinateurs et permet d’en retirer un. Deux ordinateurs peuvent travailler en même temps.
- **Vérification avant le lot.** Avant chaque lot, l’application vérifie la licence, le navigateur et la page GlobalExam. Si une vérification échoue, le lot ne démarre pas ; corrigez le problème puis cliquez sur **Relancer les vérifications**.
- **Tolérance hors ligne de 12 heures.** Sans connexion, l’application accepte une licence vérifiée depuis moins de 12 heures. Passé ce délai, reconnectez-vous à Internet et réessayez.
- **Clic Valider sur macOS.** La validation retrouve le bouton **Valider** même quand il est difficile à atteindre. Le bouton **Tester le clic** affiche le résultat du test.
- **Renouvellement.** Un bandeau de renouvellement apparaît quand la licence approche de sa fin, avec le bouton **Renouveler**, le lien et le message du propriétaire.
- **Rythme humain.** Le réglage **Rythme humain** ajoute des pauses aléatoires entre les questions. L’estimation du temps compte ces pauses.
- **Ticket de support.** Après le rapport local, une ligne facultative **Que s'est-il passé ?** et le bouton **Envoyer au propriétaire** créent un ticket. Le numéro s’affiche clairement. Si le réseau échoue, le rapport reste enregistré et l’envoi peut être réessayé.
- **Mode furtif retiré.** L’application n’utilise plus de mode furtif.
- **Espace propriétaire.** Le propriétaire voit **Espace propriétaire** dans le menu. Il peut accepter ou refuser les demandes de compte, puis bloquer, débloquer, prolonger, changer l’offre ou régler le nombre d’appareils. Il voit aussi la section **Tickets** et peut répondre ou clôturer un ticket. Chaque action demande une confirmation et affiche la réponse du serveur. Sans clé de service sur la machine, l’espace reste en lecture seule et indique le fichier à créer.
- **Nouveaux noms de fichiers.** Les fichiers de version s’appellent `Global-Exam-Bot-3.7.1-macOS.dmg` et `Global-Exam-Bot-3.7.1-windows-x64.zip`.

**Ce que vous devez faire pour mettre à jour.** Utilisez **Mises à jour** dans l’application, ou installez le nouveau fichier depuis la page des versions. Sur macOS, ouvrez le DMG et glissez **Global Exam Bot** dans **Applications**. Sur Windows, décompressez le ZIP dans un dossier accessible en écriture et lancez `Global Exam Bot.exe`. Si macOS bloque l’application, faites un clic droit dessus puis choisissez **Ouvrir**.

**Ce que le propriétaire doit exécuter dans Supabase, dans cet ordre :**

1. `supabase/migrations/20261215170000_plans_and_discount_codes.sql`
2. `supabase/migrations/20261215180000_account_requests.sql`
3. `supabase/migrations/20261215190000_device_slots_and_approval_codes.sql`
4. `supabase/migrations/20261215200000_owner_panel.sql`
5. `supabase/migrations/20261215210000_renewal.sql`
6. `supabase/migrations/20261215220000_support_tickets.sql`

Exécutez chaque fichier dans l’éditeur SQL de Supabase après la migration de verrouillage déjà en place. Pour l’espace propriétaire, créez `owner_key.json` dans le dossier de données de l’application avec `SUPABASE_URL` et `SUPABASE_SERVICE_ROLE_KEY`, ou définissez ces variables d’environnement. Ne partagez jamais cette clé.

### English

This release makes updates reliable, installs the new interface with multi mode and adds approved accounts, devices, renewal, support tickets, human rhythm and the owner panel.

- **One update button.** The update button is in the header. The popup offers **Mettre à jour maintenant / Update now** or **Plus tard / Later**.
- **Discount code removed.** The discount code is removed everywhere in the app.
- **Menus moved to Settings.** The three top-left menus are removed; everything is moved into **Réglages / Settings**.
- **New interface.** An icon strip, two columns and fixed widths keep everything in place when you switch FR ↔ EN.
- **Batch length.** Three buttons **Court · 10 / Short · 10**, **Normal · 20** and **Tout l’examen / Whole exam**, plus **Autre nombre… / Other number…**.
- **14-day history chart.** The chart shows the last 14 days with the score line.
- **Multi mode.** Two GlobalExam accounts on one PC with Edge and Chrome, one profile per browser.
- **No terminal window.** The app opens no terminal window on Windows or macOS.
- **Update fixed.** Old builds now really replace the installed file. After restart, the app checks and shows the version it runs. A popup offers the new version; **Later** snoozes it for 24 hours.
- **Create account.** The **Create account** button on the login screen sends a request to the owner. You can sign in after approval. A refused request stays with its reason.
- **My devices.** Each licence has 3 slots by default (1 to 5). The first computer registers itself. A new computer shows a machine code; the owner gives you a one-time code that expires after 24 hours. **My devices** lists the computers and lets you remove one. Two computers can run at the same time.
- **Check before a batch.** Before each batch, the app checks the licence, the browser and the GlobalExam page. If a check fails, the batch does not start; fix the problem and click **Retry checks**.
- **12-hour offline tolerance.** Without a connection, the app accepts a licence checked less than 12 hours ago. After that, connect to the internet and retry.
- **Valider click on macOS.** Validation finds the **Valider** button even when it is hard to reach. The **Test click** button shows the test result.
- **Renewal.** A renewal banner appears when the licence is near its end, with the **Renew** button, link and message from the owner.
- **Human rhythm.** The **Human rhythm** setting adds random pauses between questions. The time estimate counts these pauses.
- **Support ticket.** After the local report, an optional **What happened?** line and the **Send to owner** button create a ticket. The ticket number shows clearly. If the network fails, the report stays saved and you can retry the send.
- **Stealth mode removed.** The app no longer uses a stealth mode.
- **Owner panel.** The owner sees **Owner panel** in the menu. They can accept or refuse account requests, then block, unblock, extend, change the plan or set device slots. They also see the **Tickets** section and can reply or close a ticket. Each action asks for confirmation and shows the server answer. Without the service key on the machine, the panel stays read-only and shows the file to create.
- **New file names.** Release files are named `Global-Exam-Bot-3.7.1-macOS.dmg` and `Global-Exam-Bot-3.7.1-windows-x64.zip`.

**What you must do to update.** Use **Updates** in the app, or install the new file from the releases page. On macOS, open the DMG and drag **Global Exam Bot** to **Applications**. On Windows, unzip the ZIP to a writable folder and run `Global Exam Bot.exe`. If macOS blocks the app, right-click it and choose **Open**.

**Owner: run these SQL files in Supabase in this order:**

1. `supabase/migrations/20261215170000_plans_and_discount_codes.sql`
2. `supabase/migrations/20261215180000_account_requests.sql`
3. `supabase/migrations/20261215190000_device_slots_and_approval_codes.sql`
4. `supabase/migrations/20261215200000_owner_panel.sql`
5. `supabase/migrations/20261215210000_renewal.sql`
6. `supabase/migrations/20261215220000_support_tickets.sql`

Run each file in the Supabase SQL editor after the licence-lock migration already in place. For the owner panel, create `owner_key.json` in the app data folder with `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY`, or set the same environment variables. Never share this key.

## 3.7.0

This release adds automatic recovery for changed pages, one-file support reports, live batch progress, history with graphs, and licence plans with discount codes.

- **Changed buttons repaired automatically.** The engine tries the current GlobalExam controls, then uses the learned fallback resolver and reports a page change instead of stopping on a renamed button.
- **One-file support report.** A single ZIP holds diagnostics, the recent log, settings with secrets masked, and saved page-change evidence for support.
- **Live batch progress.** The dashboard shows the current activity and question, batch and activity bars, elapsed time, a recent-pace estimate, answers, and a score only when the page shows right or wrong data. Paused, page-changed, licence-invalid and finished states are clear.
- **History with graphs.** Finished and stopped batches are saved to an append-only JSONL file. The History view shows today and this week totals, 14-day time bars, a score line when scores exist, and the last 20 batches.
- **Plans and discount codes.** Licences can use week, month or exam plans with start and end dates, device limits and active, expired or blocked states. The dashboard shows the plan and days left. A discount code can be applied from the login screen, with server-side checks and one redemption per licence.

**Owner action before using plans and discount codes:** run `supabase/migrations/20261215170000_plans_and_discount_codes.sql` in the Supabase SQL editor after the existing licence-lock migration. Existing sign-in remains usable until then, but the new plan and code features need this SQL.

**Owner action before using device slots:** run `supabase/migrations/20261215190000_device_slots_and_approval_codes.sql` after that one. It gives each licence 3 device slots, adds the one-time approval codes and the Mes appareils view, and limits the app to 2 running computers.

**Install on macOS:** download `Global-Exam-Bot-3.7.0-macOS.dmg` below, open it, drag `Global Exam Bot.app` to Applications, then open the app. **Install on Windows:** download `Global-Exam-Bot-3.7.0-windows-x64.zip` below, extract it to a writable folder, then run `Global Exam Bot.exe`.

**Updating from 3.6.0.** Click **Updates** in the app, or restart the app and let it check. On macOS you can also run `/Applications/Global Exam Bot.app/Contents/MacOS/Global Exam Bot --update` after the release appears. macOS 11 or newer is required.

**macOS first launch.** This build is not notarized by Apple. If macOS blocks the app, right-click `Global Exam Bot.app` and choose **Open**, or allow it in **System Settings → Privacy & Security**.

## 3.6.0

This release adds the Night Orbit look, 24-7 mode and the complete Windows self-update path.

- **Night Orbit look.** Every OrbitAutoPilot screen now uses the Night Orbit appearance, including the login window, dashboard, dialogs and dark and light modes.
- **24-7 mode.** A new Preferences switch starts the app with the system, keeps one instance running with a single-instance lock, resumes the saved batch after a restart and restarts the engine after a short disconnect. The supervisor stops after a completed batch so the next scheduled start can run.
- **Windows automatic update.** On Windows the app now downloads the new exe, checks its SHA-256 digest, waits for the running exe and bootloader to release the file, keeps a rollback copy and starts the new version. Update failures show clear localized messages in English and French.
- **Automatic update from 3.5.9.** Users on 3.5.9 see this release as an automatic update: the app reads the release manifest, compares the version, downloads the right build for macOS or Windows and checks its SHA-256 before install.

**Install on macOS:** download `OrbitAutoPilot-3.6.0-universal2.dmg` below, open it, drag `OrbitAutoPilot.app` to Applications, then open the app. **Install on Windows:** download `OrbitAutoPilot-3.6.0-windows-x64.zip` below, extract it to a writable folder, then run `OrbitAutoPilot.exe`.

**Updating from 3.5.9.** Click **Updates** in the app, or restart the app and let it check. On macOS you can also run `/Applications/OrbitAutoPilot.app/Contents/MacOS/OrbitAutoPilot --update` after the release appears. macOS 11 or newer is required.

**macOS first launch.** This build is not notarized by Apple. If macOS blocks the app, right-click `OrbitAutoPilot.app` and choose **Open**, or allow it in **System Settings → Privacy & Security**.

## 3.5.9

This hotfix fixes a crash when the dashboard opens in 3.5.8.

- **Dashboard crash fixed.** A stray `self.` in the dashboard code made the app fail after login with `AttributeError: '_tkinter.tkapp' object has no attribute 'self'` on Windows and macOS. The line is corrected, and a new test builds the dashboard widgets in CI so this cannot reach a release again.
- **Login unchanged.** The secure licence login and heartbeat from 3.5.8 are unchanged.
- **Update from older versions.** Users on 3.5.6 or older still need this build because the old database tables are locked. Users on 3.5.8 must replace it with 3.5.9.

**Install on macOS:** download `OrbitAutoPilot-3.5.9-universal2.dmg` below, open it, drag `OrbitAutoPilot.app` to Applications, then open the app. **Install on Windows:** download `OrbitAutoPilot-3.5.9-windows-x64.zip` below, extract it to a writable folder, then run `OrbitAutoPilot.exe`.

**Updating from an older build.** Quit the old app, then install the 3.5.9 build. On macOS you can also run `/Applications/OrbitAutoPilot.app/Contents/MacOS/OrbitAutoPilot --update` after the release appears. macOS 11 or newer is required.

**macOS first launch.** This build is not notarized by Apple. If macOS blocks the app, right-click `OrbitAutoPilot.app` and choose **Open**, or allow it in **System Settings → Privacy & Security**.

## 3.5.8

This release follows the Supabase licence database lock and updates the launcher fallback to 3.5.8.

- **Database lock applied.** The legacy licence tables (`licenses`, `active_sessions`, `hwid_blacklist`) and the old `app_settings` table now have row-level security on. Direct access for the public role is removed. Plain-text passwords are replaced by bcrypt hashes. Only the two server functions are callable.
- **API key.** The app uses the project's publishable key (`sb_publishable_...`), as 3.5.7 did. The legacy anon and service_role keys are disabled.
- **Update from old versions.** Installed copies of 3.5.6 and older use direct table access and can no longer sign in. 3.5.7 uses the server functions and still works. Users on 3.5.6 or older must install 3.5.8 or newer.
- **Launcher fallback.** The root launcher now pins the 3.5.8 build as its last-resort fallback.
- **No other changes.** The login flow, dashboard and engine are the same as 3.5.7.

**Install on macOS:** download `OrbitAutoPilot-3.5.8-universal2.dmg` below, open it, drag `OrbitAutoPilot.app` to Applications, then open the app. **Install on Windows:** download `OrbitAutoPilot-3.5.8-windows-x64.zip` below, extract it to a writable folder, then run `OrbitAutoPilot.exe`.

**Updating from an older build.** 3.5.7 still signs in. Installed copies of 3.5.6 and older must update to 3.5.8. Quit the app, then install the 3.5.8 build. On macOS you can also run `/Applications/OrbitAutoPilot.app/Contents/MacOS/OrbitAutoPilot --update` after the release appears. macOS 11 or newer is required.

**macOS first launch.** This build is not notarized by Apple. If macOS blocks the app, right-click `OrbitAutoPilot.app` and choose **Open**, or allow it in **System Settings → Privacy & Security**.

## 3.5.7

This release hardens licence login, fixes launcher and update bugs, and adds interface controls.

- **Protected licence login.** The client calls the server functions `login_licence` and `update_licence_heartbeat`. The migration in `supabase/migrations/20261215120000_lock_legacy_licences.sql` enables RLS on the legacy tables, revokes direct access and stores password hashes. **The project owner must run this SQL before the old direct-table access can be locked.** See `SECURITY.md` for the exact steps.
- **Temporary compatibility.** If the server function is not installed yet, 3.5.7 falls back to the old login path so current licences keep working. After the SQL is applied, the client uses the function and the fallback is never used. Set `ORBIT_DISABLE_LEGACY_LOGIN=1` to turn the fallback off.
- **Appearance choice.** **Preferences → Appearance** now offers System, Light and Dark. The login screen and dashboard use the same choice.
- **Copy log.** A new **Copy log** button copies the activity log for support messages.
- **Quieter update checks.** A background check no longer opens a dialog. When an update is ready, the update button shows the new version.
- **Password fix.** Leading and trailing spaces in app passwords are no longer removed.
- **Safer launcher updates.** The root launcher compares the installed version with the release version and replaces old Windows and Mac installs. A Mac app copy is staged first, so a failed copy keeps the previous app. The pinned fallback is refreshed to 3.5.7.
- **Safer secrets and updates.** The client rejects `service_role` and `sb_secret_` keys, requires an `https://` Supabase URL, and the updater requires an `https://` manifest URL. Shell helper paths are escaped.
- **Atomic local state.** Window geometry is written atomically with owner-only permissions. The writable-folder probe no longer uses a fixed filename.
- **Gist installer for Mac and Windows.** The Gist installer now updates both macOS and Windows builds and falls back to the GitHub release manifest if the Gist manifest fails.

**Install on macOS:** download `OrbitAutoPilot-3.5.7-universal2.dmg` below, open it, drag `OrbitAutoPilot.app` to Applications, then open the app. **Install on Windows:** download `OrbitAutoPilot-3.5.7-windows-x64.zip` below, extract it to a writable folder, then run `OrbitAutoPilot.exe`.

**Updating from 3.4.8 or 3.5.6.** Quit the old app, then install the 3.5.7 build. On macOS you can also run `/Applications/OrbitAutoPilot.app/Contents/MacOS/OrbitAutoPilot --update` after the release appears. macOS 11 or newer is required.

**macOS first launch.** This build is not notarized by Apple. If macOS blocks the app, right-click `OrbitAutoPilot.app` and choose **Open**, or allow it in **System Settings → Privacy & Security**.

## 3.5.6

This release makes the validation button easier to reach when GlobalExam hides it.

- **The cookie popup is closed first.** If a consent banner is visible, the engine accepts it, closes it, or hides its overlay. The banner can no longer cover **Valider** or stop answer clicks.
- **The page scrolls to find the button.** If **Valider** is not on the first screen, the engine scrolls down through the page and its inner panels. It looks again at each step.
- **The answer-input check from 3.5.5 is unchanged.** The engine still selects the real radio or checkbox before validation.
- **Clear logs.** The support log shows `[COOKIE]` when a banner was closed and `[SCROLL]` when the engine had to scroll.
- **Updating from 3.4.8.** The 3.4.8 app has no update button. Quit it, then install the 3.5.6 DMG, or run this command in Terminal and open the app again: `/Applications/OrbitAutoPilot.app/Contents/MacOS/OrbitAutoPilot --update`. macOS 11 or newer is required.
- **The dashboard and pacing are unchanged.** The wait between slides still follows the minutes-per-activity setting.

**Install on macOS:** download `OrbitAutoPilot-3.5.6-universal2.dmg` below, open it, drag `OrbitAutoPilot.app` to Applications, then open the app. **Install on Windows:** download `OrbitAutoPilot-3.5.6-windows-x64.zip` below, extract it to a writable folder, then run `OrbitAutoPilot.exe`.

**macOS first launch.** This build is not notarized by Apple. If macOS blocks the app, right-click `OrbitAutoPilot.app` and choose **Open**, or allow it in **System Settings → Privacy & Security**.

## 3.5.5

This release fixes the validation stall that remained in 3.5.3 and 3.5.4.

- **The answer is selected before validation.** After each answer click, the engine checks the real radio or checkbox. If the text click did not select it, the engine clicks the input itself. This is the "no enabled validation button found" case: **Valider** was present but disabled because the answer was not registered.
- **3.5.4 did not change the engine.** That release only fixed the licence check. This release adds the missing validation fix.
- **More validation controls are accepted.** The engine also accepts **Validez**, input submit/button controls, and styled div/span buttons.
- **The next step is found under its "Passage" label.** The engine accepts **Passage**, **Question suivante** and **Suiv.** in addition to **Suivant** and the other next labels.
- **Clear failure evidence.** If **Valider** is present but disabled, the log says that the answer may not be registered and shows how many answer inputs are selected. It also lists the visible controls with their tag and disabled state, so the support bundle shows the exact control.
- **The licence fix from 3.5.4 is included.** The tolerant hardware-ID check and the clear machine code are unchanged.
- **Updating from 3.4.8.** The 3.4.8 app has no update button. Quit it, then install the 3.5.5 DMG, or run this command in Terminal and open the app again: `/Applications/OrbitAutoPilot.app/Contents/MacOS/OrbitAutoPilot --update`. macOS 11 or newer is required.
- **The dashboard and pacing are unchanged.** The wait between slides still follows the minutes-per-activity setting.

**Install on macOS:** download `OrbitAutoPilot-3.5.5-universal2.dmg` below, open it, drag `OrbitAutoPilot.app` to Applications, then open the app. **Install on Windows:** download `OrbitAutoPilot-3.5.5-windows-x64.zip` below, extract it to a writable folder, then run `OrbitAutoPilot.exe`.

**macOS first launch.** This build is not notarized by Apple. If macOS blocks the app, right-click `OrbitAutoPilot.app` and choose **Open**, or allow it in **System Settings → Privacy & Security**.

## 3.5.4

This release fixes false "locked to another computer" licence errors.

- **More valid IDs for the same Mac.** The licence check now accepts both macOS hardware-ID sources, both letter cases, and an old MAC-based ID that changed. A Mac that looked like a different computer can sign in again.
- **A real mismatch shows a machine code.** If the key is bound to a different Mac, the login screen shows a short code for this Mac. The customer sends it to the app owner, who compares it with the key's `hwid` in Supabase.
- **No silent second machine.** A new key must be bound to this Mac before it can enter the app. If the database refuses the binding, the customer sees a clear error instead of using the key on any Mac.
- **Owner steps in the README.** Clear `hwid` on the existing key. Do not duplicate a row: the copy keeps the old hardware ID.
- **Updating from 3.4.8.** The 3.4.8 app has no update button. Quit it, then install the 3.5.4 DMG, or run this command in Terminal and open the app again: `/Applications/OrbitAutoPilot.app/Contents/MacOS/OrbitAutoPilot --update`. macOS 11 or newer is required.
- **No engine or dashboard changes.** The 3.5.3 validation fix is unchanged. macOS 11 Big Sur or newer is required.

**Install on macOS:** download `OrbitAutoPilot-3.5.4-universal2.dmg` below, open it, drag `OrbitAutoPilot.app` to Applications, then open the app. **Install on Windows:** download `OrbitAutoPilot-3.5.4-windows-x64.zip` below, extract it to a writable folder, then run `OrbitAutoPilot.exe`.

**macOS first launch.** This build is not notarized by Apple. If macOS blocks the app, right-click `OrbitAutoPilot.app` and choose **Open**, or allow it in **System Settings → Privacy & Security**.

## 3.5.3

This release fixes the validation stall that some Mac users saw.

- **Validation always runs now.** The engine used to skip validation when one answer did not register. It now tries validation after every slide.
- **The Valider control is found again.** The engine looks for it as a button, a link or a role button. The old lookup only accepted `<button>`.
- **Validation retries and confirms the move.** It tries three times, and marks the slide done only when the page really changes. A missed click can no longer leave the batch stuck.
- **A real stall stops with a clear message.** The log names the stuck slide and lists the visible controls. The app pauses, and START is enabled again for a retry.
- **The pace setting is unchanged.** The wait between slides still follows the minutes-per-activity setting. It now comes before the answer, so validation follows the answer at once.
- **No other changes.** macOS 11 Big Sur or newer is required.

**Install on macOS:** download `OrbitAutoPilot-3.5.3-universal2.dmg` below, open it, drag `OrbitAutoPilot.app` to Applications, then open the app. **Install on Windows:** download `OrbitAutoPilot-3.5.3-windows-x64.zip` below, extract it to a writable folder, then run `OrbitAutoPilot.exe`.

**macOS first launch.** This build is not notarized by Apple. If macOS blocks the app, right-click `OrbitAutoPilot.app` and choose **Open**, or allow it in **System Settings → Privacy & Security**.

## 3.5.2

This release fixes where the app looks for updates.

- **New installs use the GitHub release manifest.** The default update source is now `https://github.com/adrien-h-hub/global-exam-mac/releases/latest/download/manifest.json`, not the old Gist.
- **The old Gist now points 3.5.0 and 3.5.1 installations to 3.5.2.** Existing users can click **Check for Updates** and install 3.5.2. After that, they use the release manifest too.
- **The SHA-256 check is unchanged.** The app verifies the download before it installs anything.
- **No dashboard or engine changes.** macOS 11 Big Sur or newer is required.

**Install on macOS:** download `OrbitAutoPilot-3.5.2-universal2.dmg` below, open it, drag `OrbitAutoPilot.app` to Applications, then open the app. **Install on Windows:** download `OrbitAutoPilot-3.5.2-windows-x64.zip` below, extract it to a writable folder, then run `OrbitAutoPilot.exe`.

**macOS first launch.** This build is not notarized by Apple. If macOS blocks the app, right-click `OrbitAutoPilot.app` and choose **Open**, or allow it in **System Settings → Privacy & Security**.

## 3.5.1

- **New dashboard, rebuilt from zero.** One calm surface, one blue accent and one clear hierarchy: brand and four live sensors, a single status line, the automation card, a thin batch bar, large Start/Pause buttons, the activity log and a quiet footer with the licence email and tools. Light and dark follow the system. All commands, shortcuts, presets, history, setup check, support bundle and updater are unchanged.
- **New installer window.** The launcher is now a small native window with the product mark, the version, a real progress bar and one button per state. The SHA-256 digest is still checked. On macOS the app is copied to Applications; on Windows it is installed in your user folder.
- **The launcher installs the newest published release.** It reads the release manifest, so a launcher built once keeps installing the current app after an update. A damaged manifest falls back to the last pinned build.
- **Clear macOS requirement.** The launcher checks the macOS version before it downloads anything. macOS 11 Big Sur or newer is required, because the automated Chromium browser no longer runs on macOS 10.15 and older. The browser engine is pinned to the last Playwright build that supports Big Sur, so the stated minimum is true rather than optimistic.
- **English and French.** Every new label, state and error message exists in both languages.

Installation on macOS is unchanged: open the DMG, drag the app to Applications, sign in, log in to GlobalExam manually, then click START BOT. On Windows, extract the ZIP to a writable folder, run `OrbitAutoPilot.exe`, then follow the same sign-in and START steps.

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
