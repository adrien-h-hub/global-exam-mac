"""Exercise the real Windows update helper against temporary files.

Windows CI only: hold an exclusive lock on a temp app exe, start
the generated PowerShell helper, release the lock, then check the swap and that
old copies/backups are removed. The rollback helper is checked with a saved
backup file. This covers the one-file bootloader lock that unit tests cannot.
"""

import ctypes
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from client import launcher  # noqa: E402


def _lock_file(path):
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.CreateFileW(
        str(path),
        0xC0000000,  # GENERIC_READ | GENERIC_WRITE
        0,  # no sharing: mimic a running one-file exe
        None,
        3,  # OPEN_EXISTING
        0x80,  # FILE_ATTRIBUTE_NORMAL
        None,
    )
    if handle == wintypes.HANDLE(-1).value:
        raise OSError("could not lock the temporary exe")
    return kernel32, handle


def _powershell(path):
    return [
        "powershell",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(path),
    ]


def _run_helper(script, workdir):
    path = launcher.write_windows_helper(script, workdir=str(workdir))
    return subprocess.Popen(
        _powershell(path),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def main():
    if not sys.platform.startswith("win"):
        print("Windows helper check skipped on this platform.")
        return 0

    with tempfile.TemporaryDirectory(prefix="orbit-helper-") as temporary:
        root = Path(temporary)
        target = root / launcher.APP_EXE_NAME
        previous = Path(str(target) + launcher.PREVIOUS_SUFFIX)
        staged = root / "staged" / launcher.APP_EXE_NAME
        helper_dir = root / "helper"
        staged.parent.mkdir()
        helper_dir.mkdir()
        target.write_bytes(b"old-build")
        staged.write_bytes(b"new-build")
        target_sidecar = Path(str(target) + ".version")
        previous_sidecar = Path(str(previous) + ".version")
        target_sidecar.write_text("old-version\n", encoding="ascii")

        update_script = launcher.build_windows_helper_script(
            str(staged),
            str(target),
            999999,
            relaunch=False,
            workdir=str(helper_dir),
            expected_version="new-version",
        )
        kernel32, handle = _lock_file(target)
        process = None
        try:
            process = _run_helper(update_script, helper_dir)
            time.sleep(1.5)
            if process.poll() is not None:
                raise SystemExit("the update helper exited while the exe was locked")
        finally:
            kernel32.CloseHandle(handle)

        if process is None:
            raise SystemExit("the update helper did not start")
        stdout, stderr = process.communicate(timeout=90)
        if process.returncode != 0:
            raise SystemExit(
                f"update helper failed ({process.returncode}): {stderr or stdout}"
            )
        if target.read_bytes() != b"new-build":
            raise SystemExit("the update helper did not install the staged exe")
        if previous.exists():
            raise SystemExit("the update helper left an old rollback copy behind")
        if target_sidecar.read_text(encoding="ascii").strip() != "new-version":
            raise SystemExit("the update helper did not write the new version sidecar")
        if previous_sidecar.exists():
            raise SystemExit("the update helper left an old version sidecar behind")

        previous.write_bytes(b"old-build")
        previous_sidecar.write_text("old-version\n", encoding="ascii")
        rollback_script = launcher.build_windows_rollback_script(
            str(previous), str(target), 999999, relaunch=False
        )
        rollback_path = launcher.write_windows_helper(
            rollback_script, workdir=str(helper_dir)
        )
        result = subprocess.run(
            _powershell(rollback_path),
            capture_output=True,
            text=True,
            timeout=90,
        )
        if result.returncode != 0:
            raise SystemExit(
                f"rollback helper failed ({result.returncode}): "
                f"{result.stderr or result.stdout}"
            )
        if target.read_bytes() != b"old-build":
            raise SystemExit("the rollback helper did not restore the previous exe")
        if target_sidecar.read_text(encoding="ascii").strip() != "old-version":
            raise SystemExit("the rollback helper did not restore the version sidecar")

    print("Windows update helper: locked-exe swap, old-copy cleanup and rollback OK.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit as error:
        if error.code:
            print(f"::error title=Windows update helper::{error}", flush=True)
        raise
