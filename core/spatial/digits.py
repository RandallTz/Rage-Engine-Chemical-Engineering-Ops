"""Digits that a term of the data loses when nearly equal numbers are subtracted, and forms of it that keep them.

log(1 + s)/s with s = 1e-17 gives zero instead of one, and no finer mesh shows it. The rounding of each term is followed
through its operations. Where that leaves a doubt, other ways to write the term are tried, and the term is calculated with
many digits to know which one is right. Another form is always the same function of every symbol, wherever they go: nothing
is concluded from the places and instants that are looked at but how many digits are lost there.
"""
import itertools
import math

import mpmath
import numpy as np
import sympy as sp

from .errors import SpatialError
from .expressions import Expm1, Log1p, _NUMERIC, evaluate, far, gathered, settled, steps
from .means import bounds

ROUNDING = 2.0 ** -52
LOST = 1e-7             # of the largest value of a term in the body: more rounding than this is not published
REWRITTEN = 1e-10       # the same, from which another form is looked for
MULTIPLIED = 20         # largest power of a sum that is multiplied out
HALF = sp.Rational(1, 2)
EXACT = 48              # places and instants where a term is calculated with many digits
DIGITS, MORE = (50, 100), (4000, 5000)      # the first are enough for most; exp(-10^4) beside one needs the others
WAYS = 3                # sigmoids that are written in both ways: one that ends near zero and one near one


def _relative(expression, environment):
    """How far a product, a power or an exponential may be from exact, as a part of itself. It has a number where the factors have none."""
    if expression.is_Mul:
        return sum(_relative(a, environment) for a in expression.args) + len(expression.args) * ROUNDING
    if expression.is_Pow and expression.exp.is_number:
        return abs(float(expression.exp)) * _relative(expression.base, environment) + ROUNDING
    if expression.func is sp.exp:
        return rounding(expression.args[0], environment)[1] + ROUNDING
    value, error = rounding(expression, environment)
    return np.where(error == 0, 0.0, np.divide(error, np.abs(value)))


def rounding(expression, environment):
    """(value, how far it may be from exact) with each operation as ``evaluate`` does it. The data themselves are taken as exact."""
    value, error = _rounding(expression, environment)
    if (expression.is_Mul or expression.is_Pow) and not np.all(np.isfinite(value) & np.isfinite(error)):       # 10^400 by exp(-10^3)
        whole = evaluate(expression, environment)
        other = np.abs(whole) * _relative(expression, environment)
        known = np.isfinite(value) & np.isfinite(error)
        value, error = np.where(known, value, whole), np.where(known, error, other)
    return value, error


def _rounding(expression, environment):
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
            # A half of a number is as exact as the number.
            error = np.abs(value) * wrong + np.abs(more) * error + (0.0 if _halves(value, error) or _halves(more, wrong) else ROUNDING * np.abs(value * more))
            value = value * more
        return value, error
    if expression.is_Pow:
        (base, exponent), (wrong, other) = values, errors
        value = base ** (int(expression.exp) if expression.exp.is_Integer else exponent)
        relative = np.abs(exponent) * np.where(wrong == 0, 0.0, np.divide(wrong, np.abs(base))) + (np.abs(np.log(np.abs(base))) * other if np.any(other) else 0.0)
        if expression.exp.is_number and expression.exp > 0:       # also where the base is zero
            power = float(expression.exp)
            most = power * (np.abs(base) + wrong) ** (power - 1) * wrong if power >= 1 else np.where(wrong == 0, 0.0, np.fmin(wrong ** power, power * np.abs(base) ** (power - 1) * wrong))
            return value, most + ROUNDING * np.abs(value)
        return value, np.abs(value) * (relative + ROUNDING)
    value, wrong, function = values[0], errors[0], expression.func
    found = _NUMERIC[function](value)
    if function in (sp.sign, sp.Abs):
        return found, wrong if function is sp.Abs else 0.0
    rate = {sp.exp: lambda: found, sp.log: lambda: 1 / value, sp.sin: lambda: np.cos(value), sp.cos: lambda: np.sin(value), sp.tan: lambda: 1 + found ** 2,
            sp.tanh: lambda: 1 - found ** 2, sp.sinh: lambda: np.cosh(value), sp.cosh: lambda: np.sinh(value), sp.atan: lambda: 1 / (1 + value ** 2),
            Log1p: lambda: 1 / (1 + value), Expm1: lambda: 1 + found}[function]()
    return found, np.abs(rate) * wrong + ROUNDING * np.abs(found)


