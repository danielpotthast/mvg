> [!WARNING]
> This project is not an official project from the Münchner Verkehrsgesellschaft (MVG).
> Therefore, the following usage restrictions from the MVG Imprint do apply to all users of this home assistant integration:
>
> > Our systems are used for direct customer interaction. The processing of our content or data by third parties requires our express consent. For private, non-commercial purposes, moderate use is tolerated without our explicit consent. Any form of data mining does not constitute moderate use. We reserve the right to revoke this permission in principle or in individual cases. Please direct any questions to: redaktion@mvg.de<br>
> >
> > (from https://www.mvg.de/impressum.html, accessed on 13. Nov 2023)

# HACS-Plugin: MVG

The `mvg` sensor will give you the departure time of the next bus, tram, subway, or train at the next station or stop in the Munich public transport network. Additional details such as the line number and destination are present in the attributes, including a `messages` attribute with current incidents affecting the station's lines.

## Credits

I've copied and adapted the code from [fellnerse](https://github.com/fellnerse)’s [PR](https://github.com/home-assistant/core/pull/97271). Departures, stations and incident messages are fetched using the [mvg](https://pypi.org/project/mvg/) PyPI package.

## Setup

1. Go to **Settings > Devices & services > Add integration** and select **MVG**.
2. Search for your station or stop, for example `Hauptbahnhof`. Optionally give the sensor a name and pick the modes of transport (all modes if none are selected).
3. If several stations match, select the right one from the list.

Each station is added as its own entry. A station can only be added once.

## Options

Select **Configure** on an entry to change its options:

- **Destinations:** Only include departures heading to one of these final stops, for example `Feldmoching`. Leave empty for all destinations.
- **Lines:** Only include departures of these lines, for example `U2` or `N41`. Leave empty for all lines.
- **Modes of transport:** `Bahn`, `S-Bahn`, `U-Bahn`, `Tram`, `Bus`, `Regionalbus` and `Schiff`. All modes if none are selected.
- **Time offset (minutes):** Do not show departures leaving sooner than this. Useful if it takes you a few minutes to get to the stop. Defaults to `0`.
- **Number of departures:** How many upcoming departures are stored in the `departures` attribute. Defaults to `5`.

## Sensor

The state is the number of minutes until the next matching departure. The attributes contain the details of that departure (`line`, `destination`, `type`, `platform`, `cancelled`, `time_in_mins`), a `departures` list with all upcoming departures up to the configured number, and a `messages` list with current incident messages.

For example, the minutes until the second departure (this requires **Number of departures** to be at least `2`):

```jinja2
{{ state_attr('sensor.hauptbahnhof', 'departures')[1].time_in_mins }}
```

## Migrating from YAML

Configuring this integration in `configuration.yaml` is deprecated. Existing YAML configurations like the one below are imported automatically when Home Assistant starts:

```yaml
sensor:
  - platform: mvg
    nextdeparture:
      - station: Hauptbahnhof
        name: Hbf
        destinations: ['Messestadt Ost', 'Erding']
        products: ['S-Bahn', 'U-Bahn']
        timeoffset: 2
      - station: Sendlinger Tor
        lines: ['U2', 'U8']
        number: 5
```

- Each `nextdeparture` entry becomes its own entry with the same options.
- Once everything has been imported, a repair issue tells you that the YAML block can be removed.
- If a station cannot be found, a repair issue asks you to remove that entry and add the station via the UI instead.
- If the MVG service cannot be reached, the import is retried automatically. Keep the YAML configuration until it succeeds.
- The former product names `ExpressBus` and `Nachteule` are mapped to `Bus`.

## Development

```bash
uv venv --python 3.14 .venv
uv pip install --python .venv/bin/python -r requirements-dev.txt
.venv/bin/python -m pytest
```
