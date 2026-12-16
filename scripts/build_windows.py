"""Build the Windows one-file executable with PyInstaller.

Run this script on Windows, from any directory:

    python scripts/build_windows.py

It writes ``dist/Global Exam Bot.exe`` and a matching ``.ico`` generated from the
same PNG that the macOS build uses. The exe is unsigned; Windows SmartScreen can
show a warning until the release is signed with an Authenticode certificate.
"""

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ICON_PNG = ROOT / "assets" / "icon_1024.png"
ICON_ICO = ROOT / "build" / "Global-Exam-Bot.ico"
EXE_NAME = "Global Exam Bot.exe"


def version_sidecar_path(exe):
    """Path of the version sidecar shipped inside the Windows ZIP."""
    exe = Path(exe)
    return exe.with_name(exe.name + ".version")


def write_version_sidecar(exe, version):
    """Write the version sidecar next to the built exe."""
    sidecar = version_sidecar_path(exe)
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_text(str(version).strip() + "\n", encoding="ascii")
    return sidecar


def make_icon(destination=ICON_ICO):
    """Create a Windows .ico from the shared 1024 px PNG."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        from PIL import Image
    except ImportError as exc:
        raise SystemExit("Pillow is required to build the icon: pip install pillow") from exc
    image = Image.open(ICON_PNG)
    image.save(
        destination,
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    return destination


def build(clean=True, icon=True, extra_args=None):
    """Run PyInstaller and return the exe path."""
    if sys.platform != "win32":
        raise SystemExit("The Windows executable must be built on Windows.")
    secrets = ROOT / "ge_secrets.json"
    if not secrets.is_file():
        raise SystemExit("ge_secrets.json is missing from the repository root.")
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    if not version:
        raise SystemExit("client/VERSION is empty.")

    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--onefile",
        "--windowed",
        "--name",
        "Global Exam Bot",
        "--add-data",
        f"ge_secrets.json{os.pathsep}.",
        "--add-data",
        f"client/VERSION{os.pathsep}client",
        "--add-data",
        f"client/assets/fonts{os.pathsep}client/assets/fonts",
        "--add-data",
        f"assets/icon_1024.png{os.pathsep}.",
        "--collect-data",
        "playwright",
        "--collect-submodules",
        "playwright",
        "--collect-submodules",
        "pystray",
        "--hidden-import",
        "pystray._win32",
    ]
    if clean:
        command.append("--clean")
    if icon:
        command += ["--icon", str(make_icon())]
    command += list(extra_args or [])
    command.append("main.py")
    print(" ".join(command))
    subprocess.run(command, cwd=ROOT, check=True)
    exe = ROOT / "dist" / EXE_NAME
    if not exe.is_file():
        raise SystemExit(f"PyInstaller did not write dist/{EXE_NAME}")
    sidecar = write_version_sidecar(exe, version)
    print(f"built={exe} version={version} sidecar={sidecar}")
    return exe


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-clean", action="store_true", help="reuse the PyInstaller cache")
    parser.add_argument("--no-icon", action="store_true", help="skip the generated .ico")
    options, extra = parser.parse_known_args(argv)
    build(clean=not options.no_clean, icon=not options.no_icon, extra_args=extra)
    return 0


if __name__ == "__main__":
    sys.exit(main())
