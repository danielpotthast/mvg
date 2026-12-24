"""Fixtures for the MVG integration tests."""

from collections.abc import Generator
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.mvg.const import CONF_STATION_ID, CONF_STATION_NAME, DOMAIN

TEST_STATION = {"id": "de:09162:6", "name": "Hauptbahnhof", "place": "München"}
TEST_STATIONS = [
    TEST_STATION,
    {"id": "de:09162:2", "name": "Marienplatz", "place": "München"},
]
TEST_ENTITY_ID = "sensor.hauptbahnhof"
TEST_MESSAGES = [{"title": "Störung U2", "type": "INCIDENT"}]


def make_departure(
    minutes: float,
    line: str = "U2",
    destination: str = "Feldmoching",
    icon: str | None = "mdi:subway",
) -> dict[str, Any]:
    """Build an API departure leaving the given minutes from now."""
    return {
        "destination": destination,
        "line": line,
        "type": "U-Bahn",
        "cancelled": False,
        "icon": icon,
        "platform": "1",
        "time": int(dt_util.utcnow().timestamp() + minutes * 60),
    }


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Enable loading the custom integration in every test."""


@pytest.fixture
def mock_setup_entry() -> Generator[AsyncMock]:
    """Skip setting up the entry after a config flow."""
    with patch(
        "custom_components.mvg.async_setup_entry", return_value=True
    ) as mock_setup_entry:
        yield mock_setup_entry


@pytest.fixture
def config_entry() -> MockConfigEntry:
    """Return an MVG config entry."""
    return MockConfigEntry(
        domain=DOMAIN,
        title=TEST_STATION["name"],
        unique_id=TEST_STATION["id"],
        data={
            CONF_STATION_ID: TEST_STATION["id"],
            CONF_STATION_NAME: TEST_STATION["name"],
        },
    )


@pytest.fixture
def mvg_api() -> Generator[dict[str, AsyncMock]]:
    """Mock every call to the MVG API."""
    with (
        patch(
            "custom_components.mvg.config_flow.MvgApi.stations_async",
            AsyncMock(return_value=TEST_STATIONS),
        ) as stations_async,
        patch(
            "custom_components.mvg.config_flow.MvgApi.station_async",
            AsyncMock(return_value=TEST_STATION),
        ) as station_async,
        patch(
            "custom_components.mvg.coordinator.MvgApi.departures_async",
            AsyncMock(side_effect=lambda **kwargs: [make_departure(5.5)]),
        ) as departures_async,
        patch(
            "custom_components.mvg.coordinator.fetch_incident_messages",
            AsyncMock(return_value=TEST_MESSAGES),
        ) as fetch_incident_messages,
        patch("custom_components.mvg.api_resilience.asyncio.sleep"),
    ):
        yield {
            "stations_async": stations_async,
            "station_async": station_async,
            "departures_async": departures_async,
            "fetch_incident_messages": fetch_incident_messages,
        }


async def setup_integration(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    options: dict[str, Any] | None = None,
) -> None:
    """Set up the integration with the given entry and options."""
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(config_entry, options=options or {})
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
