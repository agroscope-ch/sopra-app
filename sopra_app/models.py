"""Model registry: every SOPRA spec found is a model of the app.

Sources (a local spec overrides a packaged one with the same code):
  1. the specs of the vendored SOPRA core (sopra/models/*.yaml, refreshed by
     scripts/sync_core.py: a model added in the SOPRA repo appears after a sync);
  2. the app's own models/ folder (models/*.yaml); new rate, driver or source
     functions go in models/functions.py, imported here when present.

The meteorological inputs a model needs are read from its spec: stage and source
drivers that are raw inputs, plus the raw inputs read by its derived drivers
(found by probing each driver function with one input missing at a time).
"""

from __future__ import annotations

import importlib.util
import math
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

import pandas as pd
import yaml

from sopra.core import Model, load_spec
from sopra.core.registry import DRIVER_FUNCTIONS
from sopra.core.spec import ModelSpec

from .meteo import PARAMS

APP_DIR = Path(__file__).resolve().parents[1]
LOCAL_MODELS = APP_DIR / "models"
RAW_INPUTS = tuple(PARAMS)                  # T_air, radiation, T_soil


@dataclass
class ModelEntry:
    code: str
    name: str
    latin: str
    spec_path: Path
    spec: ModelSpec
    needed: set[str]                        # raw meteo inputs the model reads
    labels: dict[str, str] = field(default_factory=dict)
    cumulative: set[str] = field(default_factory=set)

    @property
    def title(self) -> str:
        return f"{self.name} ({self.latin})" if self.latin else self.name

    def label(self, output: str) -> str:
        return self.labels.get(output, output)

    def run(self, meteo_input: pd.DataFrame) -> pd.DataFrame:
        """Daily outputs (columns: day, *outputs) for a model input from meteo.to_model_input."""
        return Model(self.spec).run(meteo_input)


# ------------------------------------------------------------------ needed inputs
def _strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _strings(v)


def _probe(fn, params) -> set[str]:
    """Raw inputs a driver function reads: those whose absence (NaN or KeyError) changes it."""
    base = {"doy": 120, "hour": 12, "T_air": 15.0, "radiation": 400.0, "T_soil": 12.0}
    needed = set()
    for var in RAW_INPUTS:
        probe = dict(base, **{var: math.nan})
        try:
            v = fn(probe, **params)
        except (KeyError, TypeError, ValueError):
            needed.add(var)
            continue
        if isinstance(v, float) and math.isnan(v):
            needed.add(var)
    return needed


def needed_inputs(spec: ModelSpec) -> set[str]:
    used = set(_strings(spec.model_dump(exclude={"model", "quirks"})))
    needed = used & set(RAW_INPUTS)
    for name, ref in spec.drivers.items():
        if name in used:
            fn = DRIVER_FUNCTIONS.get(ref.fn)
            needed |= _probe(fn, ref.params) if fn else set(RAW_INPUTS)
    return needed


# ------------------------------------------------------------------ discovery
_functions_loaded = False


def _load_local_functions() -> None:
    """Import models/functions.py once (it registers functions with the SOPRA decorators)."""
    global _functions_loaded
    f = LOCAL_MODELS / "functions.py"
    if f.exists() and not _functions_loaded:
        _functions_loaded = True
        spec = importlib.util.spec_from_file_location("sopra_app_local_functions", f)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)


def _labels() -> dict[str, dict[str, str]]:
    f = LOCAL_MODELS / "labels.yaml"
    return (yaml.safe_load(f.read_text(encoding="utf-8")) or {}) if f.exists() else {}


def spec_paths() -> dict[str, Path]:
    paths = {}
    for res in resources.files("sopra.models").iterdir():
        if res.name.endswith(".yaml"):
            paths[res.name.removesuffix(".yaml")] = Path(str(res))
    for p in sorted(LOCAL_MODELS.glob("*.yaml")):
        if p.name != "labels.yaml":
            paths[p.stem] = p
    return paths


def discover() -> dict[str, ModelEntry]:
    _load_local_functions()
    labels = _labels()
    out = {}
    for _, path in sorted(spec_paths().items()):
        spec = load_spec(path)
        code = spec.model.code
        out[code] = ModelEntry(
            code=code, name=spec.model.name, latin=getattr(spec.model, "latin", "") or "",
            spec_path=path, spec=spec, needed=needed_inputs(spec),
            labels={**DEFAULT_LABELS, **labels.get(code, {})},
            cumulative={o.name for o in spec.outputs if o.kind == "cumulative_outflow"},
        )
    return dict(sorted(out.items(), key=lambda kv: kv[1].name))


# Readable names of the usual output columns; models/labels.yaml can add or override
# them per model ({code: {output: label}}).
DEFAULT_LABELS = {
    "pupae_w": "Pupae ♀", "pupae_m": "Pupae ♂", "pupae": "Pupae",
    "adults_w": "Adults ♀ (overwintered)", "adults_m": "Adults ♂ (overwintered)", "adults": "Adults",
    "eggs": "Eggs", "larvae": "Larvae", "diap": "Diapause (cumulative)",
    "eggs1": "Eggs, gen. 1", "larvae1": "Larvae, gen. 1", "pupae1": "Pupae, gen. 1", "adults1": "Adults, gen. 1",
    "eggs2": "Eggs, gen. 2", "larvae2": "Larvae, gen. 2", "adults2cum": "Adults, gen. 2 (cumulative)",
    "larvaehib_w": "Hibernating larvae ♀", "larvaehib_m": "Hibernating larvae ♂",
    "larvae0_w": "Larvae, spring ♀", "larvae0_m": "Larvae, spring ♂",
    "eggshib_w": "Winter eggs",
    "adults0": "Adults, overwintered", "egglay0": "Egg laying, overwintered (cumulative)",
    "egglay1": "Egg laying, gen. 1 (cumulative)", "larvemerg1": "Larval emergence, gen. 1 (cumulative)",
    "larvemerg2": "Larval emergence, gen. 2 (cumulative)",
    "larv1": "Larvae (fundatrices)", "larv2": "Larvae, gen. 2 (cumulative)",
}
