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

    The probe is shortened up to 1000 times while a row bends inside it. The slope of a shorter probe is accepted only
    between the two one-sided slopes of the first one, where the slope of each phase is: rounding larger than the
    change of a row also looks like a bend, and at a shorter length it can round that change to zero, which looks
    smooth. In that case, and when every length bends, the first difference is kept, as it always was.
    """
    first, size = None, np.asarray(size, dtype=float)
    for shorter in SHORTER:
        h = step/shorter
        up, down = np.array(point, dtype=float), np.array(point, dtype=float)
        up[index] += h
        down[index] -= h
        try:
            above, below = np.asarray(evaluate(up), dtype=float), np.asarray(evaluate(down), dtype=float)
        except (ArithmeticError, ValueError):
            if first is None:
                raise
            break
        slope = (above-below)/(2*h)
        if here is None or above.shape != np.shape(here):
            return slope
        value = np.asarray(here, dtype=float)
        smooth = not bends(value, above, below, size)
        if first is None:
            if smooth:
                return slope
            first, sides = slope, np.array([(above-value)/h, (value-below)/h])
            low, high, largest = sides.min(axis=0), sides.max(axis=0), np.abs(sides).max(axis=0)
        elif smooth:
            slack = .01*largest + 1e-13*(size+np.abs(value))/h
            return slope if np.all((slope >= low-slack) & (slope <= high+slack)) else first
    return first
