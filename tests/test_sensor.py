"""Tests for the MVG sensor and the YAML import."""

from contextlib import AbstractContextManager, nullcontext
from datetime import timedelta
from typing import Any
from unittest.mock import AsyncMock

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import PlatformNotReady
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from mvg import MvgApiError, TransportType
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.mvg.const import (
    CONF_DESTINATIONS,
    CONF_LINES,
    CONF_NUMBER,
    CONF_PRODUCTS,
    CONF_TIMEOFFSET,
    DOMAIN,
    MIN_REQUESTED_DEPARTURES,
    SCAN_INTERVAL,
)
from custom_components.mvg.sensor import PLATFORM_SCHEMA, async_setup_platform

from .conftest import (
    TEST_ENTITY_ID,
    TEST_MESSAGES,
    TEST_STATION,
    make_departure,
    setup_integration,
)


def _departures(*specs: tuple[float, str, str]) -> list[dict[str, Any]]:
    """Build API departures from (minutes, line, destination) tuples."""
    return [
        make_departure(minutes, line=line, destination=destination)
        for minutes, line, destination in specs
    ]


DEPARTURES = (
    (4, "U2", "Feldmoching"),
    (5, "U8", "Messestadt Ost"),
    (6, "U2", "Feldmoching"),
    (7, "U8", "Feldmoching"),
    (8, "U2", "Messestadt Ost"),
    (9, "U2", "Feldmoching"),
)


