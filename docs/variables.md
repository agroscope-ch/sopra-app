# Meteorological variables

## MeteoSwiss → model input

| Model input | Original SOPRA input (`.std`) | MeteoSwiss (SwissMetNet, hourly) | Description (MeteoSwiss) | Unit |
|---|---|---|---|---|
| `T_air` | `Tmit` | `tre200h0` | Air temperature 2 m above ground; hourly mean | °C |
| `radiation` | `Strahlung` | `gre000h0` | Global radiation; hourly mean | W/m² |
| `T_soil` | `Tbod_5cm` | `tso005hs` | Soil temperature at 5 cm depth; hourly current value | °C |
| `doy`, `hour` | `Tagnr`, `Stunde` | from `reference_timestamp` | | |

- **Soil temperature:** there is no hourly-mean soil temperature (`tso005h0`). MeteoSwiss publishes the instantaneous value at the end of the hour (`tso005hs`).
- **Radiation:** feeds the trunk (bark) temperature used by codling moth, plum fruit moth, summer fruit tortrix, European red mite and smaller fruit tortrix.
- **Air temperature only:** apple blossom weevil, pear psylla and rosy apple aphid.
- **Soil temperature:** used only by cherry fruit fly and apple sawfly.

The app reads each model's needs from its spec (`sopra_app/models.py: needed_inputs`). A station without soil temperature therefore still runs the other models.

## Sources

| What | URL |
|---|---|
| Station item (STAC) | `https://data.geo.admin.ch/api/stac/v1/collections/ch.meteoschweiz.ogd-smn/items/{abbr}` |
| Hourly data, by decade | `https://data.geo.admin.ch/ch.meteoschweiz.ogd-smn/{abbr}/ogd-smn_{abbr}_h_historical_{d0}-{d0+9}.csv` |
| Hourly data, 1 January last year → yesterday | `…/ogd-smn_{abbr}_h_recent.csv` |
| Hourly data, today | `…/ogd-smn_{abbr}_h_now.csv` |
| Metadata | `https://data.geo.admin.ch/ch.meteoschweiz.ogd-smn/ogd-smn_meta_{stations,parameters,datainventory}.csv` |

**File format:**
- `;`-separated and cp1252-encoded;
- timestamps written `dd.mm.yyyy HH:MM`, in **UTC**, marking the **end** of the hour;
- missing values left empty.

When a timestamp appears in several files, the newest file wins: now > recent > historical.

MeteoSwiss notes that hourly values before 2018 were computed on the SYNOP schedule. The SOPRA project reproduces the original Agroscope archive more closely with 10-minute data (SOPRA, ADR 0005). The app uses the hourly product as published, like SOPRA's long-term reference set.

## Hour convention

SOPRA hour *h* (1…24) of day *d* is the hour ending at *h*:00 **UTC+1 all year**, i.e. Swiss winter time with no daylight saving. That is the MeteoSwiss row stamped (*h*−1):00 UTC of day *d*. So:

- a season (calendar year *Y*) is the rows 01.01.*Y* 00:00 … 31.12.*Y* 23:00 UTC;
- `doy = timestamp.day_of_year`;
- `hour = timestamp.hour + 1`.

This is the convention of SOPRA's `test_kit/build_inputs.py` (`--source hourly`). `tests/test_meteo.py` checks that the app reproduces that builder's Basel 2021 file exactly.

## Gaps

The models step through the input hour by hour. An hour missing from the input is skipped, and the model's clock skips with it, as in the original program. The app:

1. checks only the variables the model needs; the others are filled with 0, and the model never reads them;
2. interpolates gaps of up to 3 h linearly;
3. leaves longer gaps out and reports them (*n* h missing);
4. does not run a model when fewer than 80 % of the season's hours are usable. Chur 2023–2026 is an example: its soil temperature is missing, so cherry fruit fly and apple sawfly are not run there.
