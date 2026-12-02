"""Run a model spec over a season of hourly weather.

    from sopra.core import Model
    m = Model.from_spec("gfu")                 # packaged spec, or a path to a YAML file
    daily = m.run(read_std("metbas16.std"))    # one row per day: day, <output columns>

Each hour:
  1. derived drivers (e.g. trunk temperature) are computed from the inputs;
     sources (e.g. Psylla's emergence of overwintering adults) add their inflow;
  2. every stage gets its development rate;
  3. stages are stepped once each, in spec order; the outflow of a stage (and the
     eggs laid in an adult stage) is routed immediately, so it enters the target
     stages in the same hour, as in the Pascal code;
  4. cumulative outputs add the outflows of their stages;
  5. after hour 24, one output row is written for the day (Pascal: ``hour > 23``).
Days without an hour-24 row produce no output; repeated input hours are processed
again, as in Pascal.
"""

from __future__ import annotations

from collections import defaultdict
from importlib import resources
from pathlib import Path

import numpy as np
import pandas as pd

from .registry import (DRIVER_FUNCTIONS, FECUNDITY_KERNELS, RATE_FUNCTIONS, SOURCE_FUNCTIONS, lookup)
from .spec import TERM_RE, ModelSpec, load_spec
from .state import Layout
from .steppers import LEGACY, linear_stepper
from .steppers.legacy import step_delay

# Columns of the legacy .std input (sopra.legacy.meteo.STD_COLUMNS) -> driver names.
STD_TO_INPUTS = {"Tagnr": "doy", "Stunde": "hour", "Tmit": "T_air",
                 "Strahlung": "radiation", "Tbod_5cm": "T_soil"}


def packaged_spec(code: str) -> Path:
    return Path(str(resources.files("sopra.models").joinpath(f"{code}.yaml")))


