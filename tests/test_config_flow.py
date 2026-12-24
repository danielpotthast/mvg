"""Tests for the MVG config and options flow."""

from unittest.mock import AsyncMock

import pytest
import voluptuous as vol
from homeassistant.config_entries import SOURCE_IMPORT, SOURCE_USER
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from mvg import MvgApiError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.mvg.config_flow import MAX_STATION_MATCHES
from custom_components.mvg.const import (
    CONF_DESTINATIONS,
    CONF_LINES,
    CONF_NUMBER,
    CONF_PRODUCTS,
    CONF_STATION,
    CONF_STATION_ID,
    CONF_STATION_NAME,
    CONF_TIMEOFFSET,
    DOMAIN,
)

from .conftest import TEST_STATION, TEST_STATIONS, setup_integration

OTHER_STATION = {"id": "de:09162:5", "name": "Ostbahnhof", "place": "München"}


@pytest.mark.parametrize(
    ("user_input", "title", "options"),
    [
        pytest.param(
            {CONF_STATION: "Hauptbahnhof"},
            "Hauptbahnhof",
            {CONF_PRODUCTS: None},
            id="defaults",
        ),
        pytest.param(
            {CONF_STATION: "Hauptbahnhof", CONF_NAME: "Hbf", CONF_PRODUCTS: ["U-Bahn"]},
            "Hbf",
            {CONF_PRODUCTS: ["U-Bahn"]},
            id="name_and_products",
        ),
    ],
)
@pytest.mark.usefixtures("mock_setup_entry", "mvg_api")
async def test_user_flow(
    hass: HomeAssistant,
    user_input: dict[str, object],
    title: str,
    options: dict[str, object],
) -> None:
    """Test searching, selecting and creating a station entry."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input=user_input
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "select"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input={CONF_STATION_ID: TEST_STATION["id"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == title
    assert result["result"].unique_id == TEST_STATION["id"]
    assert result["data"] == {
        CONF_STATION_ID: TEST_STATION["id"],
        CONF_STATION_NAME: TEST_STATION["name"],
    }
    assert result["options"] == options


@pytest.mark.usefixtures("mock_setup_entry")
async def test_multiple_matches_offers_a_choice(
    hass: HomeAssistant, mvg_api: dict[str, AsyncMock]
) -> None:
    """Test that every search match is offered in the dropdown."""
    mvg_api["stations_async"].return_value = [OTHER_STATION, TEST_STATION]

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input={CONF_STATION: "bahnhof"}
    )
    options = result["data_schema"].schema[CONF_STATION_ID].config["options"]
    assert options == [
        {"value": TEST_STATION["id"], "label": "Hauptbahnhof (München)"},
        {"value": OTHER_STATION["id"], "label": "Ostbahnhof (München)"},
    ]

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input={CONF_STATION_ID: OTHER_STATION["id"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == OTHER_STATION["name"]


@pytest.mark.usefixtures("mock_setup_entry")
async def test_munich_stations_are_offered_first(
    hass: HomeAssistant, mvg_api: dict[str, AsyncMock]
) -> None:
    """Test the match limit never hides Munich behind other places."""
    others = [
        {"id": f"other:{index}", "name": f"A{index:02}, Marienplatz", "place": "Other"}
        for index in range(MAX_STATION_MATCHES + 5)
    ]
    munich = {"id": "de:09162:2", "name": "Marienplatz", "place": "München"}
    mvg_api["stations_async"].return_value = [*others, munich]

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input={CONF_STATION: "Marienplatz"}
    )
    options = result["data_schema"].schema[CONF_STATION_ID].config["options"]
    assert [option["value"] for option in options] == [
        munich["id"],
        *(station["id"] for station in others[: MAX_STATION_MATCHES - 1]),
    ]


@pytest.mark.parametrize(
    ("stations", "side_effect", "search", "error"),
    [
        pytest.param([], None, "Nonexistent", "invalid_station", id="no_match"),
        pytest.param(TEST_STATIONS, None, "   ", "invalid_station", id="blank"),
        pytest.param(
            TEST_STATIONS, MvgApiError("offline"), "Hauptbahnhof", "cannot_connect",
            id="cannot_connect",
        ),
    ],
)
@pytest.mark.usefixtures("mock_setup_entry")
async def test_user_flow_errors_recover(
    hass: HomeAssistant,
    mvg_api: dict[str, AsyncMock],
    stations: list[dict[str, str]],
    side_effect: Exception | None,
    search: str,
    error: str,
) -> None:
    """Test that search errors are shown and the flow can be retried."""
    mvg_api["stations_async"].return_value = stations
    mvg_api["stations_async"].side_effect = side_effect

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input={CONF_STATION: search}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}

    mvg_api["stations_async"].return_value = TEST_STATIONS
    mvg_api["stations_async"].side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input={CONF_STATION: "Hauptbahnhof"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input={CONF_STATION_ID: TEST_STATION["id"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.usefixtures("mock_setup_entry", "mvg_api")
async def test_user_flow_already_configured(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """Test that a station can only be added once."""
    config_entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input={CONF_STATION: "Hauptbahnhof"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input={CONF_STATION_ID: TEST_STATION["id"]}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.parametrize(
    ("import_data", "title", "options"),
    [
        pytest.param(
            {CONF_STATION: "Hauptbahnhof"},
            "Hauptbahnhof",
            {
                CONF_DESTINATIONS: [""],
                CONF_LINES: [""],
                CONF_PRODUCTS: None,
                CONF_TIMEOFFSET: 0,
                CONF_NUMBER: 5,
            },
            id="defaults",
        ),
        pytest.param(
            {
                CONF_STATION: "Hauptbahnhof",
                CONF_NAME: "Hbf",
                CONF_DESTINATIONS: ["Feldmoching"],
                CONF_LINES: ["U2", "U8"],
                CONF_PRODUCTS: ["Nachteule", "U-Bahn", "ExpressBus"],
                CONF_TIMEOFFSET: 2,
                CONF_NUMBER: 3,
            },
            "Hbf",
            {
                CONF_DESTINATIONS: ["Feldmoching"],
                CONF_LINES: ["U2", "U8"],
                CONF_PRODUCTS: ["U-Bahn", "Bus"],
                CONF_TIMEOFFSET: 2,
                CONF_NUMBER: 3,
            },
            id="all_options_and_legacy_products",
        ),
    ],
)
@pytest.mark.usefixtures("mock_setup_entry", "mvg_api")
async def test_import_flow(
    hass: HomeAssistant,
    import_data: dict[str, object],
    title: str,
    options: dict[str, object],
) -> None:
    """Test importing a YAML `nextdeparture` entry."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_IMPORT}, data=import_data
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == title
    assert result["result"].unique_id == TEST_STATION["id"]
    assert result["options"] == options


