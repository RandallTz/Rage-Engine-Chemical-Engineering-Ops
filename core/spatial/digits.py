"""Digits that a term of the data loses when nearly equal numbers are subtracted, and forms of it that keep them.

log(1 + s)/s with s = 1e-17 gives zero instead of one, and no finer mesh shows it. The rounding of each term is
followed through its operations; one that would lose its digits is written in another way, and refused if none keeps them.
"""
import numpy as np
import sympy as sp

from .errors import SpatialError
from .expressions import Expm1, Log1p, _NUMERIC, evaluate, far, settled

ROUNDING = 2.0 ** -52
LOST = 1e-7             # of the largest value of a term in the body: more rounding than this is not published
REWRITTEN = 1e-10       # the same, from which another form is looked for
MULTIPLIED = 20         # largest power of a sum that is multiplied out
HALF = sp.Rational(1, 2)


def rounding(expression, environment):
    """(value, how far it may be from exact) with each operation as ``evaluate`` does it. The data themselves are taken as exact."""
    if expression.is_Symbol:
        return np.asarray(environment[expression.name], dtype=float), 0.0
    if not expression.args:
        if far(expression):         # it cannot be written, or has few digits: ``evaluate`` keeps it apart
            return np.float64(evaluate(expression, {})), 0.0
        value = np.float64(expression)
        return value, 0.0 if expression.is_Rational and sp.Rational(float(value)) == expression else ROUNDING * abs(value)
    values, errors = zip(*(rounding(a, environment) for a in expression.args))
    if expression.is_Add:
        value, error = values[0], errors[0]
        for more, wrong in zip(values[1:], errors[1:]):
            value = value + more
            error = error + wrong + ROUNDING * np.abs(value)
        return value, error
    if expression.is_Mul:
        value, error = values[0], errors[0]
        for more, wrong in zip(values[1:], errors[1:]):
            error = np.abs(value) * wrong + np.abs(more) * error + ROUNDING * np.abs(value * more)
            value = value * more
        return value, error
    if expression.is_Pow:
        (base, exponent), (wrong, other) = values, errors
        value = base ** (int(expression.exp) if expression.exp.is_Integer else exponent)
        relative = np.abs(exponent) * np.divide(wrong, np.abs(base)) + (np.abs(np.log(np.abs(base))) * other if np.any(other) else 0.0)
        return value, np.abs(value) * (relative + ROUNDING)
    value, wrong, function = values[0], errors[0], expression.func
    found = _NUMERIC[function](value)
    if function in (sp.sign, sp.Abs):
        return found, wrong if function is sp.Abs else 0.0
    rate = {sp.exp: lambda: found, sp.log: lambda: 1 / value, sp.sin: lambda: np.cos(value), sp.cos: lambda: np.sin(value), sp.tan: lambda: 1 + found ** 2,
            sp.tanh: lambda: 1 - found ** 2, sp.sinh: lambda: np.cosh(value), sp.cosh: lambda: np.sinh(value), sp.atan: lambda: 1 / (1 + value ** 2),
            Log1p: lambda: 1 / (1 + value), Expm1: lambda: 1 + found}[function]()
    return found, np.abs(rate) * wrong + ROUNDING * np.abs(found)


def _beside_one(expression):
    """What a sum near one, or a product that is one once it is multiplied out, adds to one; None for anything else."""
    outside, inside = expression.as_independent(sp.Add) if expression.is_Mul else (sp.S.One, expression)
    if not inside.is_Add:
        return None
    number, rest = sp.Add(*(outside * a for a in inside.args)).as_coeff_Add()
    return rest + (number - 1) if HALF <= number <= 3 * HALF else None


def _logarithm(part):
    base, power = part.args[0].as_base_exp()
    if not base.is_Add:
        base, power = part.args[0], sp.S.One
    rest = _beside_one(base)
    return part if rest is None else power * Log1p(rest)


def _power(part):
    rest = _beside_one(part.base)
    return part if rest is None or part.exp == 1 else sp.exp(part.exp * Log1p(rest))