def _halves(value, error):
    return np.ndim(value) == 0 and np.ndim(error) == 0 and error == 0 and abs(math.frexp(value)[0]) == 0.5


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
    if rest is None:
        return part
    return power / 2 * Log1p(rest * (2 + rest)) if power.is_even else power * Log1p(rest)


def _power(part):
    """(1 + s)^n through log(1 + s). A whole power of a negative base has a value too, so its square is used."""
    rest, power = _beside_one(part.base), part.exp
    if rest is None or power == 1:
        return part
    if power.is_Integer:
        pairs = (power - power % 2) / 2
        return (1 + rest) ** (power % 2) * sp.exp(pairs * Log1p(rest * (2 + rest)))
    return sp.exp(power * Log1p(rest))


def _over(a, b):
    """(a - b)/b. exp(u)/(1 + exp(v)) stays one number that can be written."""
    difference = sp.expand(a - b)
    return sp.Add(*(gathered(t / b) for t in sp.Add.make_args(_sum(difference) if difference.has(sp.exp) else difference)))


def _sigmoids(expression):
    """tanh(a) is 1 - 2/(1 + exp(2 a)), and also 2/(1 + exp(-2 a)) - 1: one of them keeps the digits at the end where the term is small."""
    parts = sorted(expression.atoms(sp.tanh), key=str) + sorted((p for p in expression.atoms(sp.Pow) if p.exp == -1 and p.base.is_Add and len(p.base.args) == 2
                                                                and p.base.as_coeff_Add()[0] == 1 and p.base.as_coeff_Add()[1].func is sp.exp), key=str)
    if not 0 < len(parts) <= WAYS:
        return
    for ways in itertools.product((1, -1), repeat=len(parts)):
        rows = {}
        for part, way in zip(parts, ways):
            if part.func is sp.tanh:
                rows[part] = way * (1 - 2 / (1 + sp.exp(2 * way * part.args[0])))
            elif way < 0:
                rows[part] = 1 - 1 / (1 + sp.exp(-part.base.as_coeff_Add()[1].args[0]))
        yield expression.xreplace(rows)
        yield sp.expand_mul(expression.xreplace(rows))


def _sides(expression, signs):
    """Each step written as what there is on each side of it, with its own digits. ``signs``: names that are 1 or -1.

    A sign is 1 or -1, so nothing else is said by it; a square is not multiplied out again. Where it is zero, each side counts for a half.
    """
    def apart(e, allowed=WAYS):
        # The innermost ones first: with a value for s, the argument of sign(1 + s) is a number, which may be zero.
        every = [*e.atoms(sp.sign), *(s for s in e.free_symbols if s.name in signs)]
        found = sorted([p for p in every if p.is_Symbol or not any(p.args[0].has(q) for q in every)], key=str)
        if not found or len(every) > allowed:
            return e
        return sp.Add(*(sp.Mul(*(((1 + way * part) / 2) ** 2 * 2 / (1 + part ** 2) for way, part in zip(ways, found)), apart(settled(e.xreplace({p: sp.Integer(w) for p, w in zip(found, ways)})), allowed - len(found)))
                        for ways in itertools.product((1, -1), repeat=len(found))))
    bent = expression
    while bent.atoms(sp.Abs):       # a + abs(a) is zero on one side, and not what the rounding of the two leaves
        bent = bent.xreplace({p: sp.sign(p.args[0]) * p.args[0] for p in bent.atoms(sp.Abs) if not p.args[0].has(sp.Abs)})
    for form in dict.fromkeys((expression, bent)):
        yield apart(form)
        if form.is_Add:
            yield sp.Add(*map(apart, form.args))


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
            done.append(part * beside * (sp.exp(b) * Expm1(a - b) if kind is sp.exp else Log1p(_over(a, b))))
            above[-1][0], below[-1][0] = up - part, down + part
            above, below = ([row for row in side if row[0] != 0] for side in (above, below))
        done += [number * beside * kind(argument) for number, argument in above + below]
    return sp.Add(*done)


def _short(expression):
    """Whether it can be multiplied out: a sum to a large power has too many terms."""
    return all(p.exp.is_Integer and abs(p.exp) <= MULTIPLIED for p in expression.atoms(sp.Pow) if p.base.is_Add)


