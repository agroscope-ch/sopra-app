"""MeteoSwiss open data (OGD, SwissMetNet) for the SOPRA models.

Data: MeteoSwiss, CC BY 4.0, https://opendatadocs.meteoswiss.ch . All OGD timestamps
are UTC and, for hourly data, mark the END of the hour.

Model input <- MeteoSwiss hourly parameter (see docs/variables.md):
    T_air      <- tre200h0  air temperature 2 m above ground, hourly mean (°C)
    radiation  <- gre000h0  global radiation, hourly mean (W/m²)
    T_soil     <- tso005hs  soil temperature at 5 cm, value at the end of the hour (°C)

Time convention of the SOPRA models (legacy .std files): hour h (1..24) of day d is
the hour ending at h:00 UTC+1, i.e. the OGD row stamped (h-1):00 UTC of day d. So a
season (calendar year Y) is the rows 01.01.Y 00:00 .. 31.12.Y 23:00 UTC, with
doy = timestamp.dayofyear and hour = timestamp.hour + 1.
"""

from __future__ import annotations

import datetime as dt
import io
import os
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd
import requests

APP_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = APP_DIR / "data"
SHIPPED_METEO = DATA_DIR / "meteo"                     # committed: SOPRA stations, 2020-2026
CACHE_DIR = Path(os.environ.get("SOPRA_APP_CACHE", APP_DIR / "cache"))
USER_METEO = CACHE_DIR / "meteo"                       # downloaded from the app (not committed)
META_CACHE = CACHE_DIR / "meta"

BASE = "https://data.geo.admin.ch/ch.meteoschweiz.ogd-smn"
STAC_ITEM = "https://data.geo.admin.ch/api/stac/v1/collections/ch.meteoschweiz.ogd-smn/items/{abbr}"
META_URL = BASE + "/ogd-smn_meta_{kind}.csv"           # kind: stations | parameters | datainventory

# model input name -> MeteoSwiss hourly parameter
PARAMS = {"T_air": "tre200h0", "radiation": "gre000h0", "T_soil": "tso005hs"}
MODEL_COLUMNS = ["doy", "hour", "T_air", "radiation", "T_soil"]
MAX_GAP_HOURS = 3          # gaps up to this length are linearly interpolated, longer ones dropped
MIN_COVERAGE = 0.8         # a model is not run when less than this share of its season's hours is usable
TIMEOUT = 60
ASSUMED_SPEED = 2e6        # bytes/s, for the download-time estimate
FALLBACK_SIZE = {"historical": 8e6, "recent": 1.2e6, "now": 2e3}


def first_year() -> int:
    return 1981


def current_year() -> int:
    return dt.datetime.now(dt.timezone.utc).year


# ------------------------------------------------------------------ HTTP
def _session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = "sopra-app"
    return s


def _get(url: str, **kw) -> requests.Response:
    r = _session().get(url, timeout=TIMEOUT, **kw)
    r.raise_for_status()
    return r


# ------------------------------------------------------------------ metadata
def _read_meta_csv(source) -> pd.DataFrame:
    return pd.read_csv(source, sep=";", encoding="cp1252", dtype=str, keep_default_na=False)


def meta(kind: str, max_age_h: float = 24) -> pd.DataFrame:
    """One OGD metadata table: cached on disk, refreshed after max_age_h; offline fallback
    to the stale cache, then to the snapshot shipped in data/meta/."""
    name = f"ogd-smn_meta_{kind}.csv"
    cached = META_CACHE / name
    if cached.exists() and time.time() - cached.stat().st_mtime < max_age_h * 3600:
        return _read_meta_csv(cached)
    try:
        content = _get(META_URL.format(kind=kind)).content
        META_CACHE.mkdir(parents=True, exist_ok=True)
        tmp = cached.with_suffix(".part")
        tmp.write_bytes(content)
        tmp.replace(cached)
        return _read_meta_csv(io.BytesIO(content))
    except (requests.RequestException, OSError):
        for p in (cached, DATA_DIR / "meta" / name):
            if p.exists():
                return _read_meta_csv(p)
        raise


def _parse_dt(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s.replace("", None), format="%d.%m.%Y %H:%M")


