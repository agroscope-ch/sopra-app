"""The legacy SOPRA scheme (stepper `legacy`, the default).

It reproduces the delay loop that every Pascal model repeats for every stage
in the quantity form (numerics-doubts D1): Q[i] is the
number of individuals in substage i, and the inflow is the number of individuals
entering during the hour. (Phase 03 called this module pascal_euler.)

What it integrates (phase 04)
-----------------------------
With lambda = k*rate held constant over the hour, each sub-step below is one
forward-Euler step, of size h = 1/idt hours, of the stage's own equations
dQ_1/dt = inflow - lambda Q_1, dQ_i/dt = lambda (Q_{i-1} - Q_i); then a = lambda*h.
Model.step_hour steps the stages one after another, in spec order, and routes each
stage's hourly outflow to its targets in the same hour.
- If idt = 1 for every stage (in practice almost always: a = lambda < 1/2), the
  outflow routed downstream is a*Q_k at the start of the hour, and the whole hour
  is exactly ONE forward-Euler step of h = 1 hour on the coupled system
  dz/dt = A z + b (sopra.core.system): identical to stepper `forward_euler:1`.
- If some stage has idt > 1 (fast stages only, e.g. Pulmi's JUMP OVER pseudo-stages),
  the scheme is a multirate forward Euler: each stage uses its own step, and its
  outflow summed over its sub-steps reaches the next stage as one pulse at that
  stage's first sub-step. Still explicit and first order, but no longer plain
  forward Euler.
Seen as a discrete-time model, one hourly step moves each individual on with
probability a: stage durations are sums of k geometric sojourns, with the exact mean
k/lambda but variance k(1-a)/lambda^2 instead of the Erlang k/lambda^2, so the
legacy model behaves like the ODE with k_eff = k/(1-a) (numerics-doubts D3).

For one hour of length dt (= 1, rates are per hour) and a rate r > 0:
    delk = (1/r) / k              mean time spent in one substage, in hours
    idt  = trunc(1 + 2*dt/delk)   number of sub-steps in the hour
    a    = (dt/delk) / idt        share of a substage that moves on per sub-step (< 1/2)
and, for each sub-step:
    out   += a*Q[k]                          individuals leaving the stage
    Q[i]   = Q[i] + a*Q[i-1] - a*Q[i]         i = k..2 (uses start-of-sub-step values)
    Q[1]   = Q[1] + inflow - a*Q[1]           whole hour's inflow on the first sub-step only
The inflow enters after the sub-step's flows are computed, so it does not move
during that sub-step; in particular the initial cohort, injected during the first
hour, is in substage 1 at the end of hour 1 (Model._hours_linear uses the same
convention).
These expressions are evaluated in the same order as in Pascal and in the R ports,
so that idt (a step function of the rate) is computed identically.

Differences from Pascal, both below the printed precision:
- double instead of single precision;
- a zero rate freezes the stage exactly (Pascal sets delk = 3.4e87/k, which still
  moves about 1e-37 per hour; numerics-doubts D6.2).
"""

from __future__ import annotations

import math
from typing import NamedTuple

import numpy as np

DT = 1.0  # one hour; the rate functions return rates per hour


def substeps(rate: float, k: int, dt: float = DT) -> tuple[int, float]:
    """(idt, a) for one hour, exactly as computed in Pascal."""
    if rate <= 0.0:
        return 1, 0.0
    delk = (1.0 / rate) / k
    idt = math.trunc(1.0 + (2.0 * (dt / delk)))
    a = (dt / delk) / idt
    return idt, a


class StepResult(NamedTuple):
    outflow: float          # individuals that left the stage during the hour
    eggs: float             # eggs laid (adult female stages with a fecundity kernel)
    taps: tuple             # individuals that left each tapped substage


def step_delay(Q: np.ndarray, rate: float, inflow: float,
               egg_weights: np.ndarray | None = None, dt: float = DT,
               taps: tuple[int, ...] = ()) -> StepResult:
    """Advance one delay by one hour, in place.

    Q            substage contents, Q[0] = substage 1 (modified in place)
    rate         development rate per hour
    inflow       individuals entering during the hour
    egg_weights  fecundity kernel (adult female stages only): an individual leaving
                 substage i lays egg_weights[i] eggs (see registry.weibull_cdf)
    taps         0-based substages whose outflow is also reported (e.g. Psylla's
                 egg hatching = outflow of substage 21 of the juvenile delay)
    """
    k = len(Q)
    idt, a = substeps(rate, k, dt)
    outflow = 0.0
    eggs = 0.0
    tapped = [0.0] * len(taps)
    for delloop in range(idt):
        flow = a * Q                       # what leaves each substage in this sub-step
        outflow = outflow + flow[k - 1]
        for n, i in enumerate(taps):
            tapped[n] = tapped[n] + flow[i]
        if egg_weights is not None:
            # Same summation order as Pascal: substages k..2, then substage 1.
            for i in range(k - 1, 0, -1):
                eggs = eggs + (egg_weights[i] * flow[i])
        Q[1:] = (Q[1:] + flow[:-1]) - flow[1:]
        fi = inflow if delloop == 0 else 0.0
        Q[0] = (Q[0] + fi) - flow[0]
        if egg_weights is not None:
            eggs = eggs + (egg_weights[0] * flow[0])
    return StepResult(outflow, eggs, tuple(tapped))
