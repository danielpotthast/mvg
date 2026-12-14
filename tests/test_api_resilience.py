"""Retry, backoff and rate-limit handling in api_resilience.py."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from mvg import MvgApiError

from custom_components.mvg import api_resilience


class FakeClock:
    """Stand-in for the ``time`` and ``asyncio`` modules of api_resilience."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, delay: float) -> None:
        self.sleeps.append(delay)


@pytest.fixture(autouse=True)
def clock(monkeypatch) -> FakeClock:
    """Freeze time, skip real sleeps and reset the shared rate-limit state."""
    fake = FakeClock()
    monkeypatch.setattr(api_resilience, "time", SimpleNamespace(monotonic=fake.monotonic))
    monkeypatch.setattr(api_resilience, "asyncio", SimpleNamespace(sleep=fake.sleep))
    monkeypatch.setattr(api_resilience, "_rate_limited_until", 0.0)
    monkeypatch.setattr(api_resilience, "_rate_limit_backoff", api_resilience._BASE_BACKOFF)
    return fake


def _http_error(status: int) -> MvgApiError:
    """An error shaped like the ones the mvg package raises."""
    return MvgApiError(f"Bad API call: Got response ({status}) from https://www.mvg.de/api.")


def _factory(*outcomes):
    """A coroutine factory that raises or returns ``outcomes`` in order."""
    calls = []

    def factory():
        async def call():
            outcome = outcomes[len(calls)]
            calls.append(outcome)
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

        return call()

    factory.calls = calls
    return factory


def _run(factory, **kwargs):
    return asyncio.run(api_resilience.call_with_resilience(factory, **kwargs))


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Bad API call: Got response (509) from https://x.", 509),
        ("Bad API call: Got response (503) from https://x.", 503),
        ("Bad API call: Got <class 'aiohttp.ClientError'> from https://x", None),
        ("MVG API is rate limited", None),
    ],
)
def test_extract_status_code(message, expected):
    assert api_resilience._extract_status_code(MvgApiError(message)) == expected


def test_success_returns_result_without_retry(clock):
    factory = _factory(["departure"])
    assert _run(factory) == ["departure"]
    assert len(factory.calls) == 1
    assert clock.sleeps == []


@pytest.mark.parametrize(
    "error",
    [_http_error(502), _http_error(503), MvgApiError("Bad API call: Got <class 'TimeoutError'>")],
    ids=["502", "503", "network"],
)
def test_transient_errors_are_retried(clock, error):
    factory = _factory(error, error, "ok")
    assert _run(factory) == "ok"
    assert len(factory.calls) == 3
    assert len(clock.sleeps) == 2


def test_retry_delay_grows_exponentially(clock):
    error = _http_error(503)
    factory = _factory(error, error, error, "ok")
    _run(factory, base_delay=1.0)
    # Each delay is base * 2**attempt plus up to one second of jitter.
    for attempt, delay in enumerate(clock.sleeps):
        assert 2**attempt <= delay <= 2**attempt + 1


def test_gives_up_after_max_retries(clock):
    error = _http_error(503)
    factory = _factory(*[error] * 4)
    with pytest.raises(MvgApiError):
        _run(factory, max_retries=3)
    assert len(factory.calls) == 4
    assert len(clock.sleeps) == 3


@pytest.mark.parametrize("status", [400, 404, 500])
def test_other_http_errors_are_not_retried(clock, status):
    factory = _factory(_http_error(status))
    with pytest.raises(MvgApiError):
        _run(factory)
    assert len(factory.calls) == 1
    assert clock.sleeps == []


def test_rate_limit_is_not_retried_and_blocks_further_calls(clock):
    factory = _factory(_http_error(509))
    with pytest.raises(MvgApiError):
        _run(factory)
    assert len(factory.calls) == 1
    assert clock.sleeps == []

    blocked = _factory("ok")
    with pytest.raises(MvgApiError, match="rate limited"):
        _run(blocked)
    assert blocked.calls == []


def test_rate_limit_cooldown_expires(clock):
    with pytest.raises(MvgApiError):
        _run(_factory(_http_error(509)))

    clock.now += api_resilience._BASE_BACKOFF
    assert _run(_factory("ok")) == "ok"


def test_rate_limit_backoff_doubles_up_to_the_cap(clock):
    cooldowns = []
    for _ in range(6):
        with pytest.raises(MvgApiError):
            _run(_factory(_http_error(509)))
        cooldowns.append(api_resilience._rate_limited_until - clock.now)
        clock.now = api_resilience._rate_limited_until

    assert cooldowns == [60.0, 120.0, 240.0, 480.0, 600.0, 600.0]


def test_rate_limit_log_states_the_actual_cooldown(clock, caplog):
    logged = []
    for _ in range(2):
        caplog.clear()
        with pytest.raises(MvgApiError):
            _run(_factory(_http_error(509)))
        [record] = [r for r in caplog.records if r.levelname == "WARNING"]
        logged.append(record.getMessage())
        clock.now = api_resilience._rate_limited_until

    assert logged == [
        "MVG API rate limit hit, backing off for 60 seconds",
        "MVG API rate limit hit, backing off for 120 seconds",
    ]


def test_success_resets_the_rate_limit_backoff(clock):
    with pytest.raises(MvgApiError):
        _run(_factory(_http_error(509)))
    clock.now = api_resilience._rate_limited_until

    _run(_factory("ok"))
    assert api_resilience._rate_limit_backoff == api_resilience._BASE_BACKOFF
