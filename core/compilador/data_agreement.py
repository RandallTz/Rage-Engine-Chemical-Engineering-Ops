"""Whether bound data satisfy a recorded equality, measured by their digits and not by its written terms (F4 review).

    The data agree when a relative change of at most `tolerance`/2 in each of them makes the equality exact.

`tolerance` is thus the largest relative difference between two data that count as equal, and 1e-12 is half a unit in
the 13th digit of each datum. The two sides, or the terms of an expansion, are not measured: `a = b + c`, `a - b = c`
and `0 = a - b - c` state the same about the data, although their sides have different sizes.

The change is found along the gradient of the residual R = left - right: for a linear residual the test is exactly
|R| <= tolerance/2 * sum_i |x_i dR/dx_i|. For any other one the step is repeated and R is evaluated again, so that the
linear estimate is never trusted by itself. A quotient or logarithm of a difference that the same change of the data
could bring to zero decides nothing: only an exact equality is accepted there.

Declared data are exact decimals and are evaluated so, with 80 digits. A zero has no relative change.

Limits. A small difference of large data is known to their 13th digit only: at 150 bar, 1.6e-5 Pa is accepted for a
true difference of 3e-5 Pa. Each equation is tested alone. The written form still matters, on the refusing side, next to
a zero divisor and where the residual has no gradient: (a - b)^2 = c with a = b and a tiny c is refused, although
a - b = sqrt(c) is accepted.
"""
import mpmath
import sympy as sp
from sympy.core.function import AppliedUndef

from core.mathematics.numeric_lowering import lambdify_checked

DIGITS = 80
STEP = mpmath.mpf(10)**-30       # relative step of the numerical derivatives
STEPS = 100
CLOSED = mpmath.mpf(10)**-6      # part of the residual that may remain of a repeated step
NOT_FINITE = (sp.nan, sp.zoo, sp.oo, sp.S.NegativeInfinity)


class _Undefined(Exception):
    """An expression has no finite real value at these data."""


def _number(value):
    return sp.Float(sp.sympify(value), mpmath.mp.dps)._to_mpmath(mpmath.mp.prec)


def _function(expression, symbols):
    compiled = lambdify_checked(symbols, expression, modules='mpmath')

    def evaluate(point):
        try:
            value = mpmath.mpmathify(compiled(*point))
        except (ZeroDivisionError, OverflowError, ValueError) as error:
            raise _Undefined from error
        if isinstance(value, mpmath.mpc) or not mpmath.isfinite(value):
            raise _Undefined
        return value
    return evaluate


def _sensitivities(function, point, scale):
    """x_i dR/dx_i at `point`, with x_i = `scale`_i."""
    rows = []
    for index, size in enumerate(scale):
        shifted = [[*point[:index], point[index]+sign*STEP*size, *point[index+1:]] for sign in (1, -1)]
        rows.append((function(shifted[0]) - function(shifted[1]))/(2*STEP))
    return rows


def _near_singular(expression, symbols, point, limit):
    """Whether a divisor or the argument of a logarithm vanishes within a relative change `limit` of the data."""
    critical = [node.base for node in expression.atoms(sp.Pow) if node.exp.could_extract_minus_sign()]
    critical += [node.args[0] for node in expression.atoms(sp.log)]
    for node in critical:
        if node.free_symbols:
            function = _function(node, symbols)
            if abs(function(point)) <= limit*mpmath.fsum(map(abs, _sensitivities(function, point, point))):
                return True
    return False


def _reachable(function, start, residual, limit):
    """Whether steps along the gradient, of at most `limit` in total, close the residual."""
    point, current, used = list(start), residual, mpmath.mpf(0)
    for _ in range(STEPS):
        rows = _sensitivities(function, point, start)
        total = mpmath.fsum(map(abs, rows))
        if total == 0 or used >= limit:
            return False
        step = min(abs(current)/total, limit-used)
        direction = [-mpmath.sign(current)*mpmath.sign(row)*x for row, x in zip(rows, start)]
        moved = [x + step*d for x, d in zip(point, direction)]
        following = function(moved)
        if abs(following) <= CLOSED*abs(residual):
            return True
        if following*current < 0:       # past the solution: it lies on this step, unless the residual jumps there
            low, high = mpmath.mpf(0), step
            for _ in range(60):
                middle = (low+high)/2
                value = function([x + middle*d for x, d in zip(point, direction)])
                low, high = (middle, high) if value*current > 0 else (low, middle)
            return abs(value) <= CLOSED*abs(residual)
        if abs(following) >= abs(current):
            return False
        point, current, used = moved, following, used+step
    return False


def data_agree(left, right, values, tolerance):
    """True or False when the data decide `left = right`; None while a quantity of the run remains."""
    zeros = {q: sp.S.Zero for q, value in values.items() if value == 0}
    try:
        residual = left.xreplace(zeros) - right.xreplace(zeros)
    except ValueError:       # a zero datum that is the variable of an integral
        return None
    if residual.has(*NOT_FINITE):
        return False
    data = {q: sp.Dummy() for q in values if q not in zeros}
    numeric = residual.xreplace(data)
    if (numeric.free_symbols - set(data.values())) or numeric.atoms(AppliedUndef):
        numeric = sp.expand(residual).xreplace(data)     # a quantity of the run that both sides share
    known = {data[q]: value for q, value in values.items() if q in data}
    if (numeric.free_symbols - set(known)) or numeric.atoms(AppliedUndef):
        return None
    for constant in numeric.atoms(sp.Float):             # a rounded constant is a datum too
        name = sp.Dummy()
        numeric, known[name] = numeric.xreplace({constant: name}), constant
    symbols = sorted(numeric.free_symbols, key=lambda symbol: symbol.dummy_index)
    with mpmath.workdps(DIGITS):
        limit = mpmath.mpf(tolerance)/2
        try:
            function = _function(numeric, symbols)
            point = [_number(known[symbol]) for symbol in symbols]
            value = function(point)
            if value == 0:
                return True
            with mpmath.workdps(DIGITS+40):              # round-off of the evaluation shrinks with more digits
                if abs(function([_number(known[symbol]) for symbol in symbols])) < abs(value)*STEP:
                    return True
            return not _near_singular(numeric, symbols, point, limit) and _reachable(function, point, value, limit)
        except _Undefined:
            return False
