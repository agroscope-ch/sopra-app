"""Implicit integrators of the hourly linear system.

backward_euler:N   N steps of h = 1/N hour:  (I - hA) z_new = z + h b.
                   A is Metzler with non-positive column sums on the stage block
                   (every model but apo, whose fecundity weights can be negative),
                   so I - hA is an M-matrix and (I - hA)^{-1} >= 0: the scheme is
                   positive for every h, and conserves the mass balance exactly.
                   Flows only go to later stages and the accumulators come last, so
                   I - hA is lower triangular: one sparse triangular solve per step
                   (solve_lower below).
bdf, radau         scipy.integrate.solve_ivp over each hour with the exact (sparse)
                   Jacobian A. "bdf:1e-10" sets rtol (atol = rtol * 1e-3);
                   the default rtol is 1e-8.
"""

from __future__ import annotations

import numpy as np
from scipy import sparse
from scipy.integrate import solve_ivp
from scipy.sparse.linalg import splu

from ..system import HourSystem


def solve_lower(lhs: sparse.csc_array, rhs: np.ndarray) -> np.ndarray:
    """Solve lhs @ x = rhs for a sparse lower-triangular lhs with a dominant diagonal.

    SuperLU in the natural column order and without pivoting (diag_pivot_thresh=0)
    leaves a lower-triangular matrix as it is, so this is plain forward substitution;
    it has much less overhead than scipy's spsolve_triangular (about 90 against 360
    microseconds on these systems)."""
    return splu(lhs, permc_spec="NATURAL", diag_pivot_thresh=0.0).solve(rhs)


def backward_euler_step(system: HourSystem, z: np.ndarray, n_sub: int, dt: float = 1.0) -> np.ndarray:
    h = dt / n_sub
    lhs = sparse.csc_array(sparse.eye_array(len(z), format="csc") - h * system.A)
    for _ in range(n_sub):
        z = solve_lower(lhs, z + h * system.b)
    return z


def ivp_step(system: HourSystem, z: np.ndarray, method: str, rtol: float = 1e-8, dt: float = 1.0) -> np.ndarray:
    A, b = system.A, system.b
    sol = solve_ivp(lambda t, y: A @ y + b, (0.0, dt), z, method=method, jac=A,
                    rtol=rtol, atol=rtol * 1e-3)
    if not sol.success:
        raise RuntimeError(f"solve_ivp ({method}) failed: {sol.message}")
    return sol.y[:, -1]
