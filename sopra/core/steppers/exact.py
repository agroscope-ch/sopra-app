"""Exact solution of one hour of the linear system (D5).

With constant coefficients over the hour, dz/dt = A z + b has the exact solution
    z(1) = exp(A) z(0) + (integral_0^1 exp(A s) ds) b.
Both terms come from one matrix exponential of the augmented system
    d/dt [z; 1] = M [z; 1],   M = [[A, b], [0, 0]].

Two ways to apply exp(M) to a vector:

expm            scipy.sparse.linalg.expm_multiply (Al-Mohy & Higham 2011), which never
                forms exp(M) itself. This is the reference solution of phase 04.
uniformization  the same exact solution written as a Poisson series. With
                Lambda >= max_i |M_ii| and P = I + M/Lambda,
                    exp(M) v = sum_n  e^{-Lambda} Lambda^n / n!  P^n v.
                When A is Metzler (all flows >= 0, every model except apo's negative
                fecundity weights), P >= 0, so every term is >= 0: the solution is
                positive and, the columns of P summing like those of I + A/Lambda,
                conservative by construction. Probabilistically: the number of
                transitions in the hour is Poisson(Lambda), and each transition
                follows the jump matrix P. It is the readable form of the exact
                solution (Jensen 1953; Stewart 1994, ch. 8).
"""

from __future__ import annotations

import math

import numpy as np
from scipy import sparse
from scipy.sparse.linalg import expm_multiply

from ..system import HourSystem


def _augmented(system: HourSystem) -> sparse.csr_array:
    n = system.A.shape[0]
    return sparse.block_array([[system.A, sparse.csr_array(system.b.reshape(n, 1))],
                               [None, sparse.csr_array((1, 1))]], format="csr")


def expm_step(system: HourSystem, z: np.ndarray, dt: float = 1.0) -> np.ndarray:
    return expm_multiply(_augmented(system) * dt, np.append(z, 1.0))[:len(z)]


def uniformization_step(system: HourSystem, z: np.ndarray, dt: float = 1.0, tol: float = 1e-16) -> np.ndarray:
    """The Poisson series above, applied to v = [z; 1] without forming M or P.

    The last row of M is 0, so the last component of P^n v stays 1 and
        P [z; 1] = [z + (dt/Lambda) (A z + b); 1].
    Lambda = max_i |dt A_ii| (the extra diagonal entry of M is 0).
    """
    rate = max(float(-system.A.diagonal().min()) * dt, 0.0)
    if rate == 0.0:                       # nothing moves: only the constant inflow b
        return z + dt * system.b
    A_scaled = system.A * (dt / rate)     # P = I + M/Lambda, acting on [z; 1]
    b_scaled = system.b * (dt / rate)
    weight = math.exp(-rate)              # Poisson(rate) probability of n transitions
    term = z
    out = weight * term
    n = 0
    while True:
        n += 1
        term = term + (A_scaled @ term + b_scaled)
        weight *= rate / n
        out += weight * term
        # Stop when the Poisson mass not yet summed is below tol. Past the mode
        # (n + 1 > rate) the terms decrease at least geometrically with ratio
        # q = rate/(n+1), so that mass is at most weight * q / (1 - q).
        q = rate / (n + 1)
        if (q < 1.0 and weight * q / (1.0 - q) <= tol) or weight == 0.0 or n > 10_000:
            break
    return out
