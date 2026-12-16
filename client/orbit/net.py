"""Small, testable network resilience helpers.

The updater is the only component that performs an idempotent network read, so
retrying there is safe: a manifest fetch and an artifact download can simply be
repeated. Interactive login never retries silently (that could double-submit),
it reports the failure instead.
"""

import ssl
import time
import urllib.error

from . import i18n

TRANSIENT_HTTP_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})


def is_certificate_error(error):
    """True for TLS certificate failures, which must never be retried."""
    if isinstance(error, ssl.SSLCertVerificationError):
        return True
    if isinstance(error, urllib.error.URLError):
        reason = getattr(error, "reason", None)
        if isinstance(reason, BaseException):
            return is_certificate_error(reason)
        text = str(reason or "").lower()
        return "certificate" in text or "cert_verify" in text
    if isinstance(error, ssl.SSLError):
        text = " ".join(
            str(part or "") for part in (getattr(error, "reason", ""), error)
        ).lower()
        return (
            "certificate" in text
            or "cert_verify" in text
            or "certificate_verify_failed" in text
        )
    return False


def is_transient(error):
    """Whether retrying the same request could plausibly succeed."""
    if is_certificate_error(error):
        return False
    if isinstance(error, urllib.error.HTTPError):
        return int(getattr(error, "code", 0) or 0) in TRANSIENT_HTTP_STATUS
    if isinstance(error, urllib.error.URLError):
        reason = getattr(error, "reason", None)
        if isinstance(reason, BaseException):
            return isinstance(
                reason,
                (
                    TimeoutError,
                    ConnectionError,
                    ssl.SSLError,
                    OSError,
                ),
            )
        return True
    return isinstance(error, (TimeoutError, ConnectionError, ssl.SSLError))


def retry_call(
    call,
    attempts=3,
    base_delay=0.5,
    factor=2.0,
    max_delay=8.0,
    sleep=time.sleep,
    retry_if=is_transient,
    on_retry=None,
):
    """Call ``call`` with exponential backoff on transient failures.

    Re-raises the last exception unchanged once attempts are exhausted or the
    error is permanent (for example a TLS certificate failure).
    """
    try:
        total = int(attempts)
    except (TypeError, ValueError):
        total = 1
    total = max(1, total)
    for attempt in range(1, total + 1):
        try:
            return call()
        except Exception as error:  # noqa: BLE001 - predicate decides what is retryable
            if attempt >= total or not retry_if(error):
                raise
            try:
                delay = min(float(max_delay), float(base_delay) * (float(factor) ** (attempt - 1)))
            except (TypeError, ValueError):
                delay = 0.0
            if on_retry is not None:
                on_retry(error, attempt, delay)
            sleep(delay)
    raise AssertionError("retry_call exhausted without returning or raising")  # pragma: no cover


def describe_error(error):
    """Short, translated explanation for a network failure."""
    if isinstance(error, urllib.error.HTTPError):
        return i18n.t("net.error.http", code=getattr(error, "code", "?"))
    if isinstance(error, urllib.error.URLError):
        return i18n.t("net.error.offline")
    if isinstance(error, ssl.SSLError):
        return i18n.t("net.error.tls")
    if isinstance(error, TimeoutError):
        return i18n.t("net.error.timeout")
    return str(error) or error.__class__.__name__