def stations() -> pd.DataFrame:
    """SwissMetNet stations measuring hourly air temperature, with the period of each
    model variable: columns abbr, name, canton, lat, lon, height, sopra, and
    since_<var>, till_<var> (NaT till = still running) for var in PARAMS."""
    st = meta("stations")
    inv = meta("datainventory")
    inv = inv[inv["parameter_shortname"].isin(PARAMS.values())].copy()
    inv["since"] = _parse_dt(inv["data_since"])
    inv["till"] = _parse_dt(inv["data_till"])
    out = pd.DataFrame({
        "abbr": st["station_abbr"], "name": st["station_name"], "canton": st["station_canton"],
        "lat": pd.to_numeric(st["station_coordinates_wgs84_lat"]),
        "lon": pd.to_numeric(st["station_coordinates_wgs84_lon"]),
        "height": pd.to_numeric(st["station_height_masl"], errors="coerce"),
    })
    for var, p in PARAMS.items():
        sub = inv[inv["parameter_shortname"] == p].drop_duplicates("station_abbr").set_index("station_abbr")
        out[f"since_{var}"] = out["abbr"].map(sub["since"])
        out[f"till_{var}"] = out["abbr"].map(sub["till"])
    out = out[out["since_T_air"].notna()]
    out["sopra"] = out["abbr"].isin(sopra_stations())
    return out.sort_values("name").reset_index(drop=True)


def sopra_stations() -> list[str]:
    return pd.read_csv(DATA_DIR / "stations_sopra.csv", comment="#")["abbr"].tolist()


def parameter_descriptions(lang: str = "en") -> pd.DataFrame:
    p = meta("parameters")
    p = p[p["parameter_shortname"].isin(PARAMS.values())]
    return pd.DataFrame({"model input": [k for k, v in PARAMS.items() for s in p["parameter_shortname"] if s == v],
                         "MeteoSwiss": p["parameter_shortname"].values,
                         "description": p[f"parameter_description_{lang}"].values,
                         "unit": p["parameter_unit"].values})


# ------------------------------------------------------------------ availability
def season_bounds(year: int) -> tuple[pd.Timestamp, pd.Timestamp]:
    """First and last OGD timestamps (UTC) of a season."""
    return pd.Timestamp(year, 1, 1, 0), pd.Timestamp(year, 12, 31, 23)


def availability(row: pd.Series, year: int) -> dict[str, str]:
    """Inventory status of each model variable for one station row of stations():
    'ok' (whole season, or up to now for the running season), 'partial' or 'missing'."""
    t0, t1 = season_bounds(year)
    now = pd.Timestamp.now(tz="UTC").tz_localize(None).floor("h")
    t1 = min(t1, now)
    out = {}
    for var in PARAMS:
        since, till = row[f"since_{var}"], row[f"till_{var}"]
        end = now if pd.isna(till) else till
        if pd.isna(since) or since > t1 or end < t0:
            out[var] = "missing"
        elif since <= t0 and end >= t1 - pd.Timedelta(days=2):
            out[var] = "ok"
        else:
            out[var] = "partial"
    return out


# ------------------------------------------------------------------ files
def decade_file(abbr: str, year: int) -> str:
    d0 = year - year % 10
    return f"ogd-smn_{abbr.lower()}_h_historical_{d0}-{d0 + 9}.csv"


def needed_files(abbr: str, years: list[int]) -> list[str]:
    """Hourly OGD files covering the seasons. Decade files hold complete past years;
    'recent' runs from 1 January of last year to yesterday, 'now' covers today."""
    names = {decade_file(abbr, y) for y in years}
    if max(years) >= current_year() - 1:
        names |= {f"ogd-smn_{abbr.lower()}_h_recent.csv", f"ogd-smn_{abbr.lower()}_h_now.csv"}
    return sorted(names)


def file_url(name: str) -> str:
    abbr = name.split("_")[1]
    return f"{BASE}/{abbr}/{name}"


@dataclass
class DownloadPlan:
    abbr: str
    years: list[int]
    files: dict[str, int] = field(default_factory=dict)    # name -> size in bytes (estimated if unknown)
    missing: list[str] = field(default_factory=list)       # not served by MeteoSwiss

    @property
    def total_bytes(self) -> int:
        return sum(self.files.values())

    @property
    def seconds(self) -> float:
        return self.total_bytes / ASSUMED_SPEED + 1.0 * len(self.files)


