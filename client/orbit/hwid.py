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

from . import proc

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
        list(argv),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        **proc.hidden_kwargs(),
    )


def parse_ioreg_uuid(text):
    match = _IOREG_UUID.search(text or "")
    return match.group(1).strip() if match else None


def parse_system_profiler_uuid(text):
    match = _PROFILER_UUID.search(text or "")
    return match.group(1).strip() if match else None


PLATFORM_UUID_SOURCES = (
    ("ioreg", IOREG_COMMAND, parse_ioreg_uuid),
    ("system_profiler", SYSTEM_PROFILER_COMMAND, parse_system_profiler_uuid),
)


def _read_uuid(runner, argv, parser):
    """One source's UUID, or ``None`` when it is missing or broken."""
    try:
        completed = runner(argv)
    except (OSError, subprocess.SubprocessError):
        return None
    if getattr(completed, "returncode", 1) != 0:
        return None
    return parser(getattr(completed, "stdout", "") or "")


def read_platform_uuid(runner=_run, is_mac=None):
    """Return ``(uuid, source)`` from the strongest available macOS source."""
    if is_mac is None:
        is_mac = platform.system() == "Darwin"
    if not is_mac:
        return None, None

    for source, argv, parser in PLATFORM_UUID_SOURCES:
        value = _read_uuid(runner, argv, parser)
        if value:
            return value, source
    return None, None


def read_all_platform_uuids(runner=_run, is_mac=None):
    """Every UUID the macOS sources can supply, strongest source first.

    ``read_platform_uuid`` stops at the first working source for speed. The
    licence check uses this deeper probe only after a machine mismatch, so an
    older binding made with the other source still matches.
    """
    if is_mac is None:
        is_mac = platform.system() == "Darwin"
    if not is_mac:
        return []

    values = []
    for _source, argv, parser in PLATFORM_UUID_SOURCES:
        value = _read_uuid(runner, argv, parser)
        if value and value not in values:
            values.append(value)
    return values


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


def is_strong_hwid(value):
    """True for a hash of a platform UUID or Windows MachineGuid."""
    return str(value or "").startswith((PLATFORM_PREFIX, WINDOWS_PREFIX))


def uuid_fingerprints(values):
    """Fingerprints for each UUID, including case variants.

    The UUID is hashed verbatim, so a source that changes the letter case would
    otherwise look like a different Mac. Both spellings stay valid candidates;
    new bindings always use the first fingerprint.
    """
    digests = []
    for value in values:
        for variant in (value, value.lower(), value.upper()):
            digest = fingerprint(variant)
            if digest not in digests:
                digests.append(digest)
    return digests


def candidate_hwids(
    is_mac=None,
    getnode=uuid.getnode,
    uuid_reader=read_platform_uuid,
    is_windows=None,
    windows_guid_reader=read_windows_machine_guid,
    deep=False,
    uuid_runner=_run,
):
    """Fingerprints to accept, most authoritative first.

    ``deep`` also probes every macOS UUID source and both letter cases. It is
    used only after a licence mismatch, because ``system_profiler`` is slow.
    """
    primary = compute_hwid(
        is_mac=is_mac,
        getnode=getnode,
        uuid_reader=uuid_reader,
        is_windows=is_windows,
        windows_guid_reader=windows_guid_reader,
    )
    values = [primary]

    resolved_mac = platform.system() == "Darwin" if is_mac is None else bool(is_mac)
    if deep and resolved_mac:
        all_uuids = read_all_platform_uuids(runner=uuid_runner, is_mac=True)
        for digest in uuid_fingerprints(all_uuids):
            if digest not in values:
                values.append(digest)
        # A fallback node must never become the binding target when the deeper
        # probe found a real platform fingerprint.
        values.sort(key=lambda value: 0 if is_strong_hwid(value) else 1)

    legacy = legacy_hwid(getnode)
    if legacy and legacy not in values:
        values.append(legacy)
    return values
