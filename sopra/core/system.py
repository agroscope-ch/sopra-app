"""The hourly linear system of a model spec: dz/dt = A_h z + b_h (phase 04).

Within one hour the drivers are constant (hourly means), so every development rate
is constant and the spec defines a linear system with constant coefficients. Over
a season the coefficients are piecewise constant in time.

State z = [x, y]:
  x   every substage of every stage, on the model's Layout (quantity form, D1):
      x_i is the number of individuals in substage i.
  y   accumulators. Each one integrates a flux over the current hour and is reset
      to 0 at the start of the hour, so that at the end of the hour it holds what the
      legacy stepper returns for that hour (Model.step_hour):
        "<stage>"        outflow of the stage           lambda * x_k
        "<stage>.eggs"   eggs laid in the stage         sum_i w_i * lambda * x_i
        "<stage>[i:j]"   outflow of substage j (tap)    lambda * x_j
        "_external"      inflow from sources            b
        "_routed"        inflow from other stages
      The last two make the mass balance checkable:
        sum(x_end) - sum(x_start) = _external + _routed - sum of all stage outflows.

For a stage of k substages and development rate r (per hour), lambda = k * r:
    dx_1/dt = inflow - lambda x_1
    dx_i/dt = lambda x_{i-1} - lambda x_i            i = 2..k
The inflow of a stage is the sum, over the flows that target it, of
    coefficient * (outflow or egg flux of the source stage) + external inflow,
where the coefficient is the flow's fraction (1 for `copy`), times the hourly value
of its `scale_by` driver, or 0 when its `when` condition fails or its gate is closed
(the amount then leaves the model).

Flow targets always come later in the stage list (spec validation), so the x block
of A is lower triangular: its eigenvalues are the diagonal entries -lambda_s (D4).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import sparse


@dataclass
class HourSystem:
    """dz/dt = A z + b for one hour."""
    A: sparse.csr_array
    b: np.ndarray
    lam: dict[str, float]          # lambda = k * rate of each stage, per hour


class LinearSystem:
    """Assembles the hourly system of a Model (see the module docstring)."""

    def __init__(self, model):
        self.model = model
        self.layout = model.layout
        self.n_x = model.layout.size
        keys = [s.name for s in model.stages]
        keys += [f"{s.name}.eggs" for s in model.stages if s.fecundity is not None]
        for s in model.stages:
            keys += model._tap_keys.get(s.name, [])
        self.output_keys = list(keys)                       # what step_hour returns
        keys += ["_external", "_routed"]
        self.acc = {key: self.n_x + i for i, key in enumerate(keys)}
        self.n = self.n_x + len(keys)
        self.gated_sources = sorted({f.source for f in model.spec.flows if f.gate is not None})
        # The fixed part of each stage's entries in A, per unit of lambda (built once;
        # assemble() only scales it by the hour's lambda and adds the flow entries).
        self._pattern = {s.name: self._stage_pattern(s) for s in model.stages}

    # ------------------------------------------------------------------ helpers

    def first_substage(self, stage: str) -> int:
        return self.layout.slices[stage].start

    def targets(self, source: str, drivers: dict, open_gates: set) -> list[tuple[str, float]]:
        """(target stage, coefficient) for the amount leaving `source` this hour.
        Mirrors Model._route, without the amount (the system is linear in it)."""
        out = []
        for f in self.model._flows.get(source, ()):
            if f.when is not None and not f.when.holds(drivers["doy"]):
                continue
            if f.gate == "first_positive" and source not in open_gates:
                continue
            scale = 1.0 if f.scale_by is None else drivers[f.scale_by]
            fractions = [1.0] * len(f.to) if f.mode == "copy" else f.fractions
            out += [(t, scale * frac) for t, frac in zip(f.to, fractions)]
        return out

    # ----------------------------------------------------------------- assembly

    def _stage_pattern(self, s) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(rows, cols, coefficient per unit lambda) of the entries of stage s that do
        not depend on the hour: leaving each substage, entering the next one, the
        stage outflow, the substage taps and the eggs laid."""
        k = self.model.k[s.name]
        first = self.first_substage(s.name)
        idx = np.arange(first, first + k)
        last = first + k - 1
        rows = [idx, idx[1:], [self.acc[s.name]]]
        cols = [idx, idx[:-1], [last]]
        coef = [np.full(k, -1.0), np.ones(k - 1), [1.0]]       # -lambda, +lambda, outflow
        for key, j in zip(self.model._tap_keys.get(s.name, ()), self.model._taps.get(s.name, ())):
            rows.append([self.acc[key]]); cols.append([first + j]); coef.append([1.0])  # tap j+1
        if s.fecundity is not None:
            rows.append(np.full(k, self.acc[f"{s.name}.eggs"])); cols.append(idx)
            coef.append(self.model._egg_weights[s.name])                                # eggs laid
        return (np.concatenate(rows).astype(int), np.concatenate(cols).astype(int),
                np.concatenate(coef).astype(float))

    def assemble(self, drivers: dict, external: dict[str, float], open_gates: set) -> HourSystem:
        """A_h and b_h for one hour. `drivers` holds every driver of the hour
        (Model.hour_drivers); `external` the amount entering each stage from sources
        during the hour (spread evenly over the hour: b = amount per hour)."""
        rows, cols, vals = [], [], []
        lam = {}
        routed = self.acc["_routed"]
        for s in self.model.stages:
            k = self.model.k[s.name]
            lam[s.name] = l = k * self.model.stage_rate(s.name, drivers)
            if l == 0.0:
                continue
            r, c, w = self._pattern[s.name]
            rows.append(r); cols.append(c); vals.append(w * l)
            first = self.first_substage(s.name)
            last = first + k - 1
            for t, coef in self.targets(s.name, drivers, open_gates):   # stage outflow routed on
                rows.append([self.first_substage(t), routed]); cols.append([last, last])
                vals.append([coef * l, coef * l])
            if s.fecundity is not None:
                egg_flux = self.model._egg_weights[s.name] * l
                idx = np.arange(first, first + k)
                for t, coef in self.targets(f"{s.name}.eggs", drivers, open_gates):   # eggs routed on
                    rows.append(np.full(k, self.first_substage(t))); cols.append(idx)
                    vals.append(coef * egg_flux)
                    rows.append(np.full(k, routed)); cols.append(idx)
                    vals.append(coef * egg_flux)

        b = np.zeros(self.n)
        for stage, amount in external.items():
            b[self.first_substage(stage)] += amount
            b[self.acc["_external"]] += amount

        if rows:
            A = sparse.csr_array((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
                                 shape=(self.n, self.n))
        else:
            A = sparse.csr_array((self.n, self.n))
        return HourSystem(A, b, lam)

    # ---------------------------------------------------------------- read-outs

    def initial_state(self, initial: dict[str, float]) -> np.ndarray:
        """z(0): the initial cohort sits in substage 1 of its stages (a Dirac, D4)."""
        z = np.zeros(self.n)
        for stage, amount in initial.items():
            z[self.first_substage(stage)] += amount
        return z

    def reset_accumulators(self, z: np.ndarray) -> None:
        z[self.n_x:] = 0.0

    def outflows(self, z: np.ndarray) -> dict[str, float]:
        """The hour's outflows, keyed like Model.step_hour's result."""
        return {key: float(z[self.acc[key]]) for key in self.output_keys}

    def balance_error(self, z_start: np.ndarray, z_end: np.ndarray) -> float:
        """Mass balance residual over one hour (0 up to rounding for an exact integrator)."""
        change = z_end[:self.n_x].sum() - z_start[:self.n_x].sum()
        gained = z_end[self.acc["_external"]] + z_end[self.acc["_routed"]]
        lost = sum(z_end[self.acc[s.name]] for s in self.model.stages)
        return float(change - (gained - lost))