def plan_download(abbr: str, years: list[int]) -> DownloadPlan:
    """Which files a download needs and their size (HTTP HEAD; MeteoSwiss answers 403
    for a file that does not exist)."""
    plan = DownloadPlan(abbr, sorted(years))
    s = _session()
    for name in needed_files(abbr, years):
        kind = "now" if name.endswith("_now.csv") else "recent" if name.endswith("_recent.csv") else "historical"
        try:
            r = s.head(file_url(name), timeout=TIMEOUT)
        except requests.RequestException:
            plan.files[name] = int(FALLBACK_SIZE[kind])
            continue
        if r.status_code in (403, 404):
            plan.missing.append(name)
        else:
            plan.files[name] = int(r.headers.get("content-length") or FALLBACK_SIZE[kind])
    return plan


def _read_ogd_csv(path: Path) -> pd.DataFrame:
    head = pd.read_csv(path, sep=";", encoding="cp1252", nrows=0).columns
    cols = ["reference_timestamp", *[p for p in PARAMS.values() if p in head]]
    df = pd.read_csv(path, sep=";", encoding="cp1252", usecols=cols, na_values=["", "-"])
    df["reference_timestamp"] = pd.to_datetime(df["reference_timestamp"], format="%d.%m.%Y %H:%M")
    for p in PARAMS.values():
        if p not in df:
            df[p] = np.nan
    return df.set_index("reference_timestamp")[list(PARAMS.values())].astype("float64")


def download(plan: DownloadPlan, progress: Callable[[float, str], None] | None = None,
             dest_dir: Path | None = None) -> list[Path]:
    """Download the plan's files (streamed, progress by bytes), keep the three model
    variables and write one parquet per season into the user cache. Returns the paths."""
    progress = progress or (lambda f, msg: None)
    total = max(plan.total_bytes, 1)
    done = 0
    frames = []
    s = _session()
    with tempfile.TemporaryDirectory(prefix="sopra-app-") as tmp:
        for name, size in plan.files.items():
            dest = Path(tmp) / name
            with s.get(file_url(name), stream=True, timeout=TIMEOUT) as r:
                if r.status_code in (403, 404):
                    plan.missing.append(name)
                    done += size
                    continue
                r.raise_for_status()
                with open(dest, "wb") as fh:
                    for chunk in r.iter_content(chunk_size=1 << 16):
                        fh.write(chunk)
                        done += len(chunk)
                        progress(min(done / total, 1.0), f"{plan.abbr.upper()}: {name} "
                                 f"({done / 1e6:.1f} / {total / 1e6:.1f} MB)")
            frames.append((name, _read_ogd_csv(dest)))
    # newest source wins on duplicated timestamps: now > recent > historical
    rank = {"now": 0, "recent": 1}
    frames.sort(key=lambda nf: rank.get(nf[0].rsplit("_", 1)[-1].removesuffix(".csv"), 2))
    data = pd.concat([f for _, f in frames]) if frames else pd.DataFrame(columns=list(PARAMS.values()))
    data = data[~data.index.duplicated(keep="first")].sort_index()
    dest_dir = Path(dest_dir or USER_METEO)
    dest_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for y in plan.years:
        t0, t1 = season_bounds(y)
        season = data.loc[t0:t1]
        if season.empty:
            continue
        p = dest_dir / f"{plan.abbr.upper()}_{y}.parquet"
        save_season(season, p)
        paths.append(p)
    progress(1.0, f"{plan.abbr.upper()}: done")
    return paths


def save_season(season: pd.DataFrame, path: Path) -> None:
    season = season.copy()
    season.index.name = "time_utc"
    season.to_parquet(path, compression="zstd")


# ------------------------------------------------------------------ local data
def local_path(abbr: str, year: int) -> Path | None:
    """User download first (may be fresher), then the shipped data."""
    for d in (USER_METEO, SHIPPED_METEO):
        p = d / f"{abbr.upper()}_{year}.parquet"
        if p.exists():
            return p
    return None