@pytest.mark.usefixtures("mvg_api")
async def test_sensor(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """Test the sensor state and attributes."""
    await setup_integration(hass, config_entry)

    state = hass.states.get(TEST_ENTITY_ID)
    assert state is not None
    assert state.state == "5"
    assert state.attributes["unit_of_measurement"] == "min"
    assert state.attributes["icon"] == "mdi:subway"
    assert state.attributes["line"] == "U2"
    assert state.attributes["destination"] == "Feldmoching"
    assert len(state.attributes["departures"]) == 1
    assert state.attributes["messages"] == TEST_MESSAGES


@pytest.mark.parametrize(
    ("options", "limit", "expected_minutes"),
    [
        pytest.param(
            {CONF_NUMBER: 2}, MIN_REQUESTED_DEPARTURES, [4, 5], id="no_local_filters"
        ),
        pytest.param(
            {CONF_NUMBER: 2, CONF_DESTINATIONS: ["Feldmoching"]},
            MIN_REQUESTED_DEPARTURES,
            [4, 6],
            id="destination",
        ),
        pytest.param(
            {CONF_NUMBER: 2, CONF_LINES: ["U2"]}, MIN_REQUESTED_DEPARTURES, [4, 6], id="line"
        ),
        pytest.param(
            {CONF_NUMBER: 3, CONF_DESTINATIONS: ["Feldmoching"], CONF_LINES: ["U2"]},
            MIN_REQUESTED_DEPARTURES,
            [4, 6, 9],
            id="destination_and_line",
        ),
        pytest.param(
            {CONF_NUMBER: 150, CONF_LINES: ["U2"]},
            150,
            [4, 6, 8, 9],
            id="number_above_max",
        ),
        pytest.param(
            {CONF_NUMBER: 2, CONF_TIMEOFFSET: 5},
            MIN_REQUESTED_DEPARTURES,
            [5, 6],
            id="timeoffset",
        ),
    ],
)
async def test_sensor_options(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mvg_api: dict[str, AsyncMock],
    freezer: FrozenDateTimeFactory,
    options: dict[str, Any],
    limit: int,
    expected_minutes: list[int],
) -> None:
    """Test filtering happens before limiting the number of departures."""
    freezer.move_to("2026-08-19 12:00:00+00:00")
    mvg_api["departures_async"].side_effect = lambda **kwargs: _departures(
        *DEPARTURES
    )
    await setup_integration(
        hass, config_entry, {**options, CONF_PRODUCTS: ["U-Bahn"]}
    )

    call = mvg_api["departures_async"].call_args.kwargs
    assert call["station_id"] == TEST_STATION["id"]
    assert call["limit"] == limit
    assert call["offset"] == options.get(CONF_TIMEOFFSET, 0)
    assert call["transport_types"] == [TransportType.UBAHN]
    state = hass.states.get(TEST_ENTITY_ID)
    assert state is not None
    assert [
        departure["time_in_mins"] for departure in state.attributes["departures"]
    ] == expected_minutes


async def test_departed_trains_do_not_reduce_the_number(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mvg_api: dict[str, AsyncMock],
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test just departed trains in the API answer are replaced."""
    freezer.move_to("2026-08-19 12:00:00+00:00")
    departures = [make_departure(minutes) for minutes in (-0.75, -0.75, 1, 2, 3)]
    mvg_api["departures_async"].side_effect = lambda **kwargs: departures[
        : kwargs["limit"]
    ]
    await setup_integration(hass, config_entry, {CONF_NUMBER: 2})

    state = hass.states.get(TEST_ENTITY_ID)
    assert state is not None
    assert [
        departure["time_in_mins"] for departure in state.attributes["departures"]
    ] == [1, 2]


@pytest.mark.parametrize(
    ("minutes", "expected"),
    [
        pytest.param(2.9, "2", id="rounds_down"),
        pytest.param(-0.5, "-1", id="already_departed"),
    ],
)
async def test_sensor_minutes_rounding(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mvg_api: dict[str, AsyncMock],
    freezer: FrozenDateTimeFactory,
    minutes: float,
    expected: str,
) -> None:
    """Test minutes until departure are rounded down."""
    freezer.move_to("2026-08-19 12:00:00+00:00")
    mvg_api["departures_async"].side_effect = lambda **kwargs: [
        make_departure(minutes)
    ]
    await setup_integration(hass, config_entry, {CONF_TIMEOFFSET: -5})

    state = hass.states.get(TEST_ENTITY_ID)
    assert state is not None
    assert state.state == expected


@pytest.mark.parametrize(
    "icon", [pytest.param(None, id="null"), pytest.param("", id="empty")]
)
async def test_sensor_missing_icon(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mvg_api: dict[str, AsyncMock],
    icon: str | None,
) -> None:
    """Test the fallback icon for an empty API icon."""
    mvg_api["departures_async"].side_effect = lambda **kwargs: [
        make_departure(5, icon=icon)
    ]
    await setup_integration(hass, config_entry)

    state = hass.states.get(TEST_ENTITY_ID)
    assert state is not None
    assert state.attributes["icon"] == "mdi:clock"


async def test_sensor_no_departures(
    hass: HomeAssistant, config_entry: MockConfigEntry, mvg_api: dict[str, AsyncMock]
) -> None:
    """Test the sensor without any matching departure."""
    mvg_api["departures_async"].side_effect = lambda **kwargs: []
    await setup_integration(hass, config_entry)

    state = hass.states.get(TEST_ENTITY_ID)
    assert state is not None
    assert state.state == "unknown"
    assert state.attributes["icon"] == "mdi:clock"
    assert "departures" not in state.attributes


async def test_first_refresh_failure_retries_setup(
    hass: HomeAssistant, config_entry: MockConfigEntry, mvg_api: dict[str, AsyncMock]
) -> None:
    """Test a failing first refresh makes the entry retry its setup."""
    mvg_api["departures_async"].side_effect = MvgApiError("offline")
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_later_failures_keep_previous_data(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mvg_api: dict[str, AsyncMock],
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test departures and messages fall back to the last successful poll."""
    await setup_integration(hass, config_entry)

    mvg_api["departures_async"].side_effect = MvgApiError("offline")
    mvg_api["fetch_incident_messages"].side_effect = MvgApiError("offline")
    freezer.tick(SCAN_INTERVAL + timedelta(seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    state = hass.states.get(TEST_ENTITY_ID)
    assert state is not None
    assert state.state != "unavailable"
    assert state.attributes["line"] == "U2"
    assert state.attributes["messages"] == TEST_MESSAGES


async def test_options_update_reloads_entry(
    hass: HomeAssistant, config_entry: MockConfigEntry, mvg_api: dict[str, AsyncMock]
) -> None:
    """Test changed options are applied by reloading the entry."""
    await setup_integration(hass, config_entry)
    assert mvg_api["departures_async"].call_args.kwargs["offset"] == 0

    hass.config_entries.async_update_entry(config_entry, options={CONF_TIMEOFFSET: 3})
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.LOADED
    assert mvg_api["departures_async"].call_args.kwargs["offset"] == 3


def _import_issues(
    issue_registry: ir.IssueRegistry, reason: str
) -> list[ir.IssueEntry]:
    """Return the YAML import repair issues for a failure reason."""
    return [
        issue
        for (domain, _), issue in issue_registry.issues.items()
        if domain == DOMAIN
        and issue.translation_key == f"deprecated_yaml_import_issue_{reason}"
    ]


YAML_CONFIG = {
    "sensor": {
        "platform": DOMAIN,
        "nextdeparture": [{"station": "Hauptbahnhof", "lines": "U2, U8"}],
    }
}


@pytest.mark.usefixtures("mvg_api")
async def test_yaml_import(
    hass: HomeAssistant, issue_registry: ir.IssueRegistry
) -> None:
    """Test a YAML configuration is imported and flagged as deprecated."""
    assert await async_setup_component(hass, "sensor", YAML_CONFIG)
    await hass.async_block_till_done()

    entries = hass.config_entries.async_entries(DOMAIN)
    assert len(entries) == 1
    assert entries[0].options[CONF_LINES] == ["U2", "U8"]
    assert hass.states.get(TEST_ENTITY_ID) is not None
    assert issue_registry.async_get_issue(DOMAIN, "deprecated_yaml") is not None


@pytest.mark.usefixtures("mvg_api")
async def test_yaml_import_is_idempotent(
    hass: HomeAssistant, issue_registry: ir.IssueRegistry
) -> None:
    """Test an already imported station is not imported twice."""
    MockConfigEntry(domain=DOMAIN, unique_id=TEST_STATION["id"]).add_to_hass(hass)

    assert await async_setup_component(hass, "sensor", YAML_CONFIG)
    await hass.async_block_till_done()

    assert len(hass.config_entries.async_entries(DOMAIN)) == 1
    assert issue_registry.async_get_issue(DOMAIN, "deprecated_yaml") is not None


@pytest.mark.parametrize(
    ("side_effect", "reason", "expectation"),
    [
        pytest.param(None, "invalid_station", nullcontext(), id="invalid_station"),
        pytest.param(
            MvgApiError("offline"),
            "cannot_connect",
            pytest.raises(PlatformNotReady),
            id="offline",
        ),
    ],
)
async def test_yaml_import_failure_and_recovery(
    hass: HomeAssistant,
    mvg_api: dict[str, AsyncMock],
    issue_registry: ir.IssueRegistry,
    side_effect: Exception | None,
    reason: str,
    expectation: AbstractContextManager[object],
) -> None:
    """Test failed imports raise a repair that disappears once imported."""
    config = PLATFORM_SCHEMA(YAML_CONFIG["sensor"])
    mvg_api["station_async"].return_value = None
    mvg_api["station_async"].side_effect = side_effect
    with expectation:
        await async_setup_platform(hass, config, AsyncMock())
    await hass.async_block_till_done()

    assert not hass.config_entries.async_entries(DOMAIN)
    assert issue_registry.async_get_issue(DOMAIN, "deprecated_yaml") is None
    issues = _import_issues(issue_registry, reason)
    assert [issue.translation_placeholders for issue in issues] == [
        {"station": "Hauptbahnhof"}
    ]

    mvg_api["station_async"].return_value = TEST_STATION
    mvg_api["station_async"].side_effect = None
    await async_setup_platform(hass, config, AsyncMock())
    await hass.async_block_till_done()

    assert len(hass.config_entries.async_entries(DOMAIN)) == 1
    assert not _import_issues(issue_registry, reason)
    assert issue_registry.async_get_issue(DOMAIN, "deprecated_yaml") is not None
