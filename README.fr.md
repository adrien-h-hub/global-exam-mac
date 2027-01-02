<p align="center">
  <img src="assets/icon_1024.png" width="112" alt="Icône OrbitAutoPilot">
</p>

<h1 align="center">OrbitAutoPilot</h1>

<p align="center">
  <strong>Un tableau de bord de bureau natif pour votre file d’activités GlobalExam.</strong><br>
  Démarrez, mettez en pause et reprenez un lot pendant qu’un navigateur Chromium local travaille.
</p>

<p align="center">
  <a href="README.md">Read in English</a> ·
  <a href="LAUNCHER_README.fr.md">Lanceur</a> ·
  <a href="SECURITY.md">Sécurité</a> ·
  <a href="#demarrage-rapide">Démarrage rapide</a> ·
  <a href="#depannage">Dépannage</a> ·
  <a href="https://github.com/adrien-h-hub/global-exam-mac/releases/latest">Télécharger</a>
</p>

> **Version 3.7.42** · macOS 11 Big Sur ou plus récent (Universal2) · Windows 10/11 (x64) · [Notes de version](RELEASE_NOTES.md)

> OrbitAutoPilot est un outil indépendant. Il n’est pas affilié à GlobalExam. Utilisez-le uniquement avec un compte et une licence que vous êtes autorisé à utiliser.

Ce guide est interactif : ouvrez les blocs repliables, suivez l’arbre de décision et utilisez le bouton de copie de chaque bloc de commandes.

---

## Sommaire

