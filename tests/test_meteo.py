"""Offline tests of the MeteoSwiss -> model input conversion."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from sopra_app import meteo

FIX = Path(__file__).parent / "fixtures"
ALL = {"T_air", "radiation", "T_soil"}


def season(year, values=None):
    idx = pd.date_range(f"{year}-01-01 00:00", f"{year}-12-31 23:00", freq="h")
    df = pd.DataFrame({p: np.arange(len(idx), dtype=float) for p in meteo.PARAMS.values()}, index=idx)
    return df


def test_hour_convention():
    """Hour h of day d = OGD row stamped (h-1):00 UTC of day d."""
    inp, q = meteo.to_model_input(season(2021), 2021, ALL)
    assert len(inp) == 8760 and q.dropped == 0
    assert inp.iloc[0][["doy", "hour"]].tolist() == [1, 1]
    assert inp.iloc[23][["doy", "hour"]].tolist() == [1, 24]
    assert inp.iloc[24][["doy", "hour"]].tolist() == [2, 1]
    assert inp.iloc[-1][["doy", "hour"]].tolist() == [365, 24]


def test_short_gaps_interpolated_long_gaps_dropped():
    df = season(2021)
    df.iloc[100:103, 0] = np.nan          # 3 h  -> interpolated
    df.iloc[500:504, 0] = np.nan          # 4 h  -> dropped
    inp, q = meteo.to_model_input(df, 2021, ALL)
    assert q.interpolated == 3 and q.dropped == 4
    assert len(inp) == 8760 - 4
    assert inp.loc[inp.index[100], "T_air"] == pytest.approx(100.0)   # linear between 99 and 103


def test_unneeded_variables_do_not_matter():
    df = season(2021)
    df["tso005hs"] = np.nan                # e.g. Chur without soil temperature
    inp, q = meteo.to_model_input(df, 2021, {"T_air", "radiation"})
    assert len(inp) == 8760 and (inp["T_soil"] == 0).all()
    inp, q = meteo.to_model_input(df, 2021, ALL)
    assert len(inp) == 0


def test_needed_files():
    assert meteo.needed_files("BER", [2016]) == ["ogd-smn_ber_h_historical_2010-2019.csv"]
    y = meteo.current_year()
    files = meteo.needed_files("ber", [y])
    assert f"ogd-smn_ber_h_historical_{y - y % 10}-{y - y % 10 + 9}.csv" in files
    assert "ogd-smn_ber_h_recent.csv" in files and "ogd-smn_ber_h_now.csv" in files


def test_read_ogd_csv(tmp_path):
    f = tmp_path / "ogd-smn_xyz_h_now.csv"
    f.write_text("station_abbr;reference_timestamp;tre200h0;rre150h0;gre000h0\n"
                 "XYZ;01.01.2021 00:00;1.5;0;\nXYZ;01.01.2021 01:00;-;0;12\n", encoding="cp1252")
    df = meteo._read_ogd_csv(f)
    assert list(df.columns) == list(meteo.PARAMS.values())
    assert df.index[0] == pd.Timestamp("2021-01-01 00:00")
    assert df["tre200h0"].isna().tolist() == [False, True]
    assert df["tso005hs"].isna().all()       # absent column -> NaN


def test_golden_input_matches_sopra_builder():
    """The shipped BAS 2021 data gives exactly the .std file of SOPRA's test_kit/build_inputs.py
    (--source hourly), the reference input of the SOPRA project."""
    std = pd.read_csv(FIX / "metbas21.std", sep="\t", header=None, names=meteo.MODEL_COLUMNS)
    inp, q = meteo.to_model_input(meteo.load("BAS", 2021), 2021, ALL)
    assert q.dropped == 0
    pd.testing.assert_frame_equal(inp.reset_index(drop=True), std, check_dtype=False)