class Model:
    def __init__(self, spec: ModelSpec):
        self.spec = spec
        self.layout = Layout.from_spec(spec)
        self.stages = spec.stages
        self.k = {s.name: spec.k_of(s) for s in spec.stages}
        # resolved functions and parameters, looked up once
        self._drivers = [(name, lookup(DRIVER_FUNCTIONS, ref.fn, "driver function"), ref.params)
                         for name, ref in spec.drivers.items()]
        self._rates = {}
        for s in spec.stages:
            ref = spec.rate_of(s)
            self._rates[s.name] = (lookup(RATE_FUNCTIONS, ref.fn, "rate function"), ref.params, s.driver)
        self._egg_weights = {
            s.name: lookup(FECUNDITY_KERNELS, s.fecundity.fn, "fecundity kernel")(self.k[s.name], **s.fecundity.params)
            for s in spec.stages if s.fecundity is not None}
        self._flows = defaultdict(list)          # source -> flows
        for f in spec.flows:
            self._flows[f.source].append(f)
        # Output terms: parsed once. Substage ranges need the stepper to "tap" the
        # outflow of their last substage (for cumulative outputs).
        self._terms = {}                         # output name -> [(kind, stage, i, j, key, weight, when)]
        self._taps = defaultdict(list)           # stage -> [0-based substage]
        self._tap_keys = defaultdict(list)       # stage -> ["stage[i:j]" for each tap]
        for o in spec.outputs:
            parsed = []
            for term, weight, when in o.term_list():
                m = TERM_RE.match(term)
                stage = m["stage"]
                if m["eggs"]:
                    parsed.append(("eggs", stage, None, None, f"{stage}.eggs", weight, when))
                elif m["i"]:
                    i, j = int(m["i"]), int(m["j"])
                    key = f"{stage}[{i}:{j}]"
                    if o.kind == "cumulative_outflow" and key not in self._tap_keys[stage]:
                        self._taps[stage].append(j - 1)
                        self._tap_keys[stage].append(key)
                    parsed.append(("range", stage, i, j, f"{stage}[{i}:{j}]", weight, when))
                else:
                    parsed.append(("stage", stage, None, None, stage, weight, when))
            self._terms[o.name] = parsed

    @classmethod
    def from_spec(cls, spec: str | Path | ModelSpec) -> "Model":
        if isinstance(spec, ModelSpec):
            return cls(spec)
        p = Path(spec)
        if not p.suffix:                         # a model code such as "gfu"
            p = packaged_spec(str(spec))
        return cls(load_spec(p))

    @property
    def output_names(self) -> list[str]:
        return [o.name for o in self.spec.outputs]

    # ------------------------------------------------------------------ one hour

    def _route(self, source: str, amount: float, drivers: dict, inflow: dict, open_gates: set) -> None:
        """Send an outflow (or eggs) to the target stages. Unrouted amounts leave the model."""
        if amount == 0.0:
            return
        for f in self._flows.get(source, ()):
            if f.when is not None and not f.when.holds(drivers["doy"]):
                continue
            if f.gate == "first_positive" and source not in open_gates:
                if amount <= 0.0:
                    continue            # discarded, as Pascal skips the gated stage
                open_gates.add(source)
            routed = amount if f.scale_by is None else drivers[f.scale_by] * amount
            if f.mode == "copy":
                for t in f.to:
                    inflow[t] += routed
            else:
                for t, frac in zip(f.to, f.fractions):
                    inflow[t] += routed * frac if frac != 1.0 else routed

    def new_sources(self) -> list:
        """Fresh (stateful) source objects for one season."""
        return [(src, lookup(SOURCE_FUNCTIONS, src.fn, "source function")(**src.params))
                for src in self.spec.sources]

    def hour_drivers(self, inputs: dict) -> dict:
        """The hourly inputs plus the derived drivers (e.g. trunk temperature)."""
        drivers = dict(inputs)
        for name, fn, params in self._drivers:
            drivers[name] = fn(inputs, **params)
        return drivers

    def stage_rate(self, stage: str, drivers: dict) -> float:
        """Development rate of a stage for this hour, per hour."""
        fn, params, driver = self._rates[stage]
        return fn(drivers[driver], drivers, **params)

    def step_hour(self, x: np.ndarray, inputs: dict, inflow: dict, sources=(),
                  open_gates: set | None = None) -> dict[str, float]:
        """Advance the state x by one hour. ``inflow`` holds external inflows (initial cohort);
        ``sources`` and ``open_gates`` carry the season's state (see run()).

        Returns what left each stage during the hour, keyed like output terms:
        "stage" (outflow), "stage.eggs" (eggs laid), "stage[i:j]" (outflow of substage j).
        """
        open_gates = set() if open_gates is None else open_gates
        drivers = self.hour_drivers(inputs)
        inflow = defaultdict(float, inflow)
        for src, state in sources:
            inflow[src.to] += state.step(drivers[src.driver], drivers)
        outflows = {}
        for s in self.stages:
            rate = self.stage_rate(s.name, drivers)
            taps = tuple(self._taps.get(s.name, ()))
            res = step_delay(self.layout.view(x, s.name), rate, inflow[s.name],
                             self._egg_weights.get(s.name), taps=taps)
            outflows[s.name] = res.outflow
            self._route(s.name, res.outflow, drivers, inflow, open_gates)
            if s.fecundity is not None:
                outflows[f"{s.name}.eggs"] = res.eggs
                self._route(f"{s.name}.eggs", res.eggs, drivers, inflow, open_gates)
            for key, value in zip(self._tap_keys.get(s.name, ()), res.taps):
                outflows[key] = value
        return outflows

    # ------------------------------------------------------------------- season

    def run(self, meteo: pd.DataFrame, stepper: str = LEGACY, dt_hours: float = 1.0) -> pd.DataFrame:
        """Run a season. ``meteo`` has the .std columns (Tagnr, Stunde, ...) or the input names.

        ``stepper`` is "legacy" (default, reproduces the legacy code),
        or a stepper of the hourly linear system: "expm", "forward_euler:N" (see
        sopra.core.steppers).
        ``dt_hours`` is the time step of the meteo rows: 1 (hourly, default) or a
        fraction of an hour such as 1/6 (10-minute data; linear steppers only).
        """
        hours = self.hours(meteo, stepper, dt_hours)
        cumulative = {o.name: 0.0 for o in self.spec.outputs if o.kind == "cumulative_outflow"}
        rows = []
        for inputs, x, outflows, *_ in hours:
            doy = inputs["doy"]
            for o in self.spec.outputs:
                if o.kind == "cumulative_outflow" and (o.when is None or o.when.holds(doy)):
                    for _, _, _, _, key, w, when in self._terms[o.name]:
                        if when is None or when.holds(doy):
                            value = outflows[key]
                            cumulative[o.name] = cumulative[o.name] + (value if w == 1.0 else w * value)
            if inputs["hour"] > 23:
                rows.append(self._daily_row(x, inputs["doy"], cumulative))
        return pd.DataFrame(rows, columns=["day", *self.output_names])

    def hours(self, meteo: pd.DataFrame, stepper: str = LEGACY, dt_hours: float = 1.0):
        """Iterate over the hours of a season: (inputs, state, outflows[, (system, z_start, z_end)])."""
        df = meteo.rename(columns=STD_TO_INPUTS)
        records = (rec._asdict() for rec in
                   df[["doy", "hour", "T_air", "radiation", "T_soil"]].itertuples(index=False))
        if stepper == LEGACY:
            if dt_hours != 1.0:
                raise ValueError("the legacy stepper works on hourly data only (dt_hours = 1)")
            return self._hours_legacy(records)
        return self._hours_linear(records, stepper, dt_hours)

    def _hours_legacy(self, records):
        """(inputs, state, outflows) for each hour, with the legacy stepper."""
        x = self.layout.zeros()
        sources = self.new_sources()
        open_gates = set()
        for n, inputs in enumerate(records):
            outflows = self.step_hour(x, inputs, self.spec.initial if n == 0 else {}, sources, open_gates)
            yield inputs, x, outflows

    def _hours_linear(self, records, stepper: str, dt_hours: float = 1.0):
        """(inputs, state, outflows, (system, z_start, z_end)) for each hour, stepping the
        hourly linear system. The last element (full state with accumulators) serves the
        phase 04 studies (sopra.numerics); run() ignores it.

        The initial cohort enters at the end of the first hour, without moving during
        it, as in the legacy code (steppers/legacy.py); the Dirac initial condition
        therefore sits at t0 = 1 h, a pure shift of the time origin. A gated flow
        (gate: first_positive) opens in the first hour whose amount is positive, and
        that hour's amount already passes (as in the legacy code): the hour is
        stepped with the gate closed and, if the amount is positive, stepped again
        with the gate open.

        Sub-hourly data (dt_hours < 1, e.g. 1/6 for 10-minute rows): the rows of one
        (doy, hour) are stepped one after the other with step dt_hours, each with its
        own drivers, and the hour is reported once, at its end; the accumulators span
        the whole hour, so the outputs keep their hourly meaning. Sources still step
        once per hour, on the hour's mean inputs, and their amount is spread evenly
        over the hour. The gate is checked after every sub-step.
        """
        from .system import LinearSystem
        step = linear_stepper(stepper)
        system = LinearSystem(self)
        sources = self.new_sources()
        open_gates = set()
        z = np.zeros(system.n)
        for n, rows in enumerate(_group_hours(records, dt_hours)):
            hour_inputs = rows[0] if len(rows) == 1 else _mean_inputs(rows)
            drivers = self.hour_drivers(hour_inputs)
            external = defaultdict(float)
            for src, state in sources:
                external[src.to] += state.step(drivers[src.driver], drivers)
            system.reset_accumulators(z)
            z_start = z
            for inputs in rows:
                if len(rows) > 1:
                    drivers = self.hour_drivers(inputs)
                hour = system.assemble(drivers, external, open_gates)
                z_new = step(hour, z, dt=dt_hours)
                closed = [s for s in system.gated_sources if s not in open_gates]
                opened = [s for s in closed if z_new[system.acc[s]] > 0.0]
                if opened:
                    open_gates.update(opened)
                    z_new = step(system.assemble(drivers, external, open_gates), z, dt=dt_hours)
                z = z_new
            if n == 0:
                z += system.initial_state(self.spec.initial)
            yield rows[-1], z[:system.n_x], system.outflows(z), (system, z_start, z)

    def _daily_row(self, x: np.ndarray, doy: float, cumulative: dict) -> list:
        totals = self.layout.totals(x)
        row = [int(doy)]
        for o in self.spec.outputs:
            if o.kind == "cumulative_outflow":
                row.append(cumulative[o.name])
                continue
            value = 0.0
            for kind, stage, i, j, _, w, _ in self._terms[o.name]:
                if kind == "range":   # summed left to right, like Pascal's sumvec(j, ...)
                    part = sum(self.layout.view(x, stage)[i - 1:j].tolist())
                else:
                    part = totals[stage]
                value = value + (part if w == 1.0 else w * part)
            row.append(value)
        return row


