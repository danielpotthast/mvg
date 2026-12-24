"""The mvg component."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .const import (
    CONF_DESTINATIONS,
    CONF_LINES,
    CONF_NUMBER,
    CONF_PRODUCTS,
    CONF_STATION_ID,
    CONF_TIMEOFFSET,
    DEFAULT_DESTINATIONS,
    DEFAULT_LINES,
    DEFAULT_NUMBER,
    DEFAULT_TIMEOFFSET,
)
from .coordinator import MvgDataUpdateCoordinator

PLATFORMS = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry[MvgDataUpdateCoordinator]) -> bool:
    """Set up MVG from a config entry."""
    options = entry.options
    destinations = options.get(CONF_DESTINATIONS, DEFAULT_DESTINATIONS)
    lines = options.get(CONF_LINES, DEFAULT_LINES)
    coordinator = MvgDataUpdateCoordinator(
        hass,
        entry,
        entry.data[CONF_STATION_ID],
        options.get(CONF_TIMEOFFSET, DEFAULT_TIMEOFFSET),
        options.get(CONF_NUMBER, DEFAULT_NUMBER),
        options.get(CONF_PRODUCTS),
        has_local_filters="" not in destinations[:1] or "" not in lines[:1],
    )
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry[MvgDataUpdateCoordinator]) -> None:
    """Reload the config entry when its options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry[MvgDataUpdateCoordinator]) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
