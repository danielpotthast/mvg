"""DataUpdateCoordinator for the MVG integration."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from mvg import MvgApi, TransportType

from .api_resilience import call_with_resilience
from .const import DOMAIN, MAX_DEPARTURES, SCAN_INTERVAL
from .messages import fetch_incident_messages

_LOGGER = logging.getLogger(__name__)


@dataclass
class MvgData:
    """Raw departures and incident messages for a station."""

    departures: list[dict[str, Any]]
    messages: list[dict[str, Any]]


class MvgDataUpdateCoordinator(DataUpdateCoordinator[MvgData]):
    """Coordinator that polls departures and incident messages for one station."""

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ConfigEntry,
        station_id: str,
        timeoffset: int,
        number: int,
        products: list[str] | None,
        has_local_filters: bool = False,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL,
        )
        self._session = async_get_clientsession(hass)
        self._station_id = station_id
        self._timeoffset = timeoffset
        self._limit = max(MAX_DEPARTURES, number) if has_local_filters else number
        self._transport_types = (
            [product for product in TransportType if product.value[0] in products]
            if products
            else None
        )

    async def _async_update_data(self) -> MvgData:
        """Fetch departures and incident messages from the MVG API.

        Departures and messages are treated independently: a failure fetching one
        doesn't blank out the other. If a previous successful poll exists, its data
        is kept as a fallback; only a departures failure on the very first refresh
        (no fallback data available) fails the whole update.
        """
        previous = self.data

        departures_result, messages_result = await asyncio.gather(
            call_with_resilience(
                lambda: MvgApi.departures_async(
                    station_id=self._station_id,
                    limit=self._limit,
                    offset=self._timeoffset,
                    transport_types=self._transport_types,
                    session=self._session,
                )
            ),
            call_with_resilience(lambda: fetch_incident_messages(self._session)),
            return_exceptions=True,
        )

        if isinstance(departures_result, BaseException):
            _LOGGER.warning("Could not update MVG departures: %s", departures_result)
            if previous is None:
                raise UpdateFailed(f"Error fetching departures: {departures_result}") from departures_result
            departures = previous.departures
        else:
            departures = departures_result

        if isinstance(messages_result, BaseException):
            _LOGGER.warning("Could not update MVG incident messages: %s", messages_result)
            messages = previous.messages if previous is not None else []
        else:
            messages = messages_result

        return MvgData(departures=departures, messages=messages)
