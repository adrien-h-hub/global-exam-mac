import ssl
import urllib.error

import pytest

from client.orbit import i18n, net


def http_error(code):
    return urllib.error.HTTPError("https://example.com", code, "error", {}, None)


def test_transient_http_statuses_are_retryable():
    for code in (408, 425, 429, 500, 502, 503, 504):
        assert net.is_transient(http_error(code)) is True
    for code in (400, 401, 403, 404, 422):
        assert net.is_transient(http_error(code)) is False


def test_connection_errors_are_transient():
    assert net.is_transient(urllib.error.URLError(TimeoutError("slow")))
    assert net.is_transient(urllib.error.URLError(ConnectionResetError("reset")))
    assert net.is_transient(urllib.error.URLError("no route"))
    assert net.is_transient(TimeoutError())
    assert net.is_transient(ConnectionError())
    assert net.is_transient(ssl.SSLError("bad handshake"))
    assert net.is_transient(ValueError("permanent")) is False


def test_retry_call_returns_the_first_success():
    calls = []
    assert net.retry_call(lambda: calls.append(True) or "ok", attempts=3, sleep=lambda _: None) == "ok"
    assert calls == [True]


def test_retry_call_retries_until_it_succeeds():
    attempts = []

    def call():
        attempts.append(len(attempts) + 1)
        if len(attempts) < 3:
            raise urllib.error.URLError(TimeoutError("slow"))
        return "recovered"

    delays = []
    assert net.retry_call(call, attempts=4, sleep=delays.append) == "recovered"
    assert len(attempts) == 3
    assert delays == [0.5, 1.0]


def test_retry_call_reraises_the_last_error():
    calls = []

    def call():
        calls.append(True)
        raise urllib.error.URLError(TimeoutError("still offline"))

    with pytest.raises(urllib.error.URLError):
        net.retry_call(call, attempts=3, sleep=lambda _: None)
    assert len(calls) == 3


def test_retry_call_does_not_retry_a_permanent_error():
    calls = []

    def call():
        calls.append(True)
        raise ValueError("nope")

    with pytest.raises(ValueError):
        net.retry_call(call, attempts=4, sleep=lambda _: None)
    assert len(calls) == 1


def test_retry_call_reports_retries_with_delays():
    events = []

    def call():
        raise urllib.error.URLError(TimeoutError("slow"))

    with pytest.raises(urllib.error.URLError):
        net.retry_call(
            call,
            attempts=3,
            base_delay=0.25,
            factor=2.0,
            max_delay=0.4,
            sleep=lambda _: None,
            on_retry=lambda error, attempt, delay: events.append((attempt, delay)),
        )
    assert events == [(1, 0.25), (2, 0.4)]


def test_retry_call_with_a_single_attempt_never_sleeps():
    sleeps = []
    with pytest.raises(ValueError):
        net.retry_call(lambda: (_ for _ in ()).throw(ValueError("x")), attempts=0, sleep=sleeps.append)
    assert sleeps == []


@pytest.mark.parametrize(
    "error, fragment",
    [
        (http_error(503), "HTTP 503"),
        (urllib.error.URLError(TimeoutError()), "hors ligne"),
        (ssl.SSLError("cert"), "TLS"),
        (TimeoutError(), "délai"),
        (ValueError("boom"), "boom"),
    ],
)
def test_describe_error_is_human_readable(error, fragment):
    previous = i18n.get_language()
    try:
        i18n.set_language("fr")
        assert fragment in net.describe_error(error)
    finally:
        i18n.set_language(previous)