def forms(expression, constants, ranges, signs=()):
    """Other ways to write the expression, in which what nearly cancels is subtracted before it is rounded.

    ``constants``: data that never change. ``ranges``: everything that each name may be in the body and in the duration. ``signs``: the names that are 1 or -1.
    """
    yield steps(expression)
    straight = unbent(steps(expression), ranges)
    if straight != expression:
        yield straight
        yield sp.expand_mul(straight)
    def paired(e):
        return e.replace(lambda p: p.is_Add and p.has(sp.exp, sp.log, sp.cos, sp.cosh), _sum)

    def near(e):
        e = paired(e) if e.has(sp.log) else e
        return paired(e.replace(lambda p: p.func is sp.log, _logarithm).replace(lambda p: p.is_Pow and _beside_one(p.base) is not None, _power))
    yield near(expression)
    yield from _sigmoids(expression)
    for whole in dict.fromkeys((steps(expression), straight)):
        for form in _sides(whole, signs):
            yield form
            yield from _sigmoids(form)
    if _short(expression):
        yield settled(expression)
        yield near(settled(expression))
        # With the data as exact numbers: 0.1 times 3, less 0.3, is zero.
        exact = expression.xreplace({s: sp.Rational(repr(constants[s.name])) for s in expression.free_symbols if s.name in constants})
        if _short(exact):
            yield settled(exact)


_MANY = {sp.exp: mpmath.exp, sp.log: mpmath.log, sp.sin: mpmath.sin, sp.cos: mpmath.cos, sp.tan: mpmath.tan, sp.tanh: mpmath.tanh, sp.sinh: mpmath.sinh, sp.cosh: mpmath.cosh,
         sp.atan: mpmath.atan, sp.Abs: abs, sp.sign: mpmath.sign, Log1p: lambda v: mpmath.log(1 + v), Expm1: lambda v: mpmath.exp(v) - 1}


def unbent(expression, ranges):
    """The expression without the absolute values and signs whose argument keeps one sign for every value of ``ranges``: {name: a number or (low, high)}."""
    rows = {s: sp.Integer(int(ranges[s.name][0])) for s in expression.free_symbols if isinstance(ranges.get(s.name), tuple) and ranges[s.name] in ((1.0, 1.0), (-1.0, -1.0))}
    for part in expression.atoms(sp.Abs, sp.sign):
        with np.errstate(all='ignore'):
            low, high = (float(v) for v in bounds(part.args[0], ranges))
        if low > 0 or high < 0:
            sign = 1 if low > 0 else -1
            rows[part] = sign * part.args[0] if part.func is sp.Abs else sp.Integer(sign)
    return expression.xreplace(rows)


def _many(expression, point):
    if expression.is_Symbol:
        return mpmath.mpf(point[expression.name])
    if not expression.args:
        return mpmath.mpf(expression.p) / expression.q if expression.is_Rational else mpmath.mpf(expression._to_mpmath(mpmath.mp.prec))
    parts = [_many(a, point) for a in expression.args]
    if expression.is_Add:
        return mpmath.fsum(parts)
    if expression.is_Mul:
        return mpmath.fprod(parts)
    if expression.is_Pow:
        return parts[0] ** (int(expression.exp) if expression.exp.is_Integer else parts[1])
    return _MANY[expression.func](parts[0])


def exactly(expression, point):
    """The value with many digits, or None where it has none or they do not settle it. ``point`` maps each name to a number or to its digits."""
    for digits in (DIGITS, MORE):
        found = []
        for count in digits:
            with mpmath.workdps(count):
                try:
                    found.append(_many(expression, point))
                except (ArithmeticError, ValueError, TypeError):
                    return None
        if any(isinstance(v, mpmath.mpc) or not mpmath.isfinite(v) for v in found):
            return None
        # Zero is believed only with the most digits: what is added to one may be exp(-10^4).
        if found[0] == found[1] == 0 and digits is MORE or found[1] != 0 and abs(found[0] - found[1]) <= 1e-20 * abs(found[1]):
            return found[1]
    return None


