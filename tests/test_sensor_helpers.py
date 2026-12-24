"""Minute arithmetic and departure filtering in sensor.py."""

from __future__ import annotations

import contextlib
import os
import time as real_time
from datetime import datetime, timezone

import pytest
from freezegun.api import FrozenDateTimeFactory

from custom_components.mvg import sensor

# 2026-01-01T12:00:00Z, clear of any DST transition.
NOW = 1767268800


def _freeze(freezer: FrozenDateTimeFactory, at: float) -> None:
    """Pin the clock to the unix timestamp ``at``."""
    freezer.move_to(datetime.fromtimestamp(at, tz=timezone.utc))


@pytest.fixture(autouse=True)
def _clock(freezer):
    _freeze(freezer, NOW)


@contextlib.contextmanager
def _timezone(name: str):
    """Run the block with the process timezone set to ``name``."""
    previous = os.environ.get("TZ")
    os.environ["TZ"] = name
    real_time.tzset()
    try:
        yield
    finally:
        if previous is None:
            del os.environ["TZ"]
        else:
            os.environ["TZ"] = previous
        real_time.tzset()


@pytest.mark.parametrize(
    ("seconds_away", "expected"),
    [(600, 10), (120, 2), (119, 1), (60, 1), (59, 0), (0, 0), (-1, -1), (-59, -1), (-60, -1), (-61, -2), (-180, -3)],
)
def test_minutes_are_rounded_down(seconds_away, expected):
    assert sensor._get_minutes_until_departure(NOW + seconds_away) == expected


# Europe/Berlin 2026: the instants at which local clocks jump.
DST_TRANSITIONS = {
    "spring-forward": int(datetime(2026, 3, 29, 1, 0, tzinfo=timezone.utc).timestamp()),
    "fall-back": int(datetime(2026, 10, 25, 1, 0, tzinfo=timezone.utc).timestamp()),
}


@pytest.mark.parametrize("transition", DST_TRANSITIONS.values(), ids=list(DST_TRANSITIONS))
def test_minutes_survive_a_dst_transition(freezer, transition):
    """Elapsed time, not the gap between two local clock faces."""
    with _timezone("Europe/Berlin"):
        _freeze(freezer, transition - 1800)
        assert sensor._get_minutes_until_departure(transition + 1800) == 60


def _departure(minutes: int, **overrides):
    """A raw departure as returned by MvgApi.departures_async."""
    departure = {
        "time": NOW + minutes * 60,
        "planned": NOW + minutes * 60,
        "delay": 0,
        "platform": 2,
        "realtime": True,
        "line": "U6",
        "destination": "Garching-Forschungszentrum",
        "type": "U-Bahn",
        "icon": "mdi:subway",
        "cancelled": False,
        "messages": [],
    }
    departure.update(overrides)
    return departure


def _filter(departures, destinations=None, lines=None, products=None, timeoffset=0, number=100):
    return sensor._filter_departures(
        departures,
        destinations if destinations is not None else [""],
        lines if lines is not None else [""],
        products,
        timeoffset,
        number,
    )


def test_shapes_the_departure_attributes():
    [result] = _filter([_departure(5)])
    assert result == {
        "destination": "Garching-Forschungszentrum",
        "line": "U6",
        "type": "U-Bahn",
        "cancelled": False,
        "icon": "mdi:subway",
        "platform": 2,
        "time_in_mins": 5,
    }


def test_missing_attribute_becomes_empty_string():
    departure = _departure(5)
    del departure["platform"]
    [result] = _filter([departure])
    assert result["platform"] == ""


def test_no_filters_keep_everything_in_order():
    departures = [_departure(1, line="U3"), _departure(2, line="U6"), _departure(3, line="S1")]
    assert [d["line"] for d in _filter(departures)] == ["U3", "U6", "S1"]


def test_filter_by_destination():
    departures = [
        _departure(1, destination="Klinikum Großhadern"),
        _departure(2, destination="Garching-Forschungszentrum"),
    ]
    result = _filter(departures, destinations=["Klinikum Großhadern"])
    assert [d["destination"] for d in result] == ["Klinikum Großhadern"]


def test_filter_by_line():
    departures = [_departure(1, line="U3"), _departure(2, line="U6"), _departure(3, line="S1")]
    result = _filter(departures, lines=["U6", "S1"])
    assert [d["line"] for d in result] == ["U6", "S1"]


def test_filter_by_product():
    departures = [_departure(1, type="U-Bahn"), _departure(2, type="Bus")]
    result = _filter(departures, products=["Bus"])
    assert [d["type"] for d in result] == ["Bus"]


def test_timeoffset_drops_departures_too_soon():
    departures = [_departure(2), _departure(5), _departure(8)]
    result = _filter(departures, timeoffset=5)
    assert [d["time_in_mins"] for d in result] == [5, 8]


def test_departed_trains_are_dropped():
    """A stale cache still holds trains that have left: never show them."""
    departures = [_departure(-3), _departure(-1), _departure(4)]
    assert [d["time_in_mins"] for d in _filter(departures)] == [4]
