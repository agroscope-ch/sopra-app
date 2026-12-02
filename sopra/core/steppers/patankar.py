"""Modified Patankar-Runge-Kutta, second order (stepper `mprk22:N`).

Why this method
---------------
The SOPRA system is a production-destruction system: every entry of A moves mass
from one compartment to another (or to the sink). Patankar-type schemes are built
for such systems and are unconditionally positive and conservative (Burchard,
Deleersnijder & Meister 2003, Appl. Numer. Math. 47:1-30). The first-order member
(modified Patankar-Euler) reduces, for a LINEAR system, exactly to backward Euler,
so it is not a separate stepper. MPRK22 (Kopecz & Meister 2018, BIT Numer. Math.
58:691-728) is second order and still unconditionally positive and conservative,
which no classical second-order scheme is (trapezoidal rule, explicit RK2, BDF2).

The scheme for dz/dt = A z + b (alpha = 1), one step of size h
---------------------------------------------------------------
For a linear system each production term is p_ij = A_ij z_j, and the destruction
terms are the matching column entries, so the Patankar weights act on columns:
    stage 1 (= modified Patankar-Euler = backward Euler):
        (I - h A) y = z + h b
    stage 2:
        (I - h/2 A D) z_new = z + h b,    D = diag((z_j + y_j) / y_j)
where D_jj = 0 if y_j = 0 (then z_j = 0 too: nothing leaves an empty compartment).
The source b is a pure production term (it has no donor), so it is added explicitly.
A is lower triangular (see implicit.py), so both stages are triangular solves.
Positivity holds while A is Metzler (all models but apo, negative fecundity).
"""

from __future__ import annotations

import numpy as np
from scipy import sparse

from ..system import HourSystem
from .implicit import solve_lower


def mprk22_step(system: HourSystem, z: np.ndarray, n_sub: int, dt: float = 1.0) -> np.ndarray:
    h = dt / n_sub
    A = sparse.csc_array(system.A)
    eye = sparse.eye_array(len(z), format="csc")
    stage1 = sparse.csc_array(eye - h * A)
    for _ in range(n_sub):
        rhs = z + h * system.b
        y = solve_lower(stage1, rhs)
        d = np.divide(z + y, y, out=np.zeros_like(y), where=y != 0.0)
        AD = A.copy()                                   # A @ diag(d): column j scaled by d_j
        AD.data *= np.repeat(d, np.diff(AD.indptr))
        z = solve_lower(sparse.csc_array(eye - (h / 2) * AD), rhs)
    return z
