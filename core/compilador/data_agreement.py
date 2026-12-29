"""Whether bound data satisfy a recorded equality, measured on its two sides as they were recorded (F4, R-7 and F-1).

The size of an equality is the size of its two sides, |left| + |right|. The terms of an expanded side are not: with
10000001 Pa and 10000000 Pa, (a - b)^2 = c^2 states 1 Pa2 = c^2, although its expansion has terms of 1e14 Pa2. Terms
that both sides share say nothing about their agreement either, so they are left out of the size.

Declared data are exact decimals here. A computed datum may still carry the rounding of binary64, so each datum counts as
known to a few units of round-off, and that uncertainty is carried through the arithmetic. It is only a floor.
"""
import sympy as sp

DIGITS = 50
ROUNDOFF = sp.Rational(4, 2**52)


def measure(expression, values):
    """(value, uncertainty left by the round-off of the data) of an expression; None while a quantity has no value."""
    if expression.is_Float:
        value = expression.n(DIGITS)
        return value, ROUNDOFF*abs(value)
    if expression.is_Number or expression.is_NumberSymbol:
        return expression.n(DIGITS), sp.S.Zero
    if expression in values:
        value = sp.sympify(values[expression]).n(DIGITS)
        return value, ROUNDOFF*abs(value)
    if not expression.args or isinstance(expression, sp.core.function.AppliedUndef):
        return None
    if not all(isinstance(arg, sp.Expr) for arg in expression.args):   # for example the conditions of a branch
        value = expression.subs(values).n(DIGITS)
        return (value, ROUNDOFF*abs(value)) if value.is_number else None
    parts = []
    for arg in expression.args:
        part = measure(arg, values)
        if part is None and not expression.is_Mul:
            return None
        parts.append(part)
    if expression.is_Mul and (0, 0) in parts:   # a zero datum removes its term, whatever multiplies it
        return sp.S.Zero, sp.S.Zero
    if None in parts:
        return None
    if expression.is_Add:
        return sp.Add(*(v for v, _ in parts)).n(DIGITS), sum(e for _, e in parts)
    if expression.is_Mul:
        value, error = sp.S.One, sp.S.Zero
        for v, e in parts:
            value, error = (value*v).n(DIGITS), abs(value)*e + abs(v)*error + error*e
        return value, error
    if expression.is_Pow and expression.exp.is_Rational:
        parts[1] = (expression.exp, sp.S.Zero)
    arguments = [v for v, _ in parts]
    value, error = expression.func(*arguments).n(DIGITS), sp.S.Zero
    for index, (v, e) in enumerate(parts):
        if e != 0:
            error += max(abs(expression.func(*arguments[:index], v+shift, *arguments[index+1:]).n(DIGITS) - value) for shift in (e, -e))
    return value, error


def _without_common_terms(left, right):
    """Both sides without the part of each expanded monomial that they share."""
    a, b = (sp.expand(side).as_coefficients_dict() for side in (left, right))
    for monomial in list(a):
        if monomial in b and a[monomial]*b[monomial] > 0:
            shared = min(a[monomial], b[monomial], key=abs)
            a[monomial], b[monomial] = a[monomial]-shared, b[monomial]-shared
    return [sp.Add(*(coefficient*monomial for monomial, coefficient in side.items())) for side in (a, b)]


def data_agree(left, right, values, tolerance):
    """True or False when the data decide `left = right`; None while a quantity of the run remains."""
    if right == 0 and left.is_Add and len(left.args) == 2:
        left, right = left.args[0], -left.args[1]   # a - b = 0 records a = b
    reduced = _without_common_terms(left, right)
    remaining = [measure(side, values) for side in reduced]
    if None in remaining:
        return None
    recorded = [measure(side, values) for side in (left, right)]
    if None in recorded:     # a quantity of the run that both sides share
        recorded = remaining
    (a, da), (b, db) = recorded
    # Both forms bound the same difference, so the tighter round-off and size hold.
    difference, floor = abs(a-b), min(da+db, sum(error for _, error in remaining))
    size = min(abs(a)+abs(b), sum(abs(value) for value, _ in remaining))
    return bool(difference.is_finite and floor.is_finite and difference <= tolerance*size + floor)
