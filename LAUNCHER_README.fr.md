<p align="center">
  <img src="assets/launcher_logo.png" width="112" alt="Logo du programme d’installation Global Exam Bot">
</p>

<h1 align="center">Global Exam Bot Setup</h1>

<p align="center">
  <strong>Un petit lanceur qui installe et ouvre la dernière version de Global Exam Bot sous Windows et macOS.</strong><br>
  Si l’application manque, le lanceur télécharge la version officielle, vérifie son empreinte SHA-256 puis la démarre.
</p>

<p align="center">
  <a href="LAUNCHER_README.md">Read in English</a> ·
  <a href="README.fr.md">Guide de l’application</a> ·
  <a href="https://github.com/adrien-h-hub/global-exam-mac/releases/tag/launcher-mac-windows-v3.5">Télécharger</a>
</p>

> Lanceur 3.5.1 · installe la dernière version de l’application · Windows 10/11 x64 · macOS 11 Big Sur ou plus récent

Le lanceur est facultatif. Vous pouvez toujours télécharger l’application directement depuis la page des versions. Lisez le [README.fr.md](README.fr.md) principal pour l’application elle-même.

---

## Sommaire

- [Ce que fait le lanceur](#ce-que-fait-le-lanceur)
- [Téléchargement](#telechargement)
- [Windows](#windows)
- [macOS](#macos)
- [Ce qui se passe au premier lancement](#premier-lancement)
- [Où vont les fichiers](#ou-vont-les-fichiers)
- [Lancer le lanceur depuis le code source](#lancer-depuis-le-code-source)
- [Compiler les binaires du lanceur](#compiler-les-binaires)
- [Dépannage](#depannage)
- [Sécurité](#securite)

---

<a id="ce-que-fait-le-lanceur"></a>
## Ce que fait le lanceur

Vous double-cliquez sur le lanceur. Une fenêtre d’installation s’ouvre avec le logo, la version et une barre de progression. Il n’y a ni fenêtre de terminal ni texte à lire. La fenêtre suit le mode clair ou sombre de votre système.

1. Il cherche `Global Exam Bot.exe` à côté du lanceur et dans `%LOCALAPPDATA%\OrbitAutoPilot`.
2. Si l’application est présente, il la démarre. Rien n’est téléchargé.
3. Si l’application manque, il lit le manifeste de la dernière version et télécharge l’application officielle actuelle depuis la page des versions de ce dépôt.
4. Il compare l’empreinte SHA-256 du téléchargement avec la valeur du manifeste de version.
5. Si l’empreinte correspond, il extrait `Global Exam Bot.exe` et le démarre.
6. Si l’empreinte ne correspond pas, il supprime le téléchargement et affiche une erreur. Il ne démarre rien.

Sous macOS, le lanceur ouvre `/Applications/Global Exam Bot.app`. Si cette application manque, il télécharge le DMG et l’ouvre pour que vous puissiez installer l’application.

Le lanceur ne demande jamais de mot de passe, de clé de licence ni de compte GlobalExam. Il ne modifie pas les réglages de l’application.

---

<a id="telechargement"></a>
## Téléchargement

Ouvrez la page des versions du lanceur :

```text
https://github.com/adrien-h-hub/global-exam-mac/releases/tag/launcher-mac-windows-v3.5
```

| Fichier | Plateforme |
| --- | --- |
| `Global-Exam-Bot-Setup-3.5.1.exe` | Windows 10/11 x64 |
| `Global-Exam-Bot-Setup-3.5.1-macOS.zip` | macOS 11 ou plus récent (Apple silicon et Intel) |

Les deux fichiers sont compilés par GitHub Actions à partir de `launcher.py`, à la racine de ce dépôt.

---

<a id="windows"></a>
## Windows

1. Téléchargez `Global-Exam-Bot-Setup-3.5.1.exe`.
2. Placez-le dans un dossier accessible en écriture, par exemple `%LOCALAPPDATA%\OrbitAutoPilot`.
3. Double-cliquez sur le fichier.
4. Si SmartScreen apparaît, cliquez sur **Informations complémentaires**, puis **Exécuter quand même**. Le fichier n’est pas signé avec un certificat payant.
5. La fenêtre d’installation affiche une barre de progression et un pourcentage. Gardez-la ouverte jusqu’à ce que la barre soit pleine. Global Exam Bot démarre ensuite tout seul.

Le premier lancement télécharge environ 64 Mo. Les lancements suivants démarrent tout de suite, car l’application est déjà sur l’ordinateur.

<details>
<summary><strong>Utiliser le lanceur depuis un terminal</strong></summary>

La fenêtre s’ouvre par défaut. Ajoutez `--console` pour obtenir un affichage texte à la place :

```bat
Global-Exam-Bot-Setup-3.5.1.exe --console
```

```text
[...] Téléchargement de Global Exam Bot 3.5.9
[ 42%] 26.9 MB / 64.0 MB
[ 84%] Global-Exam-Bot-3.5.9.zip
[...] Démarrage de Global Exam Bot 3.5.9
```

Une erreur apparaît dans une boîte de dialogue et dans le terminal.

</details>

---

<a id="macos"></a>
## macOS

Le lanceur vérifie la version de macOS avant tout téléchargement. macOS 11 Big Sur ou plus récent est requis : le navigateur Chromium automatisé ne peut pas fonctionner sous macOS 10.15 ou plus ancien. Sur un Mac plus ancien, la fenêtre explique la condition et s’arrête.

1. Téléchargez `Global-Exam-Bot-Setup-3.5.1-macOS.zip`.
2. Décompressez-le. Vous obtenez `Global Exam Bot Setup.app`.
3. Faites un clic droit sur l’application, choisissez **Ouvrir**, puis **Ouvrir** de nouveau. La version n’est pas notariée.
4. Le lanceur ouvre `/Applications/Global Exam Bot.app` quand elle existe.
5. Si l’application manque, la fenêtre d’installation télécharge le DMG, copie `Global Exam Bot.app` dans **Applications** puis la démarre. Si **Applications** n’est pas accessible en écriture, elle utilise `~/Applications`.

Si macOS indique que l’application ne peut pas être vérifiée, ouvrez **Réglages Système → Confidentialité et sécurité**, trouvez le message concernant le lanceur et cliquez sur **Ouvrir quand même**.

---

<a id="premier-lancement"></a>
## Ce qui se passe au premier lancement

| Étape | Windows | macOS |
| --- | --- | --- |
| Trouver l’application | `Global Exam Bot.exe` à côté du lanceur ou dans `%LOCALAPPDATA%\OrbitAutoPilot` | `/Applications/Global Exam Bot.app` |
| Télécharger | `Global-Exam-Bot-<version>-windows-x64.zip` | `Global-Exam-Bot-<version>-macOS.dmg` |
| Vérifier | Empreinte SHA-256 du ZIP | Empreinte SHA-256 du DMG |
| Démarrer | `Global Exam Bot.exe` | `Global Exam Bot.app` copiée dans **Applications**, puis ouverte |

Le lanceur vérifie l’empreinte indiquée dans le manifeste de version. Sa valeur de secours `ZIP_SHA256` ne sert que si le manifeste ne peut pas être lu.

---

<a id="ou-vont-les-fichiers"></a>
## Où vont les fichiers

```text
Windows : %LOCALAPPDATA%\OrbitAutoPilot\Global Exam Bot.exe
macOS   : /Applications/Global Exam Bot.app
```

Le lanceur supprime le ZIP après avoir extrait l’exe. L’application garde ses propres données dans `%APPDATA%\OrbitAutoPilot` sous Windows, comme décrit dans le [README.fr.md](README.fr.md) principal.

---

<a id="lancer-depuis-le-code-source"></a>
## Lancer le lanceur depuis le code source

Vous avez besoin de Python 3.8 ou plus récent. Le lanceur n’utilise que la bibliothèque standard, avec Tk pour la fenêtre. Sous Linux, installez d’abord `python3-tk`.

```bash
git clone https://github.com/adrien-h-hub/global-exam-mac.git
cd global-exam-mac
python launcher.py
```

Le même script est publié dans un Gist public :

```text
https://gist.githubusercontent.com/adrien-h-hub/6d49284a4009c6422ff48ccc261a1587/raw/launcher.py
```

```bash
curl -L -o launcher.py https://gist.githubusercontent.com/adrien-h-hub/6d49284a4009c6422ff48ccc261a1587/raw/launcher.py
python launcher.py
```

---

<a id="compiler-les-binaires"></a>
## Compiler les binaires du lanceur

Le workflow `.github/workflows/build-launcher.yml` compile les deux binaires sur les serveurs GitHub. Pour le lancer :

1. Ouvrez **Actions → Build launcher binaries → Run workflow**.
2. Gardez la branche `main`.
3. Mettez `release_tag` à `launcher-mac-windows-v3.5`.
4. Cliquez sur **Run workflow**.

Le workflow compile l’exe sur `windows-latest`, l’application `.app` sur `macos-latest`, puis joint les deux fichiers au tag de version. Une version est créée si ce tag n’existe pas encore.

Pour compiler sur votre ordinateur :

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

L’icône de la fenêtre et celle de l’exe viennent de `assets/launcher_logo.png` et `assets/launcher.ico`. Lancez `python scripts/build_launcher_assets.py` pour les redessiner. Ce script a besoin de Pillow.

---

<a id="depannage"></a>
## Dépannage

<details>
<summary><strong>SmartScreen bloque l’exe Windows</strong></summary>

Cliquez sur **Informations complémentaires**, puis **Exécuter quand même**. Le lanceur n’est pas signé. Vérifiez que vous l’avez téléchargé depuis la page des versions de ce dépôt, et non depuis un miroir.

</details>

<details>
<summary><strong>« The download is damaged. Try again. »</strong></summary>

L’empreinte SHA-256 du ZIP ne correspond pas. Le lanceur a supprimé le fichier et s’est arrêté.

1. Vérifiez votre réseau ou votre VPN. Un proxy peut modifier le fichier.
2. Relancez le lanceur.
3. Si l’erreur revient, téléchargez `OrbitAutoPilot-3.5.9-windows-x64.zip` depuis la page des versions, décompressez-le et lancez `OrbitAutoPilot.exe` directement.

</details>

<details>
<summary><strong>Le lanceur se ferme tout de suite et rien ne se passe</strong></summary>

Ouvrez un terminal dans le dossier du lanceur et démarrez-le en mode console. Le terminal affiche alors le message d’erreur.

```bat
Global-Exam-Bot-Setup-3.5.1.exe --console
```

Causes fréquentes : pas d’internet, un pare-feu qui bloque `github.com`, ou un antivirus qui bloque un nouvel exe.

</details>

<details>
<summary><strong>L’application ne démarre pas après le téléchargement</strong></summary>

1. Ouvrez `%LOCALAPPDATA%\OrbitAutoPilot`.
2. Vérifiez que `Global Exam Bot.exe` est présent et fait plus de 1 Ko.
3. Double-cliquez dessus. Si SmartScreen apparaît, cliquez sur **Informations complémentaires → Exécuter quand même**.
4. Supprimez le dossier et relancez le lanceur pour obtenir une copie neuve.

</details>

<details>
<summary><strong>macOS refuse d’ouvrir le lanceur</strong></summary>

Faites un clic droit sur `Global Exam Bot Setup.app` et choisissez **Ouvrir**. Si le message reste, ouvrez **Réglages Système → Confidentialité et sécurité → Ouvrir quand même**.

</details>

<details>
<summary><strong>Quelle version le lanceur installe-t-il ?</strong></summary>

La 3.5.9, la dernière version publiée. Le lanceur lui-même est en 3.5.1, la version indiquée dans `launcher.py`. Il télécharge la dernière version publiée : une mise à jour normale ne demande donc pas un nouveau lanceur. Pour changer l’étiquette de la fenêtre, modifiez `VERSION`, puis recompilez les binaires. Les valeurs `ZIP_URL`/`ZIP_SHA256` ne servent que de secours si le manifeste ne peut pas être lu ; elles seront mises à jour lors de la prochaine compilation du lanceur.

</details>

---

<a id="securite"></a>
## Sécurité

- Le lanceur télécharge uniquement depuis `github.com/adrien-h-hub/global-exam-mac/releases`.
- Il utilise HTTPS et vérifie l’empreinte SHA-256 avant de lancer l’exe Windows.
- Il ne lit ni vos données d’application, ni votre clé de licence, ni le profil du navigateur.
- Le code source est court et public dans `launcher.py`. Lisez-le avant de l’exécuter.
- OrbitAutoPilot est un outil indépendant. Il n’est pas affilié à GlobalExam.

<p align="center">
  <a href="LAUNCHER_README.md">Read in English</a> ·
  <a href="README.fr.md">Guide de l’application</a> ·
  <a href="https://github.com/adrien-h-hub/global-exam-mac/releases/tag/launcher-mac-windows-v3.5">Télécharger</a>
</p>
