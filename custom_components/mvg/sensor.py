"""Support for departure information for public transport in Munich."""
from __future__ import annotations

import logging
from copy import deepcopy
from typing import Any

import voluptuous as vol
from homeassistant.components.sensor import PLATFORM_SCHEMA, SensorEntity
from homeassistant.components.sensor.const import SensorStateClass
from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntry
from homeassistant.const import CONF_NAME, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import PlatformNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import (
    CONF_DESTINATIONS,
    CONF_LINES,
    CONF_NUMBER,
    CONF_PRODUCTS,
    CONF_STATION,
    CONF_TIMEOFFSET,
    DEFAULT_NUMBER,
    DOMAIN,
)
from .coordinator import MvgDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)

CONF_NEXT_DEPARTURE = "nextdeparture"

NONE_ICON = "mdi:clock"

IMPORT_FAILURE_REASONS = ("cannot_connect", "invalid_station")

ATTRIBUTION = "Data provided by mvg.de"

PLATFORM_SCHEMA = PLATFORM_SCHEMA.extend(
    {
        vol.Required(CONF_NEXT_DEPARTURE): [
            {
                vol.Required(CONF_STATION): cv.string,
                vol.Optional(CONF_DESTINATIONS, default=[""]): cv.ensure_list_csv,
                vol.Optional(CONF_LINES, default=[""]): cv.ensure_list_csv,
                vol.Optional(CONF_PRODUCTS, default=None): cv.ensure_list_csv,
                vol.Optional(CONF_TIMEOFFSET, default=0): cv.positive_int,
                vol.Optional(CONF_NUMBER, default=5): cv.positive_int,
                vol.Optional(CONF_NAME): cv.string,
            }
        ]
    }
)


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities_callback: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    """Import the legacy YAML configuration as config entries."""
    all_imported = True
    retry_import = False
    for nextdeparture in config[CONF_NEXT_DEPARTURE]:
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_IMPORT}, data=nextdeparture
        )
        station = nextdeparture[CONF_STATION]
        failed_reason = (
            result["reason"]
            if result["type"] is FlowResultType.ABORT
            and result["reason"] != "already_configured"
            else None
        )
        for reason in IMPORT_FAILURE_REASONS:
            issue_id = f"deprecated_yaml_import_issue_{reason}_{station}"
            if reason != failed_reason:
                ir.async_delete_issue(hass, DOMAIN, issue_id)
                continue
            ir.async_create_issue(
                hass,
                DOMAIN,
                issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=f"deprecated_yaml_import_issue_{reason}",
                translation_placeholders={"station": station},
            )
        if failed_reason is not None:
            all_imported = False
            retry_import |= failed_reason == "cannot_connect"

    if all_imported:
        ir.async_create_issue(
            hass,
            DOMAIN,
            "deprecated_yaml",
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="deprecated_yaml",
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, "deprecated_yaml")

    if retry_import:
        raise PlatformNotReady("Could not connect to MVG to import YAML stations")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry[MvgDataUpdateCoordinator],
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the MVG sensor from a config entry."""
    async_add_entities([MVGSensor(entry)])


def _get_minutes_until_departure(departure_time: int) -> int:
    """Return the minutes until departure, rounded down."""
    time_difference = departure_time - dt_util.utcnow().timestamp()
    return int(time_difference // 60)


def _filter_departures(
    departures: list[dict[str, Any]],
    destinations: list[str],
    lines: list[str],
    products: list[str] | None,
    timeoffset: int,
    number: int,
) -> list[dict[str, Any]]:
    """Filter and shape raw departures according to the entity's options."""
    filtered: list[dict[str, Any]] = []
    for departure in departures:
        if "" not in destinations[:1] and departure["destination"] not in destinations:
            continue

        if "" not in lines[:1] and departure["line"] not in lines:
            continue

        if products and departure["type"] not in products:
            continue

        time_to_departure = _get_minutes_until_departure(departure["time"])
        if time_to_departure < timeoffset:
            continue

        nextdep = {k: departure.get(k, "") for k in ("destination", "line", "type", "cancelled", "icon", "platform")}
        nextdep["time_in_mins"] = time_to_departure
        filtered.append(nextdep)
        if len(filtered) >= number:
            break

    return filtered


class MVGSensor(CoordinatorEntity[MvgDataUpdateCoordinator], SensorEntity):
    """Implementation of an MVG sensor."""

    _attr_attribution = ATTRIBUTION
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_has_entity_name = True

    def __init__(self, entry: ConfigEntry[MvgDataUpdateCoordinator]) -> None:
        """Initialize the sensor."""
        super().__init__(entry.runtime_data)
        self._entry = entry
        self._attr_unique_id = entry.entry_id
        self._attr_name = entry.title
        self._departures: list[dict[str, Any]] = []
        self._messages: list[dict[str, Any]] = []

    def _update_from_coordinator_data(self) -> None:
        """Recompute filtered departures and messages from the latest coordinator data."""
        options = self._entry.options
        self._departures = _filter_departures(
            self.coordinator.data.departures,
            options.get(CONF_DESTINATIONS, [""]),
            options.get(CONF_LINES, [""]),
            options.get(CONF_PRODUCTS),
            options.get(CONF_TIMEOFFSET, 0),
            options.get(CONF_NUMBER, DEFAULT_NUMBER),
        )
        self._messages = self.coordinator.data.messages

    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        self._update_from_coordinator_data()
        self.async_write_ha_state()

    async def async_added_to_hass(self) -> None:
        """Compute the initial state once the entity is added."""
        await super().async_added_to_hass()
        self._update_from_coordinator_data()

    @property
    def native_value(self) -> int | None:
        """Return the next departure time."""
        if not self._departures:
            return None
        return self._departures[0].get("time_in_mins")

    @property
    def icon(self) -> str:
        """Icon to use in the frontend, if any."""
        if not self._departures:
            return NONE_ICON
        return self._departures[0]["icon"] or NONE_ICON

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the state attributes."""
        if not self._departures:
            return None
        attr = dict(self._departures[0])  # next departure attributes
        attr["departures"] = deepcopy(self._departures)  # all departures dictionary
        attr["messages"] = deepcopy(self._messages)  # all messages dictionary
        return attr
