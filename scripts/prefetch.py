"""Build the data shipped with the app: hourly MeteoSwiss data of the SOPRA stations.

Writes data/meteo/{ABBR}_{year}.parquet (UTC index; tre200h0, gre000h0, tso005hs) and
a snapshot of the MeteoSwiss metadata in data/meta/ (used when the app is offline).
Each decade file is downloaded once per station and split into seasons.

Usage:
    python scripts/prefetch.py                    # SOPRA stations, 2020 .. current year
    python scripts/prefetch.py --years 2018-2026 --stations BER,SIO
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sopra_app import meteo  # noqa: E402


def parse_years(spec: str) -> list[int]:
    a, _, b = spec.partition("-")
    return list(range(int(a), int(b or a) + 1))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--years", default=f"2020-{meteo.current_year()}")
    ap.add_argument("--stations", help="comma-separated abbreviations (default: data/stations_sopra.csv)")
    ap.add_argument("--out", default=str(meteo.SHIPPED_METEO))
    a = ap.parse_args(argv)
    years = parse_years(a.years)
    abbrs = [s.strip().upper() for s in a.stations.split(",")] if a.stations else meteo.sopra_stations()

    # metadata snapshot (offline fallback)
    snap = meteo.DATA_DIR / "meta"
    snap.mkdir(parents=True, exist_ok=True)
    for kind in ("stations", "parameters", "datainventory"):
        meteo.meta(kind, max_age_h=0)
        shutil.copy2(meteo.META_CACHE / f"ogd-smn_meta_{kind}.csv", snap)

    for abbr in abbrs:
        plan = meteo.plan_download(abbr, years)
        print(f"{abbr}: {len(plan.files)} file(s), {plan.total_bytes / 1e6:.1f} MB", flush=True)
        paths = meteo.download(plan, dest_dir=Path(a.out))
        for p in paths:
            df = meteo.load_path(p)
            na = df.isna().sum()
            gaps = ", ".join(f"{c} {n} h missing" for c, n in na.items() if n) or "complete"
            print(f"  {p.name}: {len(df)} h, last {df.index.max():%Y-%m-%d %H:%M}; {gaps}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
