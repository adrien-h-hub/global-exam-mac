"""Session persistence: macOS Keychain first, encrypted file as fallback.

The payload is always encrypted with a key derived from the machine HWID before
it leaves the process, so neither the Keychain entry nor ``session.bin`` is
readable on another machine (and the identity is never passed to ``security``
in clear text).
"""

import base64
import hashlib
import json
import os
import subprocess

from cryptography.fernet import Fernet, InvalidToken

from . import config, proc

KEYCHAIN_SERVICE = "OrbitAutoPilot"
KEYCHAIN_ACCOUNT = "session"
# A locked Keychain or a pending access prompt would otherwise block the Tk thread
# (and CI) forever; `security` is expected to answer in well under this bound.
KEYCHAIN_TIMEOUT = 10
_DISABLE_VALUES = {"1", "true", "yes", "on"}


def keychain_enabled_by_default(environ=None):
    """Allow headless CI and locked-down machines to opt out of the Keychain."""
    environ = os.environ if environ is None else environ
    return str(environ.get("ORBIT_DISABLE_KEYCHAIN", "")).strip().lower() not in _DISABLE_VALUES


def keychain_probe(runner=subprocess.run, is_mac=None, timeout=KEYCHAIN_TIMEOUT):
    """Cheap availability probe used by diagnostics and the smoke test."""
    is_mac = config.IS_MAC if is_mac is None else is_mac
    if not is_mac or not keychain_enabled_by_default():
        return False
    try:
        completed = runner(
            ["security", "list-keychains"],
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
            **proc.hidden_kwargs(),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return getattr(completed, "returncode", 1) == 0


class SessionError(Exception):
    """Raised when a session cannot be encoded or decoded."""


def _fernet(hwid):
    key = base64.urlsafe_b64encode(hashlib.sha256(hwid.encode("utf-8")).digest())
    return Fernet(key)


def encode_session(payload, hwid):
    if not isinstance(payload, dict):
        raise SessionError("session payload must be a mapping")
    return _fernet(hwid).encrypt(json.dumps(payload, sort_keys=True).encode("utf-8")).decode("ascii")


def decode_session(token, hwid):
    if not token:
        return None
    try:
        raw = _fernet(hwid).decrypt(token.encode("ascii"))
    except (InvalidToken, ValueError, UnicodeDecodeError):
        return None
    try:
        payload = json.loads(raw.decode("utf-8"))
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


class SessionStore:
    """Stores ``{"username": ..., "license_key": ...}`` durably.

    ``backend`` reports where the last successful write went ("keychain" or
    "file"), which the UI surfaces when the Keychain is unavailable.
    """

    def __init__(
        self,
        hwid,
        path=None,
        service=KEYCHAIN_SERVICE,
        account=KEYCHAIN_ACCOUNT,
        is_mac=None,
        runner=subprocess.run,
        keychain=True,
        alternate_hwids=None,
    ):
        self.hwid = hwid
        self.alternate_hwids = [
            str(candidate)
            for candidate in (alternate_hwids or ())
            if candidate and str(candidate) != str(hwid)
        ]
        self.path = path or config.SESSION_PATH
        self.service = service
        self.account = account
        self.is_mac = config.IS_MAC if is_mac is None else is_mac
        self.runner = runner
        self.keychain_enabled = bool(keychain and self.is_mac and keychain_enabled_by_default())
        self.backend = None

    # -- keychain ---------------------------------------------------------
    def _keychain_read(self):
        if not self.keychain_enabled:
            return None
        try:
            completed = self.runner(
                [
                    "security",
                    "find-generic-password",
                    "-s",
                    self.service,
                    "-a",
                    self.account,
                    "-w",
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=KEYCHAIN_TIMEOUT,
                **proc.hidden_kwargs(),
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if getattr(completed, "returncode", 1) != 0:
            return None
        return (getattr(completed, "stdout", "") or "").strip() or None

    def _keychain_write(self, token):
        if not self.keychain_enabled:
            return False
        try:
            completed = self.runner(
                [
                    "security",
                    "add-generic-password",
                    "-U",
                    "-s",
                    self.service,
                    "-a",
                    self.account,
                    "-w",
                    token,
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=KEYCHAIN_TIMEOUT,
                **proc.hidden_kwargs(),
            )
        except (OSError, subprocess.SubprocessError):
            return False
        return getattr(completed, "returncode", 1) == 0

    def _keychain_delete(self):
        if not self.keychain_enabled:
            return
        try:
            self.runner(
                [
                    "security",
                    "delete-generic-password",
                    "-s",
                    self.service,
                    "-a",
                    self.account,
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=KEYCHAIN_TIMEOUT,
                **proc.hidden_kwargs(),
            )
        except (OSError, subprocess.SubprocessError):
            return
    # -- file -------------------------------------------------------------
    def _file_read(self):
        try:
            with open(self.path, "r", encoding="ascii") as handle:
                return handle.read().strip() or None
        except (OSError, UnicodeDecodeError):
            return None

    def _file_write(self, token):
        tmp_path = f"{self.path}.tmp"
        try:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            with open(tmp_path, "w", encoding="ascii") as handle:
                handle.write(token)
                handle.flush()
                os.fsync(handle.fileno())
            config.restrict_permissions(tmp_path, 0o600)
            os.replace(tmp_path, self.path)
            return True
        except OSError:
            return False
        finally:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    def _decode_with_candidates(self, token):
        for candidate in (self.hwid, *self.alternate_hwids):
            payload = decode_session(token, candidate)
            if payload:
                # Keep using the key that decrypted the existing payload so a
                # changed primary HWID does not lose saved credentials later.
                self.hwid = candidate
                return payload
        return None

    # -- public API -------------------------------------------------------
    def load(self):
        token = self._keychain_read()
        if token:
            payload = self._decode_with_candidates(token)
            if payload:
                self.backend = "keychain"
                return payload
        token = self._file_read()
        if token:
            payload = self._decode_with_candidates(token)
            if payload:
                self.backend = "file"
                return payload
        return None

    def save(self, payload):
        token = encode_session(payload, self.hwid)
        if self._keychain_write(token):
            self.backend = "keychain"
            # Keep the file in sync so a locked Keychain still starts logged in.
            self._file_write(token)
            return True
        self.backend = "file" if self._file_write(token) else None
        return self.backend is not None

    def clear(self):
        self._keychain_delete()
        try:
            os.remove(self.path)
        except FileNotFoundError:
            pass
        except OSError:
            return False
        self.backend = None
        return True
