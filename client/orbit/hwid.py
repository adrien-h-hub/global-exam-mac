"""Hardware identity used for licence locking.

macOS derivation order (strongest first):

1. ``ioreg -rd1 -c IOPlatformExpertDevice`` -> ``IOPlatformUUID``
2. ``system_profiler SPHardwareDataType``     -> ``Hardware UUID``
3. MAC address from ``uuid.getnode()``        -> verbatim, so existing
   licences bound to the old scheme keep working
4. the (possibly random) node value as-is     -> last resort

Windows derivation order:

1. ``HKLM\\SOFTWARE\\Microsoft\\Cryptography`` -> ``MachineGuid``
2. the MAC address from ``uuid.getnode()``     -> verbatim
"""

import hashlib
import platform
import re
import subprocess
import uuid

IOREG_COMMAND = ("ioreg", "-rd1", "-c", "IOPlatformExpertDevice")
SYSTEM_PROFILER_COMMAND = ("system_profiler", "SPHardwareDataType")
MULTICAST_BIT = 1 << 40
PLATFORM_PREFIX = "mac-"
WINDOWS_PREFIX = "win-"
WINDOWS_GUID_KEY = r"SOFTWARE\Microsoft\Cryptography"

_IOREG_UUID = re.compile(r'"IOPlatformUUID"\s*=\s*"([^"]+)"')
_PROFILER_UUID = re.compile(r"Hardware UUID:\s*([0-9A-Fa-f][0-9A-Fa-f-]{34,})")


def _run(argv, timeout=10):
    return subprocess.run(
        list(argv), capture_output=True, text=True, timeout=timeout, check=False
    )


def parse_ioreg_uuid(text):
    match = _IOREG_UUID.search(text or "")
    return match.group(1).strip() if match else None


def parse_system_profiler_uuid(text):
    match = _PROFILER_UUID.search(text or "")
    return match.group(1).strip() if match else None


def read_platform_uuid(runner=_run, is_mac=None):
    """Return ``(uuid, source)`` from the strongest available macOS source."""
    if is_mac is None:
        is_mac = platform.system() == "Darwin"
    if not is_mac:
        return None, None

    for source, argv, parser in (
        ("ioreg", IOREG_COMMAND, parse_ioreg_uuid),
        ("system_profiler", SYSTEM_PROFILER_COMMAND, parse_system_profiler_uuid),
    ):
        try:
            completed = runner(argv)
        except (OSError, subprocess.SubprocessError):
            continue
        if getattr(completed, "returncode", 1) != 0:
            continue
        value = parser(getattr(completed, "stdout", "") or "")
        if value:
            return value, source
    return None, None


def hardware_address(getnode=uuid.getnode):
    """The MAC address, or None when the value is a random fallback."""
    node = int(getnode())
    if node & MULTICAST_BIT:
        return None
    return str(node)


def fingerprint(platform_uuid):
    digest = hashlib.sha256(platform_uuid.encode("utf-8")).hexdigest()[:16]
    return PLATFORM_PREFIX + digest


def windows_fingerprint(machine_guid):
    """Stable Windows identity, kept distinct from a macOS licence value."""
    digest = hashlib.sha256(str(machine_guid).strip().lower().encode("utf-8")).hexdigest()[:16]
    return WINDOWS_PREFIX + digest


def read_windows_machine_guid():
    """Read ``MachineGuid`` from the registry; ``None`` on other platforms."""
    try:
        import winreg  # only importable on Windows
    except ImportError:
        return None
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, WINDOWS_GUID_KEY, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY
        ) as key:
            value, _kind = winreg.QueryValueEx(key, "MachineGuid")
    except OSError:
        return None
    value = str(value or "").strip()
    return value or None


def compute_hwid(
    is_mac=None,
    getnode=uuid.getnode,
    uuid_reader=read_platform_uuid,
    is_windows=None,
    windows_guid_reader=read_windows_machine_guid,
):
    """Primary machine fingerprint for licence locking."""
    system = platform.system()
    is_mac = system == "Darwin" if is_mac is None else is_mac
    is_windows = system == "Windows" if is_windows is None else is_windows
    node = str(int(getnode()))
    if is_windows:
        machine_guid = windows_guid_reader()
        if machine_guid:
            return windows_fingerprint(machine_guid)
        return node
    if not is_mac:
        return node

    platform_uuid, _source = uuid_reader(is_mac=True)
    if platform_uuid:
        return fingerprint(platform_uuid)
    return hardware_address(getnode) or node


def legacy_hwid(getnode=uuid.getnode):
    """Pre-3.4.8 fingerprint, kept so an existing binding still matches once."""
    return str(int(getnode()))


def candidate_hwids(
    is_mac=None,
    getnode=uuid.getnode,
    uuid_reader=read_platform_uuid,
    is_windows=None,
    windows_guid_reader=read_windows_machine_guid,
):
    """Fingerprints to accept, most authoritative first."""
    primary = compute_hwid(
        is_mac=is_mac,
        getnode=getnode,
        uuid_reader=uuid_reader,
        is_windows=is_windows,
        windows_guid_reader=windows_guid_reader,
    )
    legacy = legacy_hwid(getnode)
    return [primary] if legacy == primary else [primary, legacy]