def _sum(total):
    """c exp(a) - c exp(b) as c exp(b) (exp(a - b) - 1), and the same for logarithms: log(a) - log(b) is log(1 + (a - b)/b)."""
    total = total.xreplace({f: 1 - 2 * sp.sin(f.args[0] / 2) ** 2 for f in total.atoms(sp.cos)} | {f: 1 + 2 * sp.sinh(f.args[0] / 2) ** 2 for f in total.atoms(sp.cosh)})
    if total.is_Add:
        total = sp.Add(*(sp.expand_mul(a, deep=False) for a in total.args))
    rows, done = {}, []
    for term in sp.Add.make_args(total):
        number, factors = term.as_coeff_mul()
        for kind in (sp.log, sp.exp):
            inside = [f for f in factors if f.func is kind]
            if inside and (kind is sp.exp or len(inside) == 1):
                break
        else:
            kind = sp.exp
            inside = []
        beside = sp.Mul(*(f for f in factors if f not in inside))
        argument = inside[0].args[0] if kind is sp.log else sp.Add(*(f.args[0] for f in inside))
        rows.setdefault((kind, beside), []).append([number, argument])
    for (kind, beside), group in rows.items():
        above, below = ([row for row in group if (row[0] > 0) == positive] for positive in (True, False))
        while above and below:
            (up, a), (down, b) = above[-1], below[-1]
            part = min(up, -down)
            done.append(part * beside * (sp.exp(b) * Expm1(a - b) if kind is sp.exp else Log1p(sp.Add(*(t / b for t in sp.Add.make_args(sp.expand(a - b)))))))
            above[-1][0], below[-1][0] = up - part, down + part
            above, below = ([row for row in side if row[0] != 0] for side in (above, below))
        done += [number * beside * kind(argument) for number, argument in above + below]
    return sp.Add(*done)


def _short(expression):
    """Whether it can be multiplied out: a sum to a large power has too many terms."""
    return all(p.exp.is_Integer and abs(p.exp) <= MULTIPLIED for p in expression.atoms(sp.Pow) if p.base.is_Add)


def forms(expression, constants):
    """Other ways to write the expression, in which what nearly cancels is subtracted before it is rounded."""
    def near(e):
        e = e.replace(lambda p: p.func is sp.log, _logarithm).replace(lambda p: p.is_Pow and _beside_one(p.base) is not None, _power)
        return e.replace(lambda p: p.is_Add and p.has(sp.exp, sp.log, sp.cos, sp.cosh), _sum)
    yield near(expression)
    if _short(expression):
        yield settled(expression)
        yield near(settled(expression))
        # With the data as exact numbers: 0.1 times 3, less 0.3, is zero.
        exact = expression.xreplace({s: sp.Rational(repr(constants[s.name])) for s in expression.free_symbols if s.name in constants})
        if _short(exact):
            yield settled(exact)


def kept(expression, environments, everywhere=False):
    """(form, part, error): the expression, or the form of it that keeps more digits when some are lost at the points of ``environments``.

    ``error`` is the largest that is left in it, and ``part`` what it is of the largest value in the body, or of each value with ``everywhere``.
    """
    def lost(form):
        values, errors = [], []
        with np.errstate(all='ignore'):
            for environment in environments:
                value, error = np.broadcast_arrays(np.asarray(evaluate(form, environment), dtype=float), rounding(form, environment)[1])
                known = np.isfinite(value) & np.isfinite(error)
                values.append(np.where(known, value, np.nan).ravel())
                errors.append(np.where(known, error, 0.0).ravel())
            values, errors = np.concatenate(values), np.concatenate(errors)
            size = np.abs(np.nan_to_num(values))
            part = np.where(errors > 0, errors / (size if everywhere else np.max(size)), 0.0)
            return float(np.max(part)), values, errors
    if not expression.args:
        return expression, 0.0, 0.0
    best, (least, values, errors) = expression, lost(expression)
    if least <= REWRITTEN:
        return expression, least, float(np.max(errors))
    first = errors
    constants = {name: float(v) for name, v in environments[0].items() if np.ndim(v) == 0 and all(e[name] == v for e in environments)}
    for form in forms(expression, constants):
        found, others, wrong = lost(form)
        # Both are the same number, up to what each one loses.
        if found < least and np.array_equal(np.isnan(others), np.isnan(values)) and np.all(np.nan_to_num(np.abs(others - values)) <= 4 * (first + wrong)):
            best, least, errors = form, found, wrong
        if least <= REWRITTEN:
            break
    return best, least, float(np.max(errors))


def refuse(path, part):
    raise SpatialError('digits_lost', path, path + ': with these data its terms are nearly equal and cancel, and what is left of them has too few exact digits (an error of about '
                       + format(100 * min(part, 1.0), '.2g') + ' %). Write it in a form where they do not cancel: for a small s, s instead of log(1 + s) or of exp(s) - 1.')


def beside(error, largest, path):
    """Refuse a term whose largest value, found from its means, does not make its error small. That value may be made of the error itself."""
    credible = largest - 4 * error
    if not error <= LOST * credible:
        refuse(path, error / credible if credible > 0 else 1.0)
