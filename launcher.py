"""Start OrbitAutoPilot 3.5.0.

The launcher downloads this file and runs it. It starts OrbitAutoPilot 3.5.0
from this machine. If the app is missing, it downloads the official build,
checks its SHA-256, and starts it.
"""

import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

VERSION = "3.5.0"
EXE_NAME = "OrbitAutoPilot.exe"
ZIP_URL = (
    "https://github.com/adrien-h-hub/global-exam-mac/releases/download/"
    "v3.5.0/OrbitAutoPilot-3.5.0-windows-x64.zip"
)
ZIP_SHA256 = "2a59ed86bf55c258952693dc2cdf759b8018da222c7c3ce28971101d98e30775"
MAC_URL = (
    "https://github.com/adrien-h-hub/global-exam-mac/releases/download/"
    "v3.5.0/OrbitAutoPilot-3.5.0-universal2.dmg"
)


def say(text):
    try:
        print(text, flush=True)
    except Exception:
        pass


def fail(text):
    say("[!] " + text)
    if platform.system() == "Windows":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, "OrbitAutoPilot", 0x10)
        except Exception:
            pass


def base_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    try:
        return os.path.dirname(os.path.abspath(__file__))
    except NameError:
        return os.getcwd()


def install_dir():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "OrbitAutoPilot")


def find_exe():
    for folder in (base_dir(), install_dir()):
        path = os.path.join(folder, EXE_NAME)
        if os.path.isfile(path) and os.path.getsize(path) > 1024:
            return path
    return None


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def extract_exe(archive, folder):
    target = os.path.join(folder, EXE_NAME)
    with zipfile.ZipFile(archive) as bundle:
        for name in bundle.namelist():
            if name.lower().endswith(EXE_NAME.lower()):
                with bundle.open(name) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                break
        else:
            raise RuntimeError("The download has no OrbitAutoPilot.exe.")
    return target


def download_exe():
    folder = install_dir()
    os.makedirs(folder, exist_ok=True)
    archive = os.path.join(folder, "OrbitAutoPilot-" + VERSION + ".zip")
    say("Downloading OrbitAutoPilot " + VERSION + " ...")
    urllib.request.urlretrieve(ZIP_URL, archive)
    if sha256_of(archive) != ZIP_SHA256:
        try:
            os.remove(archive)
        except OSError:
            pass
        raise RuntimeError("The download is damaged. Try again.")
    say("Download checked.")
    exe = extract_exe(archive, folder)
    try:
        os.remove(archive)
    except OSError:
        pass
    return exe


def start(path):
    system = platform.system()
    if system == "Windows":
        subprocess.Popen([path], close_fds=True)
    elif system == "Darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen([path])


def start_macos():
    app = "/Applications/OrbitAutoPilot.app"
    if os.path.isdir(app):
        subprocess.Popen(["open", app])
        return
    image = os.path.join(tempfile.gettempdir(), "OrbitAutoPilot-" + VERSION + ".dmg")
    say("Downloading the macOS build ...")
    urllib.request.urlretrieve(MAC_URL, image)
    subprocess.Popen(["open", image])
    say("Move OrbitAutoPilot to Applications, then open it.")


def main():
    if platform.system() == "Darwin":
        start_macos()
        return 0
    exe = find_exe()
    if not exe:
        exe = download_exe()
    start(exe)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:
        fail(str(error))
        sys.exit(1)