- [Démarrage rapide](#demarrage-rapide)
- [Guide de l’application](#guide-application)
- [Ce qu’il vous faut](#ce-quil-vous-faut)
- [Installation](#installation)
- [Premier lancement](#premier-lancement)
- [Utilisation quotidienne](#utilisation-quotidienne)
- [Mises à jour](#mises-a-jour)
- [Dépannage](#depannage)
- [Données et confidentialité](#donnees-et-confidentialite)
- [Désinstallation](#desinstallation)
- [Lancer depuis le code source](#lancer-depuis-le-code-source)
- [Compiler et tester](#compiler-et-tester)
- [Carte du projet](#carte-du-projet)
- [Organisation des branches](#organisation-des-branches)
- [Questions fréquentes](#questions-frequentes)

---

<a id="demarrage-rapide"></a>
## Démarrage rapide

1. Ouvrez la [dernière version publiée](https://github.com/adrien-h-hub/global-exam-mac/releases/latest) et téléchargez `Global-Exam-Bot-3.7.42-macOS.dmg` (macOS) ou `Global-Exam-Bot-3.7.42-windows-x64.zip` (Windows).
2. macOS : ouvrez le DMG et glissez **Global Exam Bot** dans **Applications**.
   Windows : décompressez le fichier dans un dossier accessible en écriture, puis lancez `Global Exam Bot.exe`.
3. Ouvrez l’application. Si macOS la bloque, faites un clic droit sur l’application puis choisissez **Ouvrir**. Si SmartScreen apparaît sous Windows, cliquez sur **Informations complémentaires** puis **Exécuter quand même**.
4. Connectez-vous avec le nom d’utilisateur, le mot de passe et la clé de licence de l’application.
5. Dans la fenêtre du navigateur, connectez-vous manuellement à GlobalExam et ouvrez votre première activité.
6. Cliquez sur **Démarrer le lot** dans le tableau de bord.

C’est le parcours normal. Les sections suivantes détaillent chaque étape, les contrôles de sécurité et les solutions de secours.

<p align="right"><a href="#sommaire">Retour au sommaire</a></p>

---

<a id="guide-application"></a>
## Guide de l’application

### Se connecter

1. Lancez l’application.
2. Entrez le nom d’utilisateur, le mot de passe et la clé de licence.
3. Cliquez sur **S’AUTHENTIFIER**.
4. Attendez le navigateur, connectez-vous à GlobalExam, puis cliquez sur **Démarrer le lot**.

La clé de licence accepte jusqu’à 3 ordinateurs par défaut. Le propriétaire peut régler ce nombre entre 1 et 5.

### Créer un compte

1. Sur l’écran de connexion, cliquez sur **Créer un compte**.
2. Remplissez le nom d’utilisateur, l’e-mail, le mot de passe, la confirmation, la clé de licence et le message facultatif.
3. Cliquez sur **Envoyer la demande**.
4. La demande part au propriétaire de l’application.

### Attendre l’accord

Le message **Demande envoyée, en attente de validation.** s’affiche. Vous ne pouvez pas encore vous connecter.

Quand le propriétaire accepte, votre licence et votre offre sont actives. Connectez-vous avec le nom d’utilisateur, le mot de passe et la clé de licence.

Si le propriétaire refuse, la demande reste enregistrée avec son motif. Contactez le propriétaire si vous avez une question.

### Nouvel ordinateur et code d’approbation

1. Sur un nouvel ordinateur, entrez vos identifiants et votre clé de licence.
2. L’application affiche un code machine et demande un code d’approbation.
3. Envoyez le code machine au propriétaire.
4. Le propriétaire crée un code à usage unique, valable 24 heures.
5. Entrez ce code dans **Code d’approbation**, puis cliquez sur **Activer cet ordinateur**.

Le code ne fonctionne qu’une fois. Le propriétaire le crée avec `python scripts/licence_admin.py create-device-code --license-key <clé> --hwid <code machine>`. Si tous les emplacements sont pris, retirez un ancien ordinateur ou demandez plus d’emplacements au propriétaire. Deux ordinateurs peuvent travailler en même temps.

### Mes appareils

Dans le menu, cliquez sur **Mes appareils**. La fenêtre liste les ordinateurs de la licence, le nombre d’emplacements utilisés et la date de dernière connexion.

Cliquez sur **Retirer** à côté d’un ordinateur pour libérer son emplacement. Vous ne pouvez pas retirer l’ordinateur que vous utilisez actuellement.

### Prévol

Avant chaque lot, l’application vérifie la licence, le navigateur et la page GlobalExam. La fenêtre **Prévol** affiche le résultat de chaque contrôle.

Si tout est vert, le lot démarre. Si un contrôle échoue, le lot ne démarre pas. Corrigez le problème, puis cliquez sur **Relancer les vérifications**.

Sans Internet, l’application accepte une licence vérifiée depuis moins de 12 heures. Le prévol affiche **HORS LIGNE**. Passé 12 heures, reconnectez-vous à Internet et réessayez.

### Mise à jour

Après la connexion, l’application vérifie la dernière version. Si une nouvelle version existe, une fenêtre s’ouvre. Cliquez sur **Mettre à jour maintenant**, ou sur **Plus tard** pour fermer la fenêtre pour ce lancement seulement. La fenêtre revient à chaque lancement tant que la mise à jour n’est pas installée.

L’application télécharge la mise à jour, vérifie son empreinte, remplace le fichier installé et redémarre. Après le redémarrage, elle affiche la version qu’elle utilise. Si le remplacement échoue, elle le signale et donne le lien de téléchargement. Vous pouvez aussi cliquer sur **Mises à jour** dans la barre d’outils.

### Espace propriétaire

Le menu **Espace propriétaire** n’apparaît que pour la licence marquée propriétaire dans la base. Un compte normal ne le voit jamais.

- **Demandes de compte** : acceptez ou refusez chaque demande. Acceptez pour créer ou activer la licence et l’offre. Refusez avec un motif facultatif.
- **Comptes et licences** : bloquez, débloquez, prolongez la date de fin, changez l’offre ou réglez le nombre d’appareils (1 à 5).

Chaque action demande une confirmation et affiche la réponse du serveur. La liste se met à jour toutes les minutes.

Le propriétaire doit créer `owner_key.json` dans le dossier de données de l’application avec `SUPABASE_URL` et `SUPABASE_SERVICE_ROLE_KEY`, ou définir ces variables d’environnement. Sans cette clé, l’espace reste en lecture seule et indique le fichier à créer.

#### Migrations Supabase

Exécutez ces fichiers dans l’éditeur SQL de Supabase, dans cet ordre, après la migration de verrouillage déjà en place :

1. `supabase/migrations/20261215170000_plans_and_discount_codes.sql`
2. `supabase/migrations/20261215180000_account_requests.sql`
3. `supabase/migrations/20261215190000_device_slots_and_approval_codes.sql`
4. `supabase/migrations/20261215200000_owner_panel.sql`
5. `supabase/migrations/20261215210000_renewal.sql`
6. `supabase/migrations/20261215220000_support_tickets.sql`

<p align="right"><a href="#sommaire">Retour au sommaire</a></p>

---

<a id="nouveautes"></a>
### Nouveautés de la version 3.5

| Fonctionnalité | Rôle |
| --- | --- |
| **Diagnostic** | Vérifie le moteur de navigateur, le pilote Playwright, le dossier de données, le Trousseau, l’espace disque et la signature de l’app. Des boutons réparent : installer Chromium, effacer les verrous du navigateur, ouvrir le dossier de données. |
| **Interface anglais / français** | Tous les écrans, statuts, dialogues et menus suivent la langue du système ou votre choix. Changez avec EN/FR dans l’en-tête ou dans **Préférences**. |
| **Historique des lots** | Les 100 derniers lots terminés ou arrêtés sont enregistrés. Ouvrez **Historique** pour les consulter et exporter un fichier CSV. |
| **Préréglages** | **Rapide 5**, **Focus 10** et **Marathon 25** règlent le nombre d’activités, les minutes et la précision en un clic. |
| **Reprise à la diapositive exacte** | Le lot enregistré contient maintenant la dernière question et la dernière partie, pour avancer jusqu’à la bonne diapositive après un relancement. |
| **Santé des sélecteurs** | Le moteur vérifie les ancres de la page GlobalExam et écrit le résultat dans le journal et l’archive de support. |
| **Mises à jour automatiques et nettoyage** | Après la connexion, l’application installe seule une version plus récente publiée sur GitHub et redémarre quand aucun lot n’est en cours. Choisissez Stable ou Bêta dans **Préférences**. L’ancien bundle, les anciens exe Windows, les copies `.previous` et les dossiers temporaires sont supprimés une fois la nouvelle version installée ; les données restent. |
| **Notifications** | Notifications de bureau facultatives pour un lot terminé, un moteur arrêté et une mise à jour prête. macOS utilise `osascript`, Windows utilise un toast natif. |
| **Accessibilité** | Les contrôles ont des libellés descriptifs et reçoivent le focus clavier, y compris les boutons icônes ; ⌘R démarre ou reprend et ⇧⌘P met en pause. **Réduire les animations** désactive l’animation de progression. |

L’installation ne change pas : DMG vers Applications, connexion, connexion manuelle à GlobalExam, puis **Démarrer le lot**.

<p align="right"><a href="#sommaire">Retour au sommaire</a></p>

---

<a id="ce-quil-vous-faut"></a>
## Ce qu’il vous faut

| Élément | Détails |
| --- | --- |
| Ordinateur | macOS 11 Big Sur ou plus récent (Apple silicon ou Intel), ou Windows 10/11 x64. |
| Réseau | Nécessaire pour la licence, GlobalExam et la vérification des mises à jour. |
| Compte | Le nom d’utilisateur, le mot de passe et la clé de licence fournis par le propriétaire de l’application. |
| GlobalExam | Votre propre compte GlobalExam. L’application ne se connecte pas à GlobalExam à votre place. |
| Navigateur | Google Chrome est recommandé. Microsoft Edge et Brave Browser fonctionnent aussi. L’application peut installer Chromium si aucun navigateur compatible n’est présent. |
| Disque | Environ 500 Mo libres pour l’application, le profil du navigateur et les fichiers temporaires de mise à jour. |
| Alimentation | Gardez l’ordinateur éveillé pendant un lot. La veille arrête le navigateur. |

macOS 10.15 Catalina et les versions plus anciennes ne peuvent pas exécuter le navigateur Chromium automatisé. Le lanceur vérifie la version avant tout téléchargement et affiche un message clair. Utilisez un Mac avec macOS 11 Big Sur ou plus récent. Le moteur de navigation est figé sur la dernière version de Playwright qui prend en charge Big Sur.

macOS utilise le Trousseau et une session chiffrée. Windows utilise la session chiffrée dans `%APPDATA%\OrbitAutoPilot`.

<p align="right"><a href="#sommaire">Retour au sommaire</a></p>

---

<a id="installation"></a>
## Installation

### Étape 1 — Télécharger la version vérifiée

Ouvrez la [dernière version publiée](https://github.com/adrien-h-hub/global-exam-mac/releases/latest).

Téléchargez ces deux fichiers :

| Fichier | Rôle |
| --- | --- |
| `Global-Exam-Bot-3.7.42-macOS.dmg` | L’application. Un seul DMG fonctionne sur Apple silicon et sur Intel. |
| `manifest.json` | La version, l’URL de téléchargement et l’empreinte SHA-256 utilisées par le programme de mise à jour et par la vérification facultative ci-dessous. |

Lien de téléchargement direct :

```text
https://github.com/adrien-h-hub/global-exam-mac/releases/download/v3.7.42/Global-Exam-Bot-3.7.42-macOS.dmg
```

<details>
<summary><strong>Facultatif : vérifier le DMG avant de l’ouvrir</strong></summary>

Exécutez ces commandes dans le Terminal, depuis le dossier qui contient les deux fichiers téléchargés :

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
print("attendu :", manifest["sha256"])
print("obtenu  :", actual)
print("OK" if actual == manifest["sha256"] else "MISMATCH")
PY
```

Si le résultat est `MISMATCH` (empreinte différente), supprimez le DMG et téléchargez-le de nouveau. Ne l’ouvrez pas.

</details>

### Étape 2 — Installer l’application

```bash
open ~/Downloads/Global-Exam-Bot-3.7.42-macOS.dmg
```

Glissez **Global Exam Bot** sur le raccourci **Applications** dans la fenêtre du DMG.

Vous pouvez aussi copier l’application avec le Finder. Ne lancez pas l’application depuis le DMG. Les mises à jour remplacent la copie installée dans `/Applications` ou, si ce dossier n’est pas accessible en écriture, dans `~/Applications`.

### Étape 3 — Premier lancement

La version publique n’est pas signée avec un certificat Apple Developer ID, sauf si le mainteneur a configuré les cinq secrets `APPLE_*`. macOS peut afficher l’un de ces messages :

- « Apple ne peut pas vérifier que Global Exam Bot ne contient pas de logiciel malveillant. »
- « Global Exam Bot ne peut pas être ouvert car le développeur ne peut pas être vérifié. »

Suivez cette séquence :

1. Ouvrez **Applications** dans le Finder.
2. Faites un clic droit sur **Global Exam Bot** et choisissez **Ouvrir**.
3. Cliquez de nouveau sur **Ouvrir** dans la boîte de dialogue.

Si macOS bloque encore l’application, ouvrez **Réglages Système → Confidentialité et sécurité**, faites défiler jusqu’au message de sécurité concernant Global Exam Bot et cliquez sur **Ouvrir quand même**.

Ne désactivez pas Gatekeeper pour tout le Mac. N’utilisez pas une copie téléchargée depuis un miroir inconnu. Vérifiez l’empreinte SHA-256 ci-dessus en cas de doute.

<details>
<summary><strong>Pourquoi l’application n’est-elle pas signée ?</strong></summary>

La signature et la notarisation exigent un certificat Apple Developer, un identifiant Apple, un mot de passe spécifique à l’application et un identifiant d’équipe. Le workflow de publication les utilise seulement si les cinq secrets sont présents. Sans eux, le DMG est publié non signé pour permettre les tests et l’installation.

Le workflow effectue quand même ces contrôles sur les deux architectures :

- le bundle universal2 contient les tranches arm64 et x86_64 ;
- `Info.plist`, l’icône et la version macOS minimale sont présents ;
- le Trousseau et le repli de session chiffrée fonctionnent ;
- le vrai DMG est monté, installé et passe `--smoke-test` ;
- le programme de mise à jour remplace un bundle installé de test.

Voir [CONTRACTS.md](CONTRACTS.md) et [.github/workflows/build-releases.yml](.github/workflows/build-releases.yml).

</details>

### Installation sous Windows

1. Téléchargez `Global-Exam-Bot-3.7.42-windows-x64.zip` depuis la page des versions.
2. Faites un clic droit sur le ZIP et choisissez **Extraire tout**. Ne lancez pas l’exe depuis le ZIP.
3. Gardez `Global Exam Bot.exe` dans un dossier accessible en écriture, par exemple `%LOCALAPPDATA%\Global Exam Bot`. Ne le placez pas dans `Program Files` : le programme de mise à jour doit remplacer l’exe.
4. Lancez `Global Exam Bot.exe`. Si SmartScreen apparaît, cliquez sur **Informations complémentaires** puis **Exécuter quand même**.
5. Le programme d’installation et de mise à jour crée le raccourci **Global Exam Bot** dans le menu Démarrer et l’entrée **Applications installées**, pour que la recherche Windows trouve l’application quand vous tapez « Global Exam ».
6. Connectez-vous, connectez-vous manuellement à GlobalExam, puis cliquez sur **Démarrer le lot**.

La version Windows n’est pas signée. Le programme de mise à jour remplace l’exe installé et supprime les anciens exe, fichiers `.version`, copies `.previous` et anciens dossiers de programme ; les réglages, l’historique, la session de licence et les journaux sont conservés. Si l’exe est lancé depuis un ZIP décompressé, l’application le copie dans `%LOCALAPPDATA%\Global Exam Bot`, supprime l’ancienne copie puis relance le nouvel exe.

### Étape 4 — Garder l’application à jour

Après la connexion, l’application vérifie seule la dernière version publiée sur GitHub. Si une nouvelle version existe, une fenêtre propose **Mettre à jour maintenant** ou **Plus tard** (fermeture pour ce lancement seulement ; la fenêtre revient à chaque lancement tant que la mise à jour n’est pas installée). L’application télécharge la mise à jour en HTTPS, vérifie l’empreinte SHA-256, remplace le fichier installé et redémarre. Si un lot est en cours, le redémarrage attend la fin du lot. Après le redémarrage, l’application affiche la version qu’elle utilise. Vous pouvez aussi cliquer sur **Mises à jour** dans la barre d’outils. Sous Windows, l’assistant attend que l’exe et son chargeur libèrent le fichier, remplace l’exe dans `%LOCALAPPDATA%\Global Exam Bot`, supprime les anciennes copies et les anciens dossiers, puis relance le nouvel exe. Sous macOS, l’assistant remplace le bundle dans `/Applications` ou `~/Applications`, supprime les anciens bundles, les sauvegardes `.previous` et les dossiers temporaires, retire l’attribut de quarantaine et rouvre l’application. Si la nouvelle application s’arrête au démarrage, l’assistant remet l’ancienne version en place et la rouvre. Si vous ouvrez l’application depuis le DMG, Téléchargements ou le Bureau, elle se copie dans `/Applications` (ou `~/Applications`), supprime l’ancienne copie et redémarre depuis ce dossier, comme la version Windows.

Vous pouvez aussi lancer la vérification sans ouvrir la fenêtre :

```bash
/Applications/Global Exam Bot.app/Contents/MacOS/Global Exam Bot --check-update
```

<p align="right"><a href="#sommaire">Retour au sommaire</a></p>

---

<a id="premier-lancement"></a>
## Premier lancement

### 1. Se connecter à l’application

Saisissez les trois valeurs fournies par le propriétaire de l’application :

| Champ | Signification |
| --- | --- |
| Username | Le nom du compte de l’application. Ce n’est pas votre adresse GlobalExam. |
| Password | Le mot de passe du compte de l’application. |
| Licence key | La clé de votre licence. Elle accepte jusqu’à 3 ordinateurs par défaut (1 à 5 selon le réglage du propriétaire). |

L’application vérifie la licence auprès de son service. Sous macOS, elle stocke le nom d’utilisateur et la clé de licence dans le Trousseau d’accès et garde une copie chiffrée `session.bin` synchronisée. Sous Windows, elle utilise uniquement le fichier `session.bin` chiffré. Ces données restent sur cet ordinateur. Elle ne stocke pas le mot de passe de l’application.

### 2. Attendre le navigateur

L’application ouvre une fenêtre Chromium séparée avec son propre profil. Le premier lancement peut prendre quelques secondes pendant le démarrage du navigateur.

Le statut du tableau de bord devient par exemple :

```text
État : Navigateur détecté : Google Chrome
```

Sur un Mac en anglais, la même ligne est `Status: Browser detected: Google Chrome`. Si aucun navigateur compatible n’est installé, l’application essaie d’installer Chromium. Vous pouvez aussi installer Google Chrome vous-même. Le **Diagnostic** du premier lancement s’ouvre automatiquement et indique ce qui manque.

### 3. Se connecter manuellement à GlobalExam

Dans la fenêtre du navigateur :

1. Ouvrez la page de connexion GlobalExam si elle n’est pas déjà ouverte.
2. Connectez-vous avec le compte GlobalExam affiché dans le tableau de bord.
3. Ouvrez la première activité que vous voulez traiter.
4. Fermez les fenêtres pop-up, les bandeaux de cookies et les autres fenêtres qui cachent l’activité.

L’application ne demande jamais votre mot de passe GlobalExam. Le navigateur conserve la session GlobalExam dans son propre profil.

### 4. Configurer le lot

| Contrôle | Plage | Rôle |
| --- | --- | --- |
| Activités à compléter | 1 à 25 | Nombre d’activités dans ce lot. |
| Minutes par activité | 5 à 60 minutes | Rythme cible. L’application répartit le travail sur l’activité. |
| Précision visée | 75 % à 95 % | L’application rate volontairement certaines diapositives pour rester proche de cette cible. Une question passée compte comme une mauvaise réponse, donc l’application ne rate pas de diapositives en plus exprès. |
| Enchaîner les activités | Activé ou désactivé | Activé : passe automatiquement à l’activité suivante. Désactivé : met en pause après chaque résultat. |

Le temps estimé est indicatif, pas une échéance. Le temps réel dépend de l’activité et du navigateur.

### 5. Démarrer le lot

Cliquez sur **Démarrer le lot**.

La première activité doit être ouverte avant le démarrage. Le tableau de bord affiche ensuite la diapositive en cours, la progression du lot et le journal.

<p align="right"><a href="#sommaire">Retour au sommaire</a></p>

---

<a id="utilisation-quotidienne"></a>
## Utilisation quotidienne

| Bouton ou contrôle | Action |
| --- | --- |
| **Démarrer le lot** / **Reprendre le lot** | Démarre un nouveau lot ou reprend le lot enregistré. |
| **PAUSE** | S’arrête après l’attente en cours. La progression est enregistrée après chaque activité terminée. |
| **Préréglage** | Applique **Rapide 5**, **Focus 10** ou **Marathon 25** aux trois curseurs et à l’enchaînement. |
| **Redémarrer** | Ferme et rouvre le navigateur. Si la boucle du moteur est active, un lot en cours est marqué pour reprendre. Après un arrêt complet, cliquez sur **REPRENDRE**. |
| **Mises à jour** | Vérifie la dernière version et ouvre la fenêtre de mise à jour. |
| **Mes appareils** | Liste les ordinateurs de la licence et permet d’en retirer un. |
| **Espace propriétaire** | Accepte les demandes de compte et gère les licences. Visible seulement pour le propriétaire. |
| **Support** | Écrit une archive ZIP expurgée avec les diagnostics, la santé des sélecteurs et le journal récent. |
| **Diagnostic** | Ouvre la liste de contrôle et ses actions de réparation. |
| **Historique** | Affiche les derniers lots et les exporte en CSV. |
| **⚙ Préférences** | Langue, canal de mise à jour, notifications, animations et dossier de données. |

Les raccourcis suivent macOS : <kbd>⌘</kbd>+<kbd>R</kbd> démarre ou reprend, <kbd>⇧⌘</kbd>+<kbd>P</kbd> met en pause, <kbd>⌘</kbd>+<kbd>Q</kbd> quitte, <kbd>⌘</kbd>+<kbd>W</kbd> ferme, <kbd>⌘</kbd>+<kbd>M</kbd> réduit, et les raccourcis d’édition standard fonctionnent dans les champs de texte.

### Reprendre après une pause, un plantage ou une reconnexion

L’application enregistre :

- le nombre cible d’activités ;
- le nombre d’activités terminées ;
- l’URL de la dernière activité GlobalExam ;
- l’URL du dernier résultat, pour ne pas compter deux fois une page de résultat ;
- le dernier numéro de question et l’identifiant de partie, pour la reprise exacte.

Quand vous rouvrez l’application, le tableau de bord affiche `Progression du lot : 3 / 5 (enregistré)` et le bouton devient **REPRENDRE**. Le moteur rouvre l’activité enregistrée et avance jusqu’à la diapositive enregistrée. Un **Redémarrage** manuel garde un lot en cours programmé pour une reprise automatique seulement si la boucle du moteur est active. Si le moteur est complètement arrêté, l’application rouvre l’activité enregistrée et vous cliquez sur **REPRENDRE**.

Si vous changez **Activities to Complete**, le lot enregistré est supprimé car sa cible ne correspond plus. Gardez le même nombre pour conserver la progression.

<p align="right"><a href="#sommaire">Retour au sommaire</a></p>

---

<a id="mises-a-jour"></a>
## Mises à jour

L’application lit ce manifeste par défaut :

```text
https://github.com/adrien-h-hub/global-exam-mac/releases/latest/download/manifest.json
```

Le manifeste contient :

```json
{
  "version": "3.7.42",
  "macos_url": "https://github.com/adrien-h-hub/global-exam-mac/releases/download/v3.7.42/Global-Exam-Bot-3.7.42-macOS.dmg",
  "sha256": "<64 caractères hexadécimaux>",
  "min_macos": "11.0",
  "windows_url": "https://github.com/adrien-h-hub/global-exam-mac/releases/download/v3.7.42/Global-Exam-Bot-3.7.42-windows-x64.zip",
  "windows_sha256": "<64 caractères hexadécimaux>",
  "min_windows": "10",
  "signed": false,
  "notarized": false,
  "notes": "notes de version"
}
```

Un objet `beta` facultatif, avec les mêmes champs, publie une préversion. **Préférences** permet de choisir le canal Stable ou Bêta ; le canal Bêta revient à Stable si le manifeste ne contient pas d’entrée bêta.

Le programme de mise à jour refuse un manifeste sans HTTPS, sans version valide ou sans empreinte SHA-256 de 64 caractères. Il télécharge l’artefact de la plateforme (DMG sous macOS, ZIP sous Windows), vérifie l’empreinte, l’extrait et lance un assistant détaché. Cet assistant prépare et vérifie la nouvelle copie, remplace le bundle installé, supprime les anciens bundles, les sauvegardes `.previous` et les dossiers temporaires, retire l’attribut de quarantaine et relance l’application. En cas d’échec du remplacement, l’ancien bundle est restauré depuis la sauvegarde temporaire avant sa suppression.

Si la mise à jour échoue, l’application installée reste utilisable. Consultez le journal ou exportez une archive de diagnostic.

### Source de mise à jour Windows (Gist)

Les utilisateurs Windows peuvent garder un manifeste séparé, par exemple un Gist GitHub. Ouvrez **Préférences → Source de mise à jour**, collez le lien HTTPS **brut** du manifeste, puis cliquez sur **Appliquer**. L’application utilise ce lien pour vérifier et installer les mises à jour. Laissez le champ vide pour le manifeste GitHub par défaut.

Le workflow de publication actualise ce Gist automatiquement si les secrets `WINDOWS_GIST_ID` et `WINDOWS_GIST_TOKEN` existent. Sans eux, mettez le Gist à jour vous-même.

Un manifeste Windows a besoin de `windows_url` et `windows_sha256` (ou d’un `sha256` commun). Un manifeste réservé à macOS fait dire à Windows qu’aucune version Windows n’est disponible. Le champ facultatif `min_windows` (par exemple `"10"`) fait refuser une version qui exige un Windows plus récent.

Pour le développement, vous pouvez remplacer l’URL du manifeste :

```bash
export ORBIT_MANIFEST_URL="https://example.com/manifest.json"
python main.py --check-update
```

<p align="right"><a href="#sommaire">Retour au sommaire</a></p>

---

<a id="depannage"></a>
## Dépannage

```mermaid
flowchart TD
    A["Ouvrir le DMG"] --> B["Glisser l’application dans Applications"]
    B --> C{"macOS bloque-t-il le premier lancement ?"}
    C -- "Oui" --> D["Clic droit sur l’application, puis Ouvrir"]
    C -- "Non" --> E["Ouvrir l’application"]
    D --> E
    E --> F["Se connecter avec la licence"]
    F --> G["Le navigateur s’ouvre"]
    G --> H["Se connecter manuellement à GlobalExam"]
    H --> I["Ouvrir la première activité"]
    I --> J["Cliquer sur Démarrer le lot"]
```

<details>
<summary><strong>Lancez d’abord le Diagnostic</strong></summary>

Ouvrez **Diagnostic** dans le tableau de bord, ou **OrbitAutoPilot → Lancer le diagnostic…** dans le menu. Il vérifie :

- que le dossier de données est accessible en écriture ;
- que Google Chrome, Microsoft Edge, Brave ou Chromium est disponible ;
- que le pilote Playwright est présent ;
- que le Trousseau est utilisable ;
- qu’au moins 0,5 Go d’espace disque est libre ;
- l’état de signature de l’app (Developer ID, ad-hoc ou non signée).

Chaque ligne réparable a un bouton **Réparer** : installer Chromium, effacer les verrous du navigateur ou ouvrir le dossier de données. Le journal enregistre le résultat. Depuis le Terminal, le même rapport est disponible en JSON :

```bash
"/Applications/Global Exam Bot.app/Contents/MacOS/Global Exam Bot" --health-check
```

</details>

<details>
<summary><strong>macOS dit que l’application ne peut pas être vérifiée ou qu’elle est endommagée</strong></summary>

1. Vérifiez que le DMG vient bien de la page **Releases** de ce dépôt.
2. Vérifiez l’empreinte SHA-256 avec la commande de la section [Installation](#installation).
3. Faites un clic droit sur l’application dans **Applications** et choisissez **Ouvrir**.
4. Si nécessaire, utilisez **Réglages Système → Confidentialité et sécurité → Ouvrir quand même**.

Ne désactivez pas Gatekeeper globalement et ne retirez pas l’attribut de quarantaine à la main. La version reste non signée tant que le mainteneur n’ajoute pas les secrets de signature Apple.

</details>

<details>
<summary><strong>L’application dit que ge_secrets.json est introuvable</strong></summary>

C’est normal avec le code source. Ce fichier contient l’URL et la clé du service de licence, et il est volontairement exclu de Git.

Demandez les valeurs au mainteneur et créez `ge_secrets.json` à la racine du dépôt :

```json
{
  "SUPABASE_URL": "https://your-project.supabase.co",
  "SUPABASE_KEY": "sb_publishable_your-publishable-key"
}
```

Utilisez la clé publishable du projet (`sb_publishable_...`). Les anciennes clés anon sont désactivées. N’utilisez jamais une clé serveur privilégiée ni une clé secrète ici.

Ne validez jamais ce fichier dans Git. Il est déjà présent dans `.gitignore`. Le DMG publié contient sa propre copie pendant la compilation.

</details>

<details>
<summary><strong>Aucun navigateur compatible n’a été trouvé</strong></summary>

L’application prend en charge Google Chrome, Microsoft Edge et Brave Browser. Elle essaie aussi d’installer Chromium via Playwright quand aucun navigateur compatible n’est présent.

- Installez Google Chrome dans `/Applications`, puis cliquez sur **Redémarrer**.
- Ou ouvrez **Diagnostic** et cliquez sur **Installer Chromium**.
- Pour une exécution depuis le code source, installez le navigateur de secours :

```bash
python -m playwright install chromium
```

- Redémarrez ensuite l’application.

</details>

<details>
<summary><strong>« Connection closed while reading from the driver » ou le moteur s’est arrêté</strong></summary>

Il s’agit d’une déconnexion du pilote Playwright, pas d’un échec de licence.

1. Attendez quelques secondes. Le moteur réessaie les déconnexions passagères jusqu’à deux fois.
2. Si le statut reste rouge, cliquez sur **Redémarrer**.
3. Le lot enregistré rouvre la dernière activité et conserve le nombre d’activités terminées.
4. Si l’échec revient, cliquez sur **Support** et envoyez l’archive au support.

Les avertissements d’un échec de lancement du navigateur restent maintenant dans le journal. La ligne `[ENGINE] Browser connection lost` indique que la reprise automatique fonctionne. `[FATAL] Engine stopped` indique que le nombre de tentatives est épuisé ou que l’erreur n’est pas passagère. `[SEL] Page anchor missing` indique que la page GlobalExam a changé ; joignez cette ligne à l’archive de support.

</details>

<details>
<summary><strong>Démarrer le lot indique que le navigateur démarre encore</strong></summary>

Le clic est mis en attente. Le moteur démarre le lot quand le navigateur est prêt. Si le moteur est arrêté, l’application le redémarre d’abord. Ne cliquez pas plusieurs fois sur START ; un seul démarrage en attente suffit.

</details>

<details>
<summary><strong>Le lot enregistré ne reprend pas</strong></summary>

Vérifiez ces points :

- **Activités à compléter** doit avoir la même valeur que le lot enregistré. La changer supprime la sauvegarde.
- Le numéro de diapositive est enregistré avec le lot. Si GlobalExam a changé la structure de l’activité, le moteur écrit `[RESUME] Avance rapide impossible` et continue depuis la diapositive actuelle.
- Le lot enregistré est supprimé après la dernière activité.
- Si l’application a été fermée sur une page de résultat, la protection anti-double comptage évite de compter deux fois, mais l’application peut rouvrir l’activité précédente. Terminez cette activité ou ouvrez la suivante.
- Le lot enregistré ne contient pas le compte GlobalExam. Si vous changez de compte ou de profil de navigateur, vérifiez l’activité et le nombre terminé avant de reprendre.

Le fichier d’état est `batch.json` dans le dossier de données. Ne le modifiez pas à la main.

</details>

<details>
<summary><strong>La connexion ne reste pas ou le Trousseau est verrouillé</strong></summary>

Déverrouillez le trousseau de connexion dans **Trousseau d’accès** et réessayez. L’application utilise le Trousseau et garde aussi une copie chiffrée `session.bin` synchronisée pour un Trousseau verrouillé. Ces données restent sur ce Mac.

Si l’application ne peut pas écrire son dossier de données, elle peut utiliser `~/Library/Preferences/OrbitAutoPilot`, `~/.orbitautopilot` ou un dossier temporaire. Lancez `--diagnostics` pour connaître le chemin réel.

</details>

<details>
<summary><strong>La vérification ou le téléchargement de la mise à jour échoue</strong></summary>

- Vérifiez que la page des versions s’ouvre dans un navigateur.
- Un proxy, un VPN ou un pare-feu peut bloquer le manifeste ou le DMG de 166 Mo.
- L’application réessaie la lecture du manifeste et le téléchargement, mais une connexion stable reste nécessaire.
- Lancez la vérification de diagnostic :

```bash
/Applications/Global Exam Bot.app/Contents/MacOS/Global Exam Bot --check-update
```

Si le manifeste est plus récent mais que le téléchargement échoue, téléchargez le DMG depuis la page des versions et vérifiez son empreinte SHA-256 à la main.

</details>

<details>
<summary><strong>L’application est lente ou le premier lancement est long</strong></summary>

- Le DMG fait environ 166 Mo et contient le pilote d’automatisation Playwright, mais pas un navigateur complet. Si aucun navigateur compatible n’est installé, Chromium est téléchargé au premier usage.
- Fermez les autres fenêtres Chromium, Chrome, Edge ou Brave.
- Gardez au moins 500 Mo libres.
- Au premier lancement, macOS vérifie le bundle non signé et le navigateur crée son profil.
- Si le Mac se met en veille, le lot s’arrête. Gardez-le éveillé et branché sur secteur.

</details>

<details>
<summary><strong>Où sont les journaux et les diagnostics ?</strong></summary>

Utilisez le menu de l’application ou ces commandes :

```bash
/Applications/Global Exam Bot.app/Contents/MacOS/Global Exam Bot --version
/Applications/Global Exam Bot.app/Contents/MacOS/Global Exam Bot --diagnostics
/Applications/Global Exam Bot.app/Contents/MacOS/Global Exam Bot --export-support-bundle ~/Desktop
```

Pour une exécution depuis le code source, remplacez le long chemin par `python main.py`.

L’archive de diagnostic contient `diagnostics.json`, `diagnostics.txt` et le journal récent. Elle masque l’empreinte matérielle complète et ne contient jamais de clé de licence ni de jeton de session. Relisez-la avant de l’envoyer.

</details>

<p align="right"><a href="#sommaire">Retour au sommaire</a></p>

---

<a id="donnees-et-confidentialite"></a>
## Données et confidentialité

L’application garde son état sur votre ordinateur. Le dossier de données habituel est :

```text
macOS :   ~/Library/Application Support/OrbitAutoPilot/
Windows : %APPDATA%\OrbitAutoPilot\
```

| Fichier ou dossier | Contenu |
| --- | --- |
| `settings.json` | Activités, temps, précision et réglage Auto-Chain. |
| `batch.json` | Cible, nombre terminé et dernière page GlobalExam enregistrés. |
| `session.bin` | Nom d’utilisateur et clé de licence chiffrés ; écrit en parallèle de la copie du Trousseau. |
| `window.json` | Dernière position et taille de la fenêtre. |
| `bot_browser_profile_mac/` ou `bot_browser_profile_win/` | Profil Chromium, cookies et cache, y compris la session GlobalExam. |
| `orbitautopilot.log` | Journal de diagnostic rotatif. Aucun contenu d’examen n’y est écrit. |
| `engine_error.json` | Dernière panne inattendue du moteur, pour la prochaine archive de support. Aucun contenu d’examen. |

L’application publiée écrit le journal dans le dossier de données. Une exécution depuis le code source l’écrit dans le dossier temporaire.

Certaines installations utilisent `~/Library/Preferences/OrbitAutoPilot`, `~/.orbitautopilot` ou un dossier temporaire si Application Support n’est pas accessible en écriture. `--diagnostics` affiche le chemin réel.

Sous macOS, l’application stocke le nom d’utilisateur et la clé de licence dans le Trousseau d’accès sous le service `OrbitAutoPilot` et le compte `session`, avec une copie chiffrée `session.bin` synchronisée. Sous Windows, elle utilise uniquement le fichier chiffré. Le fichier est chiffré avec une clé dérivée de l’identifiant matériel de cet ordinateur.

### Connexions réseau

| Destination | Raison |
| --- | --- |
| Le service de licence (Supabase) | Vérifie la licence et envoie un signal de présence (heartbeat) pendant que l’application est connectée. Ce signal contient le nom d’utilisateur de l’application, l’identifiant matériel et l’état `FARMING`/`IDLE`/`OFFLINE`. |
| GlobalExam | Le navigateur charge le site et envoie les réponses des activités. |
| GitHub Releases | Vérifie le manifeste et télécharge les mises à jour quand vous le demandez. |

L’application n’envoie pas vos réglages, l’état du lot, le profil du navigateur ni le journal. Une archive de diagnostic quitte votre Mac seulement si vous choisissez de l’envoyer.

<p align="right"><a href="#sommaire">Retour au sommaire</a></p>

---

<a id="desinstallation"></a>
## Désinstallation

1. Quittez OrbitAutoPilot.
2. macOS : glissez `/Applications/Global Exam Bot.app` dans la corbeille. Windows : ouvrez **Paramètres → Applications → Applications installées**, trouvez **Global Exam Bot** et cliquez sur **Désinstaller** (ou lancez `"%LOCALAPPDATA%\Global Exam Bot\Global Exam Bot.exe" --uninstall`). Cela supprime le raccourci du menu Démarrer, l’entrée de désinstallation et le dossier du programme.

L’application, les réglages et la progression enregistrée sont séparés. Pour supprimer toutes les données locales, exécutez :

```bash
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

> **Attention :** ces commandes suppriment les données de connexion, les réglages, la progression du lot et le profil du navigateur. Elles sont irréversibles.

Pour supprimer la connexion enregistrée du Trousseau, ouvrez **Trousseau d’accès**, cherchez `OrbitAutoPilot` et supprimez l’élément `OrbitAutoPilot` / `session`.

<p align="right"><a href="#sommaire">Retour au sommaire</a></p>

---

<a id="lancer-depuis-le-code-source"></a>
## Lancer depuis le code source

Utilisez ce parcours pour consulter le code ou travailler sur une correction. L’application publiée reste le parcours d’installation pris en charge pour les utilisateurs normaux.

### Prérequis

- macOS 11 ou plus récent.
- Python 3.11 recommandé. Le workflow de publication utilise 3.11.
- Les outils de ligne de commande Xcode pour les outils macOS utilisés par la compilation et les tests.
- Google Chrome, ou Chromium via Playwright.

```bash
xcode-select --install
python3 --version
python3 -c "import tkinter; print(tkinter.TkVersion)"
```

Utilisez un Python 3.11 qui inclut Tk. L’installateur de python.org inclut Tk. Si `python3` est plus ancien, utilisez la commande `python3.11` de l’installateur Python 3.11.

### Préparer l’environnement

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

### Ajouter la configuration privée de licence

Créez `ge_secrets.json` à la racine du dépôt. Demandez l’adresse et la clé au mainteneur. Ajoutez aussi `DISCORD_WEBHOOK_URL` pour les alertes de tickets de support. Ne validez pas ce fichier dans Git.

```json
{
  "SUPABASE_URL": "https://your-project.supabase.co",
  "SUPABASE_KEY": "sb_publishable_your-publishable-key"
}
```

Utilisez la clé publishable du projet (`sb_publishable_...`). Les anciennes clés anon sont désactivées. N’utilisez jamais une clé serveur privilégiée ni une clé secrète ici.

### Démarrer l’application

```bash
python main.py
```

Vérifications utiles :

```bash
python main.py --version
python main.py --diagnostics
python main.py --check-update
python main.py --export-support-bundle ~/Desktop
```

### Lancer les tests

```bash
python -m pytest client/tests -q
python -m ruff check client scripts main.py --select E9,F --no-cache
for script in scripts/*.sh; do bash -n "$script"; done
```

La suite de tests contient une simulation macOS de bout en bout. Elle utilise des simulateurs exécutables pour `ioreg`, `security`, `hdiutil` et `ditto`, un serveur de manifeste TLS et un cycle complet de mise à jour.

<p align="right"><a href="#sommaire">Retour au sommaire</a></p>

---

<a id="compiler-et-tester"></a>
## Compiler et tester

La compilation macOS doit se faire sur macOS car elle utilise Tk, le Trousseau, `lipo`, `hdiutil` et `codesign`. La compilation Windows doit se faire sur Windows car PyInstaller et Authenticode sont spécifiques à la plateforme.

### Bundle local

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

Ce bundle local ne contient que l’architecture du Mac qui l’a compilé.

### DMG local

```bash
scripts/make_dmg.sh \
  "dist/Global Exam Bot.app" \
  "dist/Global-Exam-Bot-$(cat client/VERSION)-$(uname -m).dmg"
```

### Version Windows

Sous Windows, avec Python 3.11 et les dépendances installées :

```powershell
pip install "pyinstaller>=6.10,<7"
python scripts/build_windows.py
.\dist\Global Exam Bot.exe --self-test
```

Le script génère `build/Global-Exam-Bot.ico` depuis `assets/icon_1024.png`, inclut `ge_secrets.json` et Playwright, puis écrit `dist/Global Exam Bot.exe`. Le workflow compile l’exe sur un vrai runner Windows, exécute `--self-test` et publie `Global-Exam-Bot-<version>-windows-x64.zip`. Le manifeste reçoit `windows_url` et `windows_sha256`.

### Version universal2 officielle

Le workflow GitHub Actions compile les bundles arm64 et x86_64, les fusionne avec `lipo`, crée le DMG, compile l’exe Windows, écrit `manifest.json`, lance le test réel du DMG sur les deux types de runners, puis publie la version.

La publication dépend du job `smoke`. Un DMG cassé ne devient jamais l’artefact que les clients installés téléchargent.

```text
.github/workflows/build-releases.yml
```

Le contrat de publication est documenté dans [CONTRACTS.md](CONTRACTS.md). La source de vérité de la version est `client/VERSION`. Les notes de version viennent de [RELEASE_NOTES.md](RELEASE_NOTES.md).

<details>
<summary><strong>Signature Apple et notarisation</strong></summary>

Le workflow signe et notarise uniquement si les cinq secrets existent :

```text
APPLE_CERTIFICATE_P12
APPLE_CERTIFICATE_PASSWORD
APPLE_ID
APPLE_APP_SPECIFIC_PASSWORD
APPLE_TEAM_ID
```

Sans eux, le workflow publie un DMG non signé mais fonctionnel et affiche un avis. Les champs stables du manifeste ne changent pas ; la 3.5 ajoute les champs facultatifs `beta`, `signed` et `notarized`.

</details>

<p align="right"><a href="#sommaire">Retour au sommaire</a></p>

---

<a id="carte-du-projet"></a>
## Carte du projet

Le parcours d’installation est volontairement simple : `python main.py` ou l’application dans `/Applications`. Le reste de l’arborescence prend en charge ce point d’entrée.

```text
.
├── main.py                     # Point d’entrée PyInstaller et code source
├── requirements.txt            # Dépendances d’exécution
├── client/
│   ├── VERSION                 # Source de vérité unique de la version
│   ├── app.py                  # Connexion, tableau de bord, dialogues, CLI et smoke test
│   ├── launcher.py             # Mise à jour vérifiée, canaux et retour arrière
│   ├── orbit/
│   │   ├── auth.py             # Vérification de la licence
│   │   ├── config.py           # Chemins, version, journal
│   │   ├── engine.py           # Playwright, reprise de diapositive et sélecteurs
│   │   ├── health.py           # Diagnostics et réparations sûres
│   │   ├── history.py          # Historique des lots et export CSV
│   │   ├── hwid.py             # Identifiant matériel
│   │   ├── i18n.py             # Textes anglais et français
│   │   ├── logging_setup.py    # Journal fichier rotatif
│   │   ├── macos.py            # Retina, raccourcis, aides natives
│   │   ├── net.py              # Aides HTTPS avec nouvelles tentatives
│   │   ├── notify.py           # Notifications de bureau (macOS/Windows)
│   │   ├── session.py          # Trousseau et repli chiffré
│   │   ├── state.py            # Réglages, préréglages et progression du lot
│   │   ├── support.py          # Diagnostics masqués et archive ZIP
│   │   └── ui.py               # Palette, cartes, géométrie, menus, textes a11y
│   └── tests/                  # Tests unitaires et simulation macOS
├── scripts/
│   ├── make_dmg.sh             # DMG avec raccourci Applications
│   ├── merge_universal2.sh     # Fusion arm64 + x86_64
│   ├── sign_app.sh             # Signature hardened runtime
│   ├── verify_bundle.sh        # Contrôles bundle, icône et tranches
│   ├── set_bundle_version.py   # Version dans Info.plist
│   ├── dmg_smoke_test.py       # Cycle de mise à jour réel sur un DMG
│   └── make_icons.py           # Générateur .icns reproductible
├── assets/                     # Icône et entitlements
├── .github/workflows/          # Tests, compilations, smoke et publication
├── CONTRACTS.md                # Contrat du manifeste et des artefacts
└── RELEASE_NOTES.md            # Notes de version destinées aux utilisateurs
```

### Où commencer la lecture

| Pour modifier… | Lire |
| --- | --- |
| La fenêtre, les boutons ou la connexion | `client/app.py` |
| La langue ou un texte traduit | `client/orbit/i18n.py` |
| Les contrôles de configuration ou une réparation | `client/orbit/health.py` |
| La résolution ou le rythme des activités | `client/orbit/engine.py` |
| La sauvegarde des réglages, préréglages ou de la progression | `client/orbit/state.py` |
| Le téléchargement et l’application des mises à jour | `client/launcher.py` |
| La compilation ou la publication | `.github/workflows/build-releases.yml` |
| Le contenu obligatoire d’une version | `CONTRACTS.md` |

<p align="right"><a href="#sommaire">Retour au sommaire</a></p>

---

<a id="organisation-des-branches"></a>
## Organisation des branches

Les chemins d’installation et de compilation actuels sont stables. Gardez-les stables quand vous ajoutez une fonctionnalité :

- `main` contient le code prêt à publier et les étiquettes comme `v3.7.42`.
- Créez une branche par changement : `feature/3.5-<nom>`, `fix/<nom>` ou `docs/<nom>`.
- Gardez `main.py`, `requirements.txt` et le paquet `client/` aux mêmes chemins.
- Ne mettez pas `ge_secrets.json` dans une branche.
- Lancez les tests, le lint et les contrôles de scripts avant une pull request.
- Mettez à jour `RELEASE_NOTES.md` et `CONTRACTS.md` quand le comportement de publication ou le manifeste change.

Les branches séparent le travail en cours. Elles ne remplacent pas les modules. L’application reste découpée par responsabilité : l’interface dans `app.py`, le navigateur dans `engine.py`, la persistance dans `state.py`, les mises à jour dans `launcher.py`.

<p align="right"><a href="#sommaire">Retour au sommaire</a></p>

---

<a id="questions-frequentes"></a>
## Questions fréquentes

<details>
<summary><strong>OrbitAutoPilot fonctionne-t-il sur Windows ou Linux ?</strong></summary>

Oui sous macOS 11+ et Windows 10/11 x64. Linux n’est pas une cible d’installation prise en charge ; les tests y tournent, mais aucun paquet Linux n’est publié.

Sous Windows, utilisez le ZIP dans un dossier accessible en écriture. Windows utilise un fichier de session chiffré au lieu du Trousseau. Les mises à jour remplacent l’exe dans `%LOCALAPPDATA%\Global Exam Bot` et suppriment les anciennes copies et les anciens dossiers de programme. Vous pouvez définir votre propre manifeste dans **Préférences → Source de mise à jour** (par exemple un Gist GitHub).

</details>

<details>
<summary><strong>L’application stocke-t-elle mon mot de passe d’application ou mon mot de passe GlobalExam ?</strong></summary>

Non. Elle stocke le nom d’utilisateur et la clé de licence dans le Trousseau et garde une copie chiffrée `session.bin` synchronisée. Le mot de passe de l’application sert uniquement à la requête de connexion. La session GlobalExam reste dans le profil du navigateur sous forme de cookies.

</details>

<details>
<summary><strong>Puis-je utiliser une licence sur plusieurs ordinateurs ?</strong></summary>

Oui. Chaque licence a 3 emplacements par défaut (1 à 5). Le premier ordinateur s’enregistre seul. Un nouvel ordinateur demande un code d’approbation au propriétaire. Deux ordinateurs peuvent travailler en même temps. Utilisez **Mes appareils** pour retirer un ordinateur et libérer son emplacement.

</details>

<details>
<summary><strong>Pourquoi l’application demande-t-elle un code d’approbation ?</strong></summary>

Cet ordinateur n’est pas encore enregistré sur la licence. L’application affiche un code machine. Envoyez-le au propriétaire. Le propriétaire crée un code à usage unique, valable 24 heures. Entrez ce code dans **Code d’approbation**, puis cliquez sur **Activer cet ordinateur**. Si tous les emplacements sont pris, retirez un ordinateur dans **Mes appareils** ou demandez plus d’emplacements au propriétaire.

</details>

<details>
<summary><strong>L’application démarre-t-elle un lot automatiquement à l’ouverture ?</strong></summary>

Non. Vous devez vous connecter manuellement à GlobalExam, ouvrir la première activité et cliquer sur **Démarrer le lot**. Après une reconnexion du navigateur, un lot qui était en cours peut reprendre automatiquement.

</details>

<details>
<summary><strong>Que se passe-t-il si je change le nombre d’activités ?</strong></summary>

Le lot enregistré est supprimé si sa cible ne correspond pas au nouveau nombre. Cela évite qu’un lot continue silencieusement avec la mauvaise cible. Gardez le même nombre pour conserver la progression.

</details>

<details>
<summary><strong>La version est-elle signée ?</strong></summary>

La version publique n’est pas signée quand les secrets de signature Apple ne sont pas configurés. **Diagnostic** affiche l’état de signature de la version installée. Avec les cinq secrets `APPLE_*`, la publication signe, notarise et agrafe le DMG, et le manifeste indique `"signed": true`. Sans ces secrets, utilisez le clic droit puis **Ouvrir** au premier lancement. La compilation reste contrôlée par les tests unitaires, la vérification universal2 et les tests réels du DMG sur arm64 et Intel.

</details>

<details>
<summary><strong>Où signaler un problème ?</strong></summary>

Ouvrez un ticket dans [le dépôt](https://github.com/adrien-h-hub/global-exam-mac/issues). Indiquez la version, la version de macOS, les étapes de reproduction et une archive de diagnostic si le problème vient du moteur. N’incluez pas votre clé de licence ni votre mot de passe.

</details>

<p align="right"><a href="#sommaire">Retour au sommaire</a></p>

---

<p align="center">
  <a href="README.md">English version</a> ·
  <a href="https://github.com/adrien-h-hub/global-exam-mac/releases/latest">Télécharger</a> ·
  <a href="#demarrage-rapide">Retour en haut</a>
</p>