def to_tidy(daily: pd.DataFrame, model: str, station: str, year: int) -> pd.DataFrame:
    """Daily wide output -> tidy (model, station, year, day, variable, value), as sopra.legacy uses."""
    tidy = daily.melt(id_vars="day", var_name="variable", value_name="value")
    tidy.insert(0, "model", model)
    tidy.insert(1, "station", station)
    tidy.insert(2, "year", int(year))
    return tidy[["model", "station", "year", "day", "variable", "value"]]


def _group_hours(records, dt_hours: float):
    """The meteo rows hour by hour: one row per hour for hourly data (duplicated hours
    stay separate, as in the legacy code), or the consecutive rows sharing (doy, hour)
    for sub-hourly data."""
    if dt_hours == 1.0:
        for r in records:
            yield [r]
        return
    per_hour = round(1.0 / dt_hours)
    group = []
    for r in records:
        if group and (r["doy"], r["hour"]) != (group[0]["doy"], group[0]["hour"]):
            yield group
            group = []
        group.append(r)
        if len(group) > per_hour:
            raise ValueError(f"more than {per_hour} rows for day {r['doy']} hour {r['hour']}")
    if group:
        yield group


def _mean_inputs(rows: list[dict]) -> dict:
    """The hour's mean of the raw inputs (doy and hour kept)."""
    out = dict(rows[0])
    for key in ("T_air", "radiation", "T_soil"):
        out[key] = sum(r[key] for r in rows) / len(rows)
    return out