def load_path(path: Path) -> pd.DataFrame:
    return pd.read_parquet(path)


def load(abbr: str, year: int) -> pd.DataFrame | None:
    p = local_path(abbr, year)
    return None if p is None else load_path(p)


def coverage(df: pd.DataFrame, year: int) -> dict[str, float]:
    """Share of the season's hours (up to the last observation for the running season)
    with a measured value, per model input."""
    t0, t1 = season_bounds(year)
    data = df.loc[t0:t1]
    if data.empty:
        return {v: 0.0 for v in PARAMS}
    end = t1 if year < current_year() else data.index.max()
    n = len(pd.date_range(t0, end, freq="h"))
    return {v: float(data[p].notna().sum()) / n for v, p in PARAMS.items()}


def is_stale(df: pd.DataFrame, year: int, max_lag_h: int = 36) -> bool:
    """For the running season: is the local data older than max_lag_h hours?"""
    if year < current_year() or df.empty:
        return False
    now = pd.Timestamp.now(tz="UTC").tz_localize(None)
    return (now - df.index.max()) > pd.Timedelta(hours=max_lag_h)


# ------------------------------------------------------------------ model input
@dataclass
class Quality:
    expected: int          # hours in the season (up to the last observation for the running season)
    present: int           # hours with all needed variables measured
    interpolated: int      # hours filled by linear interpolation (gaps <= MAX_GAP_HOURS)
    dropped: int           # hours left out (longer gaps): the model clock skips them
    last: pd.Timestamp | None

    @property
    def dropped_share(self) -> float:
        return self.dropped / self.expected if self.expected else 1.0

    def summary(self) -> str:
        s = (f"{self.present / self.expected:.1%} of hours measured" if self.expected else "no data")
        if self.interpolated:
            s += f", {self.interpolated} h interpolated"
        if self.dropped:
            s += f", {self.dropped} h missing (skipped by the model)"
        return s


def to_model_input(df: pd.DataFrame, year: int, needed: set[str]) -> tuple[pd.DataFrame, Quality]:
    """Hourly OGD data of one season -> model input (doy, hour, T_air, radiation, T_soil).

    Only the variables in ``needed`` must be present; the others are filled with 0
    (the model never reads them). Gaps of <= MAX_GAP_HOURS hours are interpolated
    linearly; longer gaps, and hours before the first / after the last observation,
    are dropped (the legacy behaviour: the model clock skips them).
    """
    t0, t1 = season_bounds(year)
    data = df.loc[t0:t1]
    needed_params = [PARAMS[v] for v in PARAMS if v in needed]
    if needed_params:
        last_valid = data[needed_params].dropna().index.max()
    else:
        last_valid = data.index.max()
    if pd.isna(last_valid):
        empty = pd.DataFrame(columns=MODEL_COLUMNS)
        return empty, Quality(0, 0, 0, 0, None)
    end = t1 if year < current_year() else last_valid
    idx = pd.date_range(t0, end, freq="h")
    data = data.reindex(idx)
    measured = data[needed_params].notna().all(axis=1) if needed_params else pd.Series(True, index=idx)
    filled = data.copy()
    for p in needed_params:
        filled[p] = data[p].interpolate(method="time", limit=MAX_GAP_HOURS, limit_area="inside")
        # interpolate() with limit fills the first hours of a long gap too: undo that
        run = data[p].isna()
        run_id = (~run).cumsum()
        run_len = run.groupby(run_id).transform("sum")
        filled.loc[run & (run_len > MAX_GAP_HOURS), p] = np.nan
    ok = filled[needed_params].notna().all(axis=1) if needed_params else pd.Series(True, index=idx)
    out = pd.DataFrame({
        "doy": idx.day_of_year, "hour": idx.hour + 1,
        **{v: (filled[PARAMS[v]].round(2) if v in needed else 0.0) for v in PARAMS},
    }, index=idx)[MODEL_COLUMNS]
    out = out[ok.values]
    q = Quality(expected=len(idx), present=int(measured.sum()), interpolated=int((ok & ~measured).sum()),
                dropped=int((~ok).sum()), last=last_valid)
    return out.reset_index(drop=True), q
