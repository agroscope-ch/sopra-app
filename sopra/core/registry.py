"""Registries of the functions a model spec refers to by name.

A spec never contains code. It names a function and gives its parameters:

    rate:      {fn: linear, params: {b1: 0.0042, b2: 0.0494}}
    fecundity: {fn: weibull_cdf, params: {c: 3.323e-4, p: 1.726131, x0: 20, L: 350}}
    drivers:   {T_trunk: {fn: trunk_temperature, params: {coef: 0.02279}}}

To add a new form (e.g. a Briere or Lactin rate), decorate a function:

    @rate_function("briere")
    def briere(x, drivers, a, T0, TL):
        ...

Signatures
----------
rate function    f(x, drivers, **params) -> development rate per hour (>= 0)
                 x is the value of the stage's driver (usually a temperature);
                 drivers holds every driver of the current hour (doy, hour, ...),
                 so a rate may also depend on e.g. the day of year.
driver function  f(inputs, **params) -> float
                 inputs holds the hourly inputs: T_air, radiation, T_soil, doy, hour.
fecundity kernel f(k, **params) -> weights w[0..k-1]
                 w[i] is the number of eggs laid per individual leaving
                 substage i+1 of a female delay (see weibull_cdf).
source function  f(**params) -> object with step(x, drivers) -> inflow for this hour
                 called once per season, so the object may keep state
                 (e.g. accumulated degree-days).
"""

from __future__ import annotations

import math
from typing import Callable

import numpy as np

RATE_FUNCTIONS: dict[str, Callable] = {}
DRIVER_FUNCTIONS: dict[str, Callable] = {}
FECUNDITY_KERNELS: dict[str, Callable] = {}
SOURCE_FUNCTIONS: dict[str, Callable] = {}


def _register(table: dict, kind: str):
    def decorator_factory(name: str):
        def decorator(fn):
            if name in table:
                raise ValueError(f"{kind} '{name}' is already registered")
            table[name] = fn
            return fn
        return decorator
    return decorator_factory


rate_function = _register(RATE_FUNCTIONS, "rate function")
driver_function = _register(DRIVER_FUNCTIONS, "driver function")
fecundity_kernel = _register(FECUNDITY_KERNELS, "fecundity kernel")
source_function = _register(SOURCE_FUNCTIONS, "source function")


def lookup(table: dict, name: str, kind: str) -> Callable:
    try:
        return table[name]
    except KeyError:
        raise KeyError(f"unknown {kind} '{name}'; registered: {sorted(table)}") from None


# --------------------------------------------------------------------------- rates


@rate_function("linear")
def linear(x, drivers, b1, b2):
    """Linear development rate above a threshold, per hour: max(b1*x - b2, 0) / 24.

    b1 and b2 are the slope and (negative) intercept of the daily rate.
    Pascal: ``rate`` in every model.
    """
    return max(b1 * x - b2, 0.0) / 24


@rate_function("linear_doy_slope")
def linear_doy_slope(x, drivers, s0, s1, floor, b2):
    """Linear rate whose slope depends on the day of year:
        b1 = 1 / max(s1*doy + s0, floor),  rate = max(b1*x - b2, 0) / 24.
    """
    b1 = 1.0 / max(((s1 * drivers["doy"]) + s0), floor)
    return max(b1 * x - b2, 0.0) / 24


# ------------------------------------------------------------------------- drivers


@driver_function("trunk_temperature")
def trunk_temperature(inputs, coef):
    """Bark temperature from air temperature and radiation.

    The canopy intercepts a growing share of the radiation as the leaves come out:
        LI    = 1 / (1 + exp(4 - 0.05 * (doy - 50)))
        T     = T_air + coef * max(radiation, 0) * (1 - LI)
    coef = 0.02279 gives the outer trunk temperature, 0.0146 the inner one.
    """
    light_interception = 1.0 / (1.0 + math.exp(4.0 - (0.05 * (inputs["doy"] - 50))))
    incident_radiation = max(inputs["radiation"], 0.0) * (1.0 - light_interception)
    return inputs["T_air"] + (coef * incident_radiation)


@driver_function("diurnal_bump")
def diurnal_bump(inputs, slope, intercept, factor):
    """Air temperature plus a triangular daily bump peaking at noon (Schaub):
        T_air + h/12 * (slope*doy + intercept) * factor        for hour h <= 12
        T_air + (24-h)/12 * (slope*doy + intercept) * factor   otherwise
    """
    h, doy = inputs["hour"], inputs["doy"]
    share = h / 12 if h <= 12 else (24 - h) / 12
    return inputs["T_air"] + share * ((slope * doy) + intercept) * factor


@driver_function("doy_ramp_complement")
def doy_ramp_complement(inputs, slope, intercept):
    """1 - clamp(slope*doy + intercept, 0, 1): the share NOT yet switched by a linear
    seasonal ramp (share of non-winged adults)."""
    p = max(0.0, min(slope * inputs["doy"] + intercept, 1.0))
    return 1.0 - p


# ----------------------------------------------------------------------- fecundity


@fecundity_kernel("weibull_cdf")
def weibull_cdf(k, c, p, x0, L):
    """Egg-laying weights from a Weibull CDF over physiological age.

    A female in substage i has physiological age (i-1)*L/k (L = lifespan, in the
    units of the rate's degree-days). The cumulative share of eggs laid by age x is
        G(x) = 1 - exp(-c * (x - x0)^p).
    A female leaving substage i (i = 2..k) lays G_{i+1} - G_i eggs, with
    G_i = G((i-1)*L/k) and G_{k+1} = 1; one leaving substage 1 lays G_2.
    The weights therefore sum to 1: a female that lives through all substages
    lays one egg-unit in total.
    """
    G = [None, None] + [1.0 - math.exp(-c * ((i - 1) * (L / k) - x0) ** p) for i in range(2, k + 1)]
    G.append(1.0)                          # G[k+1]
    w = np.empty(k)
    w[0] = G[2]                            # substage 1
    for i in range(2, k + 1):              # substages 2..k
        w[i - 1] = G[i + 1] - G[i]
    return w


@fecundity_kernel("weibull_density")
def weibull_density(k, a, b, offset=0):
    """Egg-laying weights from a Weibull density over the substage index.

    A female leaving substage i (i = 2..k) lays
        f(x) = a * b^-a * x^(a-1) * exp(-(x/b)^a),   x = i + offset
    eggs, and one leaving substage 1 lays 1 - sum of the others, so the weights sum
    to 1. Psylla uses offset 0 for the overwintering adults and -1 for the summer adults.
    """
    w = np.empty(k)
    total = 0.0
    for i in range(k, 1, -1):                 # same order as Pascal: k..2
        x = i + offset
        w[i - 1] = (a * (b ** -a)) * (x ** (a - 1)) * math.exp(-((x / b) ** a))
        total = total + w[i - 1]
    w[0] = 1 - total
    return w


# ------------------------------------------------------------------------- sources


@source_function("weibull_degree_days")
def weibull_degree_days(base, c, p):
    """Emergence following a Weibull CDF of degree-days accumulated from the first hour
    (overwintering adults). Each hour:
        dd += max(x - base, 0) / 24;  F = 1 - exp(-c * dd^p);  inflow = F - F_previous.
    """
    class _State:
        dd = 0.0
        F_prev = 0.0

        def step(self, x, drivers):
            self.dd = self.dd + ((x - base) / 24 if x > base else 0.0)
            F = 1 - math.exp(-c * (self.dd ** p))
            inflow = F - self.F_prev
            self.F_prev = F
            return inflow
    return _State()