def kept(expression, environments, constants, ranges, everywhere=False, signs=()):
    """(form, part, error): the expression, or a form of it that keeps the digits that it loses at the points of ``environments``.

    ``part`` is how much is lost beside the largest value in the body, or beside each value with ``everywhere``; ``error`` may be infinite.
    An expression that is right as it is comes back as it is.
    """
    def lost(form):
        """(part, values, errors) from the rounding of each operation: at most, and often much more than it is."""
        values, errors = [], []
        with np.errstate(all='ignore'):
            for environment in environments:
                value, error = np.broadcast_arrays(np.asarray(evaluate(form, environment), dtype=float), rounding(form, environment)[1], np.empty(shape))[:2]
                known = np.isfinite(value)
                values.append(np.where(known, value, np.nan).ravel())
                errors.append(np.where(known, np.where(np.isfinite(error), error, np.inf), 0.0).ravel())        # what cannot be told is not nothing
            values, errors = np.concatenate(values), np.concatenate(errors)
            size = np.abs(np.nan_to_num(values))
            part = np.where(errors > 0, errors / (size if everywhere else np.max(size)), 0.0)
            return float(np.max(np.where(np.isnan(part), np.inf, part))), values, errors
    if not expression.args:
        return expression, 0.0, 0.0
    names = {s.name for s in expression.free_symbols}
    shape = np.broadcast_shapes(*(np.shape(v) for e in environments for n, v in e.items() if n in names))
    least, values, errors = lost(expression)
    if least <= REWRITTEN:
        return expression, least, float(np.max(errors))
    # Some of the points with the largest values, some of those that may be the worst, and some of all.
    share, size, count = EXACT // 3, np.abs(np.nan_to_num(values)), math.prod(shape)
    with np.errstate(all='ignore'):
        worst = np.nan_to_num(errors / np.where(size > 0, size, 1.0), posinf=1e300)
    known = np.flatnonzero(np.isfinite(values))
    chosen = np.unique(np.concatenate([known[np.argsort(size[known])[-share:]], known[np.argsort(worst[known])[-share:]], known[np.linspace(0, len(known) - 1, share).astype(int)]])) if len(known) else []
    exact, rows = [], []
    for number in chosen:
        which, place = divmod(int(number), count)
        value = exactly(expression, {name: repr(constants[name]) if name in constants else float(v if np.ndim(v) == 0 else np.ravel(v)[place]) for name, v in environments[which].items() if name in names})
        if value is not None:
            exact.append(value)
            rows.append(number)
    sizes = [abs(v) for v in exact]
    most = max(sizes, default=mpmath.mpf(0))

    def wrong(found, unwritten=0.0):
        """How far the values are from the exact ones, as ``part``. Without any exact value nothing is right. Below ``unwritten`` a form may be zero."""
        if not rows:
            return np.inf
        parts = [0.0]
        for number, value, size in zip(rows, exact, sizes):
            away, beside_it = abs(mpmath.mpf(float(found[number])) - value) if np.isfinite(found[number]) else mpmath.inf, size if everywhere else most
            parts.append(0.0 if away <= unwritten else float(away / beside_it) if beside_it > 0 else np.inf)
        return max(parts)
    rest = wrong(values)
    # An error that has no number, as beside exp(10^3), is the one that was measured, unless nothing but zeros was seen.
    if most > 0 and not np.all(np.isfinite(errors)) and rest <= REWRITTEN:
        errors = np.where(np.isfinite(errors), errors, (rest + ROUNDING) * float(np.max(size)))
        least = float(np.max(errors / np.where(size > 0, size, np.inf) if everywhere else errors / np.max(size)))
    found = [(float(np.max(errors)), least, rest, expression)]
    for form in forms(expression, constants, ranges, signs):
        part, others, more = lost(form)
        if np.any(np.isnan(others) & np.isfinite(values)):
            continue
        off = wrong(others, 1e-300)
        if part <= REWRITTEN and (off <= LOST or not rows):
            return form, part, float(np.max(more))
        found.append((float(np.max(more)), part, off, form))
    # The one that may be the least wrong, of those that are right where they were compared.
    error, part, off, form = min((row for row in found if row[2] <= LOST), key=lambda row: row[0], default=(found[0][0], np.inf, rest, expression))
    if everywhere:
        return form, off, error
    # Between the places that were compared it may be as wrong as its rounding allows.
    return form, max(part, off), error


def refuse(path, part):
    raise SpatialError('digits_lost', path, path + ': with these data its terms are nearly equal and cancel, and what is left of them has too few exact digits (an error of about '
                       + format(100 * min(part, 1.0), '.2g') + ' %). Write it in a form where they do not cancel: for a small s, s instead of log(1 + s) or of exp(s) - 1.')


def beside(error, largest, path):
    """Refuse a term whose largest value, found from its means, does not make its error small. That value may be made of the error itself."""
    credible = largest - 4 * error if np.isfinite(error) else 0.0
    if not (credible > 0 and error <= LOST * credible):
        refuse(path, error / credible if credible > 0 else 1.0)
