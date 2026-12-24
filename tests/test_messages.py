"""Fetching and parsing incident messages in messages.py."""

from __future__ import annotations

import asyncio

import aiohttp
import pytest
from mvg import MvgApiError

from custom_components.mvg import messages


class FakeResponse:
    def __init__(self, payload, status: int = 200, content_type: str = "application/json") -> None:
        self._payload = payload
        self.status = status
        self.content_type = content_type

    async def json(self):
        return self._payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeSession:
    """Minimal stand-in for aiohttp.ClientSession.get()."""

    def __init__(self, response: FakeResponse | None = None, error: Exception | None = None) -> None:
        self._response = response
        self._error = error
        self.urls: list[str] = []

    def get(self, url: str):
        self.urls.append(url)
        if self._error is not None:
            raise self._error
        return self._response


def _fetch(session: FakeSession):
    return asyncio.run(messages.fetch_incident_messages(session))


INCIDENT = {
    "title": "Störung U6",
    "description": "Signalstörung",
    "publication": 1767268800000,
    "validFrom": 1767268800500,
    "validTo": 1767272400000,
    "type": "INCIDENT",
    "provider": "MVG",
    "lines": [
        {
            "label": "U6",
            "transportType": "UBAHN",
            "network": "swm",
            "divaId": "010U6",
            "sev": False,
        }
    ],
}


def test_uses_the_given_session():
    session = FakeSession(FakeResponse([]))
    assert _fetch(session) == []
    assert session.urls == [messages.MESSAGES_URL]


def test_parses_an_incident():
    [message] = _fetch(FakeSession(FakeResponse([INCIDENT])))

    assert message["title"] == "Störung U6"
    assert message["description"] == "Signalstörung"
    # Milliseconds from the API become whole seconds.
    assert message["publication"] == 1767268800
    assert message["validFrom"] == 1767268800
    assert message["validTo"] == 1767272400
    assert message["type"] == "INCIDENT"
    assert message["provider"] == "MVG"
    assert message["lines"] == [
        {
            "label": "U6",
            "transportType": "U-Bahn",
            "network": "swm",
            "divaId": "010U6",
            "sev": False,
        }
    ]


def test_only_incidents_are_kept():
    schedule_change = {**INCIDENT, "type": "SCHEDULE_CHANGE", "title": "Fahrplanänderung"}
    result = _fetch(FakeSession(FakeResponse([schedule_change, INCIDENT])))
    assert [m["title"] for m in result] == ["Störung U6"]


def test_missing_fields_get_defaults():
    [message] = _fetch(FakeSession(FakeResponse([{"type": "INCIDENT"}])))
    assert message["title"] == "Unknown"
    assert message["description"] == "No description available"
    assert message["publication"] == 0
    assert message["lines"] == []


def test_unknown_transport_type_falls_back():
    incident = {**INCIDENT, "lines": [{"label": "X1", "transportType": "HOVERCRAFT"}]}
    [message] = _fetch(FakeSession(FakeResponse([incident])))
    assert message["lines"][0]["transportType"] == messages.UNKNOWN_TRANSPORT_TYPE[0]


def test_http_error_keeps_the_status_in_the_message():
    with pytest.raises(MvgApiError, match=r"\(509\)"):
        _fetch(FakeSession(FakeResponse([], status=509)))


def test_wrong_content_type_is_an_error():
    with pytest.raises(MvgApiError, match="content type"):
        _fetch(FakeSession(FakeResponse("<html>", content_type="text/html")))


def test_client_error_is_wrapped():
    with pytest.raises(MvgApiError) as excinfo:
        _fetch(FakeSession(error=aiohttp.ClientConnectionError("down")))
    assert isinstance(excinfo.value.__cause__, aiohttp.ClientError)


@pytest.mark.parametrize("payload", [{"not": "a list"}, [{"type": "INCIDENT", "publication": "x"}]])
def test_unexpected_payload_is_an_error(payload):
    with pytest.raises(MvgApiError, match="parse"):
        _fetch(FakeSession(FakeResponse(payload)))
