"""Config flow for the MVG integration."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
)

from mvg import MvgApi, MvgApiError, TransportType

from .const import (
    CONF_DESTINATIONS,
    CONF_LINES,
    CONF_NUMBER,
    CONF_PRODUCTS,
    CONF_STATION,
    CONF_STATION_ID,
    CONF_STATION_NAME,
    CONF_TIMEOFFSET,
    DEFAULT_DESTINATIONS,
    DEFAULT_LINES,
    DEFAULT_NUMBER,
    DEFAULT_TIMEOFFSET,
    DOMAIN,
)

ALL_PRODUCTS = [product.value[0] for product in TransportType.all()]

# Product names of older mvg versions that are now plain buses.
LEGACY_PRODUCTS = {
    "ExpressBus": TransportType.BUS.value[0],
    "Nachteule": TransportType.BUS.value[0],
}

MAX_STATION_MATCHES = 25

# Listed first, so the match limit never hides them.
PREFERRED_PLACE = "München"

PRODUCTS_SELECTOR = SelectSelector(
    SelectSelectorConfig(options=ALL_PRODUCTS, multiple=True)
)
MULTI_TEXT_SELECTOR = TextSelector(TextSelectorConfig(multiple=True))


def _clean_list(values: list[str] | None, default: list[str]) -> list[str]:
    """Drop empty values, falling back to the default for an empty list."""
    cleaned = [value.strip() for value in values or [] if value.strip()]
    return cleaned or default


def _migrate_products(products: list[str] | None) -> list[str] | None:
    """Map legacy product names onto current transport types."""
    if not products:
        return None
    migrated = {LEGACY_PRODUCTS.get(product, product) for product in products}
    return [product for product in ALL_PRODUCTS if product in migrated] or None


class MvgConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for MVG."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._matches: dict[str, dict[str, Any]] = {}
        self._name: str | None = None
        self._products: list[str] = []

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Search for a station and pick the modes of transport."""
        errors: dict[str, str] = {}
        if user_input is not None:
            search_term = user_input[CONF_STATION].strip().lower()
            if not search_term:
                errors["base"] = "invalid_station"
            else:
                try:
                    all_stations = await MvgApi.stations_async(
                        session=async_get_clientsession(self.hass)
                    )
                except MvgApiError:
                    errors["base"] = "cannot_connect"
                else:
                    matches = sorted(
                        (
                            station
                            for station in all_stations
                            if search_term in station["name"].lower()
                        ),
                        key=lambda station: (
                            station.get("place") != PREFERRED_PLACE,
                            station["name"],
                        ),
                    )[:MAX_STATION_MATCHES]
                    if not matches:
                        errors["base"] = "invalid_station"
                    else:
                        self._matches = {station["id"]: station for station in matches}
                        self._name = user_input.get(CONF_NAME)
                        self._products = user_input.get(CONF_PRODUCTS, [])
                        return await self.async_step_select()

        schema = vol.Schema(
            {
                vol.Required(CONF_STATION): str,
                vol.Optional(CONF_NAME): str,
                vol.Optional(CONF_PRODUCTS, default=list): PRODUCTS_SELECTOR,
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    async def async_step_select(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Let the user pick the exact station from the search matches."""
        if user_input is not None:
            station = self._matches[user_input[CONF_STATION_ID]]
            await self.async_set_unique_id(station["id"])
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=self._name or station["name"],
                data={
                    CONF_STATION_ID: station["id"],
                    CONF_STATION_NAME: station["name"],
                },
                options={CONF_PRODUCTS: self._products or None},
            )

        return self.async_show_form(
            step_id="select",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_STATION_ID): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(
                                    value=station["id"],
                                    label=f"{station['name']} ({station['place']})"
                                    if station.get("place")
                                    else station["name"],
                                )
                                for station in self._matches.values()
                            ],
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
        )

    async def async_step_import(
        self, import_data: dict[str, Any]
    ) -> config_entries.ConfigFlowResult:
        """Import a single `nextdeparture` entry from YAML configuration."""
        try:
            station = await MvgApi.station_async(
                import_data[CONF_STATION], session=async_get_clientsession(self.hass)
            )
        except MvgApiError:
            return self.async_abort(reason="cannot_connect")
        if station is None:
            return self.async_abort(reason="invalid_station")

        await self.async_set_unique_id(station["id"])
        self._abort_if_unique_id_configured()

        return self.async_create_entry(
            title=import_data.get(CONF_NAME) or station["name"],
            data={
                CONF_STATION_ID: station["id"],
                CONF_STATION_NAME: station["name"],
            },
            options={
                CONF_DESTINATIONS: _clean_list(
                    import_data.get(CONF_DESTINATIONS), DEFAULT_DESTINATIONS
                ),
                CONF_LINES: _clean_list(import_data.get(CONF_LINES), DEFAULT_LINES),
                CONF_PRODUCTS: _migrate_products(import_data.get(CONF_PRODUCTS)),
                CONF_TIMEOFFSET: import_data.get(CONF_TIMEOFFSET, DEFAULT_TIMEOFFSET),
                CONF_NUMBER: import_data.get(CONF_NUMBER, DEFAULT_NUMBER),
            },
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> MvgOptionsFlowHandler:
        """Create the options flow."""
        return MvgOptionsFlowHandler()


class MvgOptionsFlowHandler(config_entries.OptionsFlow):
    """Handle MVG options: destinations, lines, products, timeoffset and number."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(
                data={
                    CONF_DESTINATIONS: _clean_list(
                        user_input.get(CONF_DESTINATIONS), DEFAULT_DESTINATIONS
                    ),
                    CONF_LINES: _clean_list(user_input.get(CONF_LINES), DEFAULT_LINES),
                    CONF_PRODUCTS: user_input.get(CONF_PRODUCTS) or None,
                    CONF_TIMEOFFSET: user_input[CONF_TIMEOFFSET],
                    CONF_NUMBER: user_input[CONF_NUMBER],
                }
            )

        current = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_DESTINATIONS,
                    default=_clean_list(current.get(CONF_DESTINATIONS), []),
                ): MULTI_TEXT_SELECTOR,
                vol.Optional(
                    CONF_LINES,
                    default=_clean_list(current.get(CONF_LINES), []),
                ): MULTI_TEXT_SELECTOR,
                vol.Optional(
                    CONF_PRODUCTS,
                    default=current.get(CONF_PRODUCTS) or [],
                ): PRODUCTS_SELECTOR,
                vol.Optional(
                    CONF_TIMEOFFSET,
                    default=current.get(CONF_TIMEOFFSET, DEFAULT_TIMEOFFSET),
                ): cv.positive_int,
                vol.Optional(
                    CONF_NUMBER,
                    default=current.get(CONF_NUMBER, DEFAULT_NUMBER),
                ): vol.All(cv.positive_int, vol.Range(min=1)),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
