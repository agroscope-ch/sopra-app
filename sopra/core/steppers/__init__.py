"""Steppers: ways to advance a model by one hour.

    legacy            the legacy scheme, stage by stage (legacy.py); the default.
                      = forward_euler:1 whenever every stage takes one sub-step per hour
    forward_euler:N   forward Euler on the coupled linear system, N sub-steps per hour
    expm              exact solution of the hour (matrix exponential); the reference
    uniformization    the same exact solution as a Poisson series; positive by construction
    backward_euler:N  backward Euler, N sub-steps per hour; positive for every N
    mprk22:N          modified Patankar-Runge-Kutta, second order; positive for every N
    bdf, radau        scipy solve_ivp over each hour; "bdf:1e-10" sets rtol (default 1e-8)

All but the legacy stepper work on the hourly linear system of sopra.core.system and
share the signature step(system, z) -> z_new.
"""

from __future__ import annotations

from functools import partial

LEGACY = "legacy"
NAMES = ("legacy", "forward_euler:N", "expm", "uniformization", "backward_euler:N", "mprk22:N",
         "bdf[:rtol]", "radau[:rtol]")


def linear_stepper(name: str):
    """The step function for a stepper name such as "expm" or "forward_euler:24"."""
    method, _, arg = name.partition(":")
    if method == "expm" and not arg:
        from .exact import expm_step
        return expm_step
    if method == "uniformization" and not arg:
        from .exact import uniformization_step
        return uniformization_step
    if method in ("forward_euler", "backward_euler", "mprk22") and arg.isdigit() and int(arg) > 0:
        from .coupled_euler import forward_euler_step
        from .implicit import backward_euler_step
        from .patankar import mprk22_step
        fn = {"forward_euler": forward_euler_step, "backward_euler": backward_euler_step,
              "mprk22": mprk22_step}[method]
        return partial(fn, n_sub=int(arg))
    if method in ("bdf", "radau"):
        from .implicit import ivp_step
        kwargs = {"rtol": float(arg)} if arg else {}
        return partial(ivp_step, method="BDF" if method == "bdf" else "Radau", **kwargs)
    raise ValueError(f"unknown stepper '{name}'; use one of {', '.join(NAMES)}")
