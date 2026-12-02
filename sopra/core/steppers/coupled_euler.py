"""Forward Euler on the coupled system (stepper `forward_euler:N`).

N equal sub-steps of h = 1/N hour, the same for every stage, all stages advanced
together:
    z <- z + h (A z + b)        N times.
`forward_euler:1` is exactly the legacy scheme (`legacy`, steppers/legacy.py)
whenever the legacy code takes one sub-step per hour in every stage (idt = 1), which is
almost always. Where the legacy code sub-cycles a fast stage (idt > 1), this stepper
does not: the step is the same for all stages. It is stable (and positive) only if
h * lambda_max <= 1 (D2, D4); Pulmi's pseudo-stages (lambda ~ 30 per hour) need N >= 30.
"""

from __future__ import annotations

import numpy as np

from ..system import HourSystem


def forward_euler_step(system: HourSystem, z: np.ndarray, n_sub: int, dt: float = 1.0) -> np.ndarray:
    h = dt / n_sub
    for _ in range(n_sub):
        z = z + h * (system.A @ z + system.b)
    return z
