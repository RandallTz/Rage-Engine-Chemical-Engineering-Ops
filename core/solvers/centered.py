"""Centered difference that does not mix the slopes of two phase sets.

A probe may cross a phase boundary of a package closure. The total condenser of a column keeps its liquid 0.1 K below
the boiling point, so a probe of its enthalpy of 1e-6 times a large declared scale boils it, and the centered
difference then averages the slope of the liquid with that of the boiling mixture. Newton still reaches the root with
such a Jacobian, because the root is where the residual is zero, but the regularity test of `nonlinear` compares the
Jacobian with the residual and may reject a regular root (found on 1 January 2027: a certified column of three stages
was refused, and others passed by chance).
"""
import numpy as np

SHORTER = (1, 10, 100, 1000)


def bends(here, above, below, size):
    """Whether a row changes slope between the two probes: its two one-sided differences disagree by more than one per
    cent of the larger one, and by more than rounding (1e-13 of `size`, the scale of each row, and of the value)."""
    change = np.maximum(np.abs(above-here), np.abs(here-below))
    return bool(np.any(np.abs(above-2*here+below) > .01*change + 1e-13*(size+np.abs(here))))


def centered(evaluate, point, index, step, here, size=0.):
    """d evaluate / d point[index] at `point`, where `here` is its value.

    The probe is shortened up to 1000 times while a row bends inside it. If it always does, the point is at the
    boundary itself, or the rounding is above the change, and the first difference is kept, as it always was.
    """
    first, size = None, np.asarray(size, dtype=float)
    for shorter in SHORTER:
        up, down = np.array(point, dtype=float), np.array(point, dtype=float)
        up[index] += step/shorter
        down[index] -= step/shorter
        try:
            above, below = np.asarray(evaluate(up), dtype=float), np.asarray(evaluate(down), dtype=float)
        except (ArithmeticError, ValueError):
            if first is None:
                raise
            break
        slope = (above-below)/(2*step/shorter)
        if here is None or above.shape != np.shape(here) or not bends(np.asarray(here, dtype=float), above, below, size):
            return slope
        first = slope if first is None else first
    return first