@pytest.mark.parametrize(
    ("return_value", "side_effect", "reason"),
    [
        pytest.param(None, None, "invalid_station", id="invalid_station"),
        pytest.param(None, MvgApiError("offline"), "cannot_connect", id="offline"),
    ],
)
@pytest.mark.usefixtures("mock_setup_entry")
async def test_import_flow_aborts(
    hass: HomeAssistant,
    mvg_api: dict[str, AsyncMock],
    return_value: dict[str, str] | None,
    side_effect: Exception | None,
    reason: str,
) -> None:
    """Test that failed imports abort with a matching reason."""
    mvg_api["station_async"].return_value = return_value
    mvg_api["station_async"].side_effect = side_effect

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_IMPORT}, data={CONF_STATION: "Missing"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == reason


@pytest.mark.usefixtures("mvg_api")
async def test_options_flow(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """Test changing the options of an entry."""
    await setup_integration(hass, config_entry)

    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_DESTINATIONS: ["Feldmoching", " "],
            CONF_LINES: [],
            CONF_PRODUCTS: ["U-Bahn"],
            CONF_TIMEOFFSET: 3,
            CONF_NUMBER: 10,
        },
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.options == {
        CONF_DESTINATIONS: ["Feldmoching"],
        CONF_LINES: [""],
        CONF_PRODUCTS: ["U-Bahn"],
        CONF_TIMEOFFSET: 3,
        CONF_NUMBER: 10,
    }


@pytest.mark.usefixtures("mvg_api")
async def test_options_flow_rejects_zero_departures(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """Test that at least one departure must be requested."""
    await setup_integration(hass, config_entry)

    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    with pytest.raises(vol.Invalid):
        await hass.config_entries.options.async_configure(
            result["flow_id"], user_input={CONF_TIMEOFFSET: 0, CONF_NUMBER: 0}
        )
