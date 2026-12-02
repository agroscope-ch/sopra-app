"""Every model found by the registry loads, resolves its inputs and runs; the app pipeline
reproduces a SOPRA run on the reference input."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from sopra_app import meteo
from sopra_app.models import RAW_INPUTS, discover
from sopra_app.plots import model_figure

FIX = Path(__file__).parent / "fixtures"
MODELS = discover()


def test_registry_has_the_ten_models():
    assert {"aor", "apo", "asw", "awi", "cfl", "gfu", "kfw", "mbl", "psy", "pul"} <= set(MODELS)


def test_needed_inputs():
    assert MODELS["cfl"].needed == {"T_air", "T_soil"}
    assert MODELS["gfu"].needed == {"T_air", "radiation"}
    assert MODELS["psy"].needed == {"T_air"}


@pytest.fixture(scope="module")
def std():
    return pd.read_csv(FIX / "metbas21.std", sep="\t", header=None, names=meteo.MODEL_COLUMNS)


@pytest.mark.parametrize("code", sorted(MODELS))
def test_every_model_runs(code, std):
    e = MODELS[code]
    assert e.needed and e.needed <= set(RAW_INPUTS)
    daily = e.run(std)
    assert len(daily) == 365 and daily.columns[0] == "day"
    values = daily.drop(columns="day").to_numpy()
    assert np.isfinite(values).all() and (values >= -1e-9).all()
    fig = model_figure(e, [("Basel (BAS)", 2021, daily), ("again", 2021, daily)])
    assert len(fig.data) == 2 * (daily.shape[1] - 1)


@pytest.mark.parametrize("code", sorted(MODELS))
def test_app_pipeline_equals_reference_run(code, std):
    """Input built by the app from the shipped data (only the variables the model needs)
    gives the same outputs as the SOPRA reference input."""
    e = MODELS[code]
    inp, _ = meteo.to_model_input(meteo.load("BAS", 2021), 2021, e.needed)
    pd.testing.assert_frame_equal(e.run(inp), e.run(std))
