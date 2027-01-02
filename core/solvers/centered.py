"""Centered difference that does not mix the slopes of two phase sets.

A probe may cross a phase boundary of a package closure. The total condenser of a column keeps its liquid 0.1 K below
the boiling point, so a probe of its enthalpy of 1e-6 times a large declared scale boils it, and the centered
difference then averages the slope of the liquid with that of the boiling mixture. The regularity test of `nonlinear`
compares the Jacobian with the residual and may then reject a regular root (found on 1 January 2027: a certified column
of three stages was refused, and others passed by chance).

Only the verdicts on a root read the slope of its own phase (`centered`). The Newton search keeps the average
(`averaged`): an iterate that stops beside the boundary crosses it with the average, and stays there with the slope of
one side (three range ends of the flash drum stopped converging when the search also read `centered`).

Limit: where two phases give slopes of opposite sign there are two roots, one on each side of the boundary. Each is regular
in its own phase, so one of them is accepted as a local root, and the search seldom finds the other when it is very near.
"""
import numpy as np

SHORTER = (1, 10, 100, 1000)


def bends(here, above, below, size):
    """Whether a row changes slope between the two probes: its two one-sided differences disagree by more than one per
    cent of the larger one, and by more than rounding (1e-13 of `size`, the scale of each row, and of the value)."""
    change = np.maximum(np.abs(above-here), np.abs(here-below))
    return bool(np.any(np.abs(above-2*here+below) > .01*change + 1e-13*(size+np.abs(here))))


def averaged(evaluate, point, index, step):
    """The central difference with the given probe, whatever it crosses."""
    up, down = np.array(point, dtype=float), np.array(point, dtype=float)
    up[index] += step
    down[index] -= step
    return (np.asarray(evaluate(up))-np.asarray(evaluate(down)))/(2*step)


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
