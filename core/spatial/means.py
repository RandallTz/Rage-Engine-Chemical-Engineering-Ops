"""Means of the data over cells and faces, so that nothing narrower than a cell is lost.

A value at the centre says nothing of a peak beside it. Here every cell is cut
where needed until bounds that hold on each whole piece (interval arithmetic)
show that the expression has no unseen change there; only then is the piece
integrated, with four Gauss points along each coordinate. A jump or a corner at
one place of a coordinate is found first: the cell is cut exactly there, and
each piece belongs to one side of it.
"""
from functools import lru_cache


import numpy as np
import sympy as sp

from core.cancellation import check

from .errors import SpatialError
from .expressions import Expm1, Log1p, evaluate, far, gathered, logarithm, steps, symbol

PRECISION = 1e-6            # of the mean of the cell
PATIENCE = 300_000          # pieces examined before the precision is made a hundred times looser, at most twice: a jump along a slanted line needs it
NOTHING = 1e-12             # of the mean of the whole body: smaller differences are left in a cell where the rest is as small
SAME_SIZE = 0.1            # a piece is integrated when its bounds differ by less than this part of the largest one,
ROUGH = 1e-4                # precision of the means of a coefficient that changes along and across a cell
MAX_NESTED = 100_000        # pieces of those means in one call
AS_SEEN = 2.5               # or than this many times what its Gauss points differ: nothing else fits between them
DOUBT = 1e-3                # of the whole amount: the most that the pieces left with a jump inside may add up to
AT_ONCE = 60_000            # pieces in one evaluation
NO_NUMBER = 1e-200          # smaller amounts have few digits, or none, and are nothing beside any other
TINIEST = 1e-15             # of a cell: a smaller piece holds a jump at a place that differs from the end of the cell by rounding
MAX_PIECES = 4_000_000      # examined for one mesh
MAX_LOOKS, MAX_LOOKS_EACH = 100_000, 20     # pieces examined to know whether a datum goes beyond some limits, in all and for each place
EVERYWHERE = (-np.inf, np.inf)
WAVES = (sp.sin, sp.cos)
SMALLEST, LARGEST = 5e-324, 1.7e308
ROOM = 1e-9                 # rounding of the bounds, of the largest one
HIGH = 10                   # powers whose numbers may be too small or too large to be written
RISING = {sp.sinh: np.sinh, sp.tanh: np.tanh, sp.atan: np.arctan, sp.sign: np.sign, Expm1: np.expm1, Log1p: lambda s: np.log1p(np.maximum(s, -1.0))}
# Gauss points and weights on a piece of size one. A corner of the expression can make two rules agree by chance, so three rules are compared.
FOUR = (np.polynomial.legendre.leggauss(4)[0] / 2, np.polynomial.legendre.leggauss(4)[1] / 2)
THREE = (np.array([-np.sqrt(0.6), 0.0, np.sqrt(0.6)]) / 2, np.array([5, 8, 5]) / 18)
ENDS = (np.array([-1 + 1e-9, -np.sqrt(0.2), np.sqrt(0.2), 1 - 1e-9]) / 2, np.array([1, 5, 5, 1]) / 12)      # Lobatto: the others do not look near the ends


def _ordered(*values):
    values = np.broadcast_arrays(*values)
    unknown = np.any([np.isnan(v) for v in values], axis=0)
    return np.where(unknown, -np.inf, np.min(values, axis=0)), np.where(unknown, np.inf, np.max(values, axis=0))


def _written(value, base):
    """(lowest, highest) that a power may be when it is too small or too large to be written: it is not zero nor infinite if its base is not."""
    known = np.isfinite(base) & (base != 0)
    low = np.where(known & (value == np.inf), LARGEST, np.where(known & (value == 0) & (base < 0), -SMALLEST, value))
    return low, np.where(known & (value == -np.inf), -LARGEST, np.where(known & (value == 0) & (base > 0), SMALLEST, value))


def _power(low, high, exponent):
    low, high = np.asarray(low, dtype=float), np.asarray(high, dtype=float)
    if float(exponent).is_integer():
        n = int(exponent)
        if n < 0:
            low, high = _power(low, high, -n)
            across = (low <= 0) & (high >= 0)
            first, last = _ordered(1 / np.where(across, 1.0, low), 1 / np.where(across, 1.0, high))
            return np.where(across, np.where(low < 0, -np.inf, np.minimum(1 / np.where(high > 0, high, np.inf), LARGEST)), first), np.where(across, np.inf, last)
        begin, end = _written(low ** n, low), _written(high ** n, high)
        first, last = _ordered(begin[0], end[0])[0], _ordered(begin[1], end[1])[1]
        return (np.where((low < 0) & (high > 0), 0.0, first), last) if n % 2 == 0 and n else (first, last)
    return _ordered(np.maximum(low, 0.0) ** exponent, np.maximum(high, 0.0) ** exponent)


def _far(factor):
    if factor.is_Pow:
        return factor.exp.is_Rational and abs(factor.exp) >= HIGH
    return far(factor)


def _through_logarithms(factors, ranges, slopes):
    """(bounds, factors left). (x/(3600 w))^100 arrives as 3600^(-100) w^(-100) x^100, and none of the three may have a number:
    the logarithms of the sizes are added, and the sign is kept apart."""
    left, least, most, sign = [], 0.0, 0.0, 1.0          # a sign of zero is one that is not known
    for f in factors:
        if f.is_Rational and f != 0:
            low = high = logarithm(f)
            sign = -sign if f < 0 else sign
        elif f.func is sp.exp:
            low, high = bounds(f.args[0], ranges, slopes)
        elif f.is_Pow and f.exp.is_Rational:
            exponent = int(f.exp) if f.exp.is_Integer else float(f.exp)
            first, last = bounds(f.base, ranges, slopes)
            if not f.exp.is_Integer:
                first, last = np.maximum(first, 0.0), np.maximum(last, 0.0)
            sizes = np.abs(first), np.abs(last)
            low, high = (exponent * np.log(v) for v in (np.where((first < 0) & (last > 0), 0.0, np.minimum(*sizes)), np.maximum(*sizes)))
            low, high = (low, high) if exponent > 0 else (high, low)
            if f.exp.is_Integer and exponent % 2:
                sign = sign * np.where(first >= 0, 1.0, np.where(last <= 0, -1.0, 0.0))
        else:
            left.append(f)
            continue
        least, most = least + low, most + high
    # Too small or too large to be written is not zero nor infinite: it may multiply the opposite.
    least, most = np.where(np.isnan(least), -np.inf, least), np.where(np.isnan(most), np.inf, most)
    low, high = np.minimum(np.exp(least), LARGEST), np.where(most > -np.inf, np.maximum(np.exp(most), SMALLEST), 0.0)
    return (np.where(sign > 0, low, -high), np.where(sign < 0, -low, high)), left


def _exponential(low, high):
    """Too small or too large to be written is not zero nor infinite: it may multiply the opposite."""
    return np.minimum(np.exp(low), LARGEST), np.where(high > -np.inf, np.maximum(np.exp(high), SMALLEST), 0.0)


def _logarithm(total, ranges, slopes):
    """Bounds of log(a + b + ...) for terms that are all positive, from their logarithms: exp(u) may be too large to be written."""
    if not any(e.func is sp.exp for a in total.args for e in sp.Mul.make_args(a)):
        return None
    lows, highs = [], []
    for term in total.args:
        low, high = 0.0, 0.0
        for factor in sp.Mul.make_args(term):
            first, last = bounds(factor.args[0] if factor.func is sp.exp else factor, ranges, slopes)
            if factor.func is not sp.exp:
                if not np.all(first > 0):
                    return None
                first, last = np.log(first), np.log(last)
            low, high = low + first, high + last
        lows.append(low)
        highs.append(high)
    low, high = (np.logaddexp.reduce(np.stack(np.broadcast_arrays(*rows)), axis=0) for rows in (lows, highs))
    return low - 1e-15, high + 1e-15        # the logarithm of a number near one is known up to the rounding of that number


def bounds(expression, ranges, slopes=None):
    """(lowest, highest) of ``expression`` while each name takes any value of its range: never too narrow (up to rounding), often too wide.

    ``ranges`` maps a name to a value or to a pair (low, high). ``slopes`` maps some of the sums inside to their
    derivatives, {name: derivative}: they narrow the bounds of a sum whose terms change together.
    """
    if expression.is_Symbol:
        found = ranges[expression.name]
        return found if isinstance(found, tuple) else (np.asarray(found, dtype=float),) * 2
    if not expression.args:
        if far(expression):         # alone; in a product its logarithm is used
            low, high = _exponential(*(np.float64(logarithm(expression)),) * 2)
            return (low, high) if expression > 0 else (-high, -low)
        return (np.float64(expression),) * 2
    if expression.is_Mul and sum(a.func is sp.exp for a in expression.args) > 1:
        # The exponents are added first: the factors alone may be too small or too large to be written.
        exponent = sp.Add(*(a.args[0] for a in expression.args if a.func is sp.exp), evaluate=False)
        expression = sp.Mul(*(a for a in expression.args if a.func is not sp.exp), sp.exp(exponent, evaluate=False), evaluate=False)
    elif expression.func is sp.log and expression.args[0].is_Add:
        found = _logarithm(expression.args[0], ranges, slopes)
        if found is not None:
            return found
    together, factors = _through_logarithms(expression.args, ranges, slopes) if expression.is_Mul and any(map(_far, expression.args)) else (None, expression.args)
    parts = ([together] if together else []) + [bounds(a, ranges, slopes) for a in factors]
    if expression.is_Add:
        low, high = (sum(p[k] for p in parts) for k in (0, 1))
        low, high = np.where(np.isnan(low), -np.inf, low), np.where(np.isnan(high), np.inf, high)
        if slopes and expression in slopes:
            middle = evaluate(expression, {name: (r[0] + r[1]) / 2 if isinstance(r, tuple) else r for name, r in ranges.items()})
            reach = 0.0
            for name, slope in slopes[expression].items():
                slowest, fastest = bounds(slope, ranges)
                reach = reach + (ranges[name][1] - ranges[name][0]) / 2 * np.maximum(np.abs(slowest), np.abs(fastest))
            known = np.isfinite(middle) & np.isfinite(reach)
            low, high = np.where(known, np.maximum(low, middle - reach), low), np.where(known, np.minimum(high, middle + reach), high)
        return low, high
    if expression.is_Mul:
        low, high = parts[0]
        for first, last in parts[1:]:
            pairs = [(a, b) for a in (low, high) for b in (first, last)]
            corners = [np.where(np.isnan(c), 0.0, c) for c in (a * b for a, b in pairs)]      # zero times an amount without limit
            low, high = _ordered(*corners)
            low, high = np.minimum(low, LARGEST), np.maximum(high, -LARGEST)
            for (a, b), c in zip(pairs, corners):
                lost = (c == 0) & (a != 0) & (b != 0)       # too small to be written, and not zero
                if np.any(lost):
                    low, high = np.where(lost & ((a < 0) != (b < 0)), np.minimum(low, -SMALLEST), low), np.where(lost & ((a < 0) == (b < 0)), np.maximum(high, SMALLEST), high)
        return low, high
    low, high = parts[0]
    if expression.is_Pow:
        first, last = parts[1]
        if np.all(first == last) and np.size(first) == 1:
            return _power(low, high, float(first))
        corners = [e * np.log(np.maximum(b, 0.0)) for e in (first, last) for b in (low, high)]
        least, most = (np.exp(v) for v in _ordered(*corners))
        return np.where(low < 0, -np.inf, least), np.where(low < 0, np.inf, most)       # a whole exponent gives a value there, and which one it is is not known here
    if expression.func is sp.exp:
        return _exponential(low, high)
    if expression.func in RISING:
        return tuple(RISING[expression.func](v) for v in (low, high))
    if expression.func is sp.log:
        return tuple(np.log(np.maximum(v, 0.0)) for v in (low, high))
    if expression.func is sp.cosh:
        first, last = _ordered(np.cosh(low), np.cosh(high))
        return np.where((low < 0) & (high > 0), 1.0, first), last
    if expression.func is sp.Abs:
        first, last = _ordered(np.abs(low), np.abs(high))
        return np.where((low < 0) & (high > 0), 0.0, first), last
    if expression.func is sp.tan:
        whole = np.isfinite(low) & np.isfinite(high) & (high - low < np.pi) & (np.floor(low / np.pi + 0.5) == np.floor(high / np.pi + 0.5))
        return np.where(whole, np.tan(np.where(whole, low, 0.0)), -np.inf), np.where(whole, np.tan(np.where(whole, high, 0.0)), np.inf)
    if expression.func in WAVES:
        wave = np.sin if expression.func is sp.sin else np.cos
        known = np.isfinite(low) & np.isfinite(high)
        middle, half = wave(np.where(known, (low + high) / 2, 0.0)), np.where(known, high - low, 4.0) / 2       # it changes less than its argument
        return np.maximum(middle - half, -1.0), np.minimum(middle + half, 1.0)
    return EVERYWHERE


def slopes_of(expression, names):
    """The derivatives of the sums in which one of ``names`` occurs in more than one term."""
    found = {}
    for part in expression.atoms(sp.Add):
        inside = [n for n in names if symbol(n) in part.free_symbols]
        if any(sum(symbol(n) in a.free_symbols for a in part.args) > 1 for n in inside):
            found[part] = {n: sp.diff(part, symbol(n)) for n in inside}
    return found


def _sharp(place):
    return SpatialError('not_integrated', place, place + ': the data make this term change so sharply, or grow without limit at a point of the body, that its amount in a cell cannot be calculated. '
                        'For a jump, give each part its own value in a region of the mesh, or write the step with abs(x - a)/(x - a), one coordinate at a time. For a term that grows without limit, give it a largest value.')


def _gauss(expressions, data, low, high, rule):
    """(expressions, pieces): the means and what the values differ."""
    pieces = len(low[next(iter(low))])
    if pieces > AT_ONCE:
        rows = [slice(a, a + AT_ONCE) for a in range(0, pieces, AT_ONCE)]
        found = [_gauss(expressions, {k: v[r] if np.ndim(v) else v for k, v in data.items()}, {n: v[r] for n, v in low.items()}, {n: v[r] for n, v in high.items()}, rule) for r in rows]
        return tuple(np.concatenate(f, axis=-1) for f in zip(*found))
    offsets, weights = rule
    names = list(low)
    grid = np.meshgrid(*[np.arange(len(offsets))] * len(names), indexing='ij')
    picks, weight = [g.ravel() for g in grid], 1.0
    for pick in picks:
        weight = weight * weights[pick]
    places = {n: ((low[n] + high[n]) / 2)[:, None] + (high[n] - low[n])[:, None] * offsets[pick] for n, pick in zip(names, picks)}
    environment = {**{k: v[:, None] if np.ndim(v) else v for k, v in data.items()}, **places}
    shape = (len(low[names[0]]), len(weight))
    values = np.stack([np.broadcast_to(np.asarray(evaluate(e, environment), dtype=float), shape) for e in expressions])
    return values @ weight, np.max(values, axis=2) - np.min(values, axis=2)


@lru_cache(maxsize=256)
def _prepared(expression, names):
    joined, cuts = _cuts(gathered(steps(expression)), names)
    return joined, slopes_of(joined, names), cuts


def _cuts(expression, names):
    """(the expression with a name for each sign of an argument that is a straight line along one coordinate, [(name, argument, coordinate, slope)]).

    The name is 1 on one side of the place where the argument is zero and -1 on the other. An argument may contain the names before it.
    """
    places, cuts, left = {symbol(n) for n in names}, [], set()
    while True:
        inner = [a for a in expression.atoms(sp.Abs, sp.sign) if a not in left and places & a.free_symbols]
        inner = [a for a in inner if not any(places & b.free_symbols for b in a.args[0].atoms(sp.Abs, sp.sign))]
        if not inner:
            return expression, tuple(cuts)
        part = min(inner, key=str)
        argument, along = part.args[0], places & part.args[0].free_symbols
        slope = sp.expand(sp.diff(argument, next(iter(along)))) if len(along) == 1 else None
        if slope is None or slope == 0 or places & slope.free_symbols or slope.has(sp.Derivative):
            left.add(part)
            continue
        name = 'side of ' + str(argument)
        if name not in [c[0] for c in cuts]:
            cuts.append((name, argument, next(iter(along)).name, slope))
        expression = expression.xreplace({part: symbol(name) * (1 if part.func is sp.sign else argument)})


def _cut(cuts, environment, low, high):
    """(cell, part of it, lower ends, upper ends, {name: 1 or -1}) of the pieces that the places of the cuts make of each cell."""
    count = len(next(iter(low.values())))
    cell, part, first, last, sides = np.arange(count), np.ones(count), dict(low), dict(high), {}
    for name, argument, axis, slope in cuts:
        def value(expression):
            data = {**{k: v[cell] if np.ndim(v) else v for k, v in environment.items()}, **sides, axis: (first[axis] + last[axis]) / 2}
            return np.broadcast_to(np.asarray(evaluate(expression, data), dtype=float), cell.shape)
        middle, size = (first[axis] + last[axis]) / 2, last[axis] - first[axis]
        rate = value(slope)
        away = value(argument) / rate
        place = middle - away
        # A place that differs from the end of a piece by the rounding of both is that end.
        near = np.maximum(TINIEST * (high[axis] - low[axis])[cell], 16 * np.finfo(float).eps * (np.abs(middle) + np.abs(place) + size))
        inside = (place > first[axis] + near) & (place < last[axis] - near)
        if np.any(inside):
            share = (place - first[axis])[inside] / size[inside]
            part = np.concatenate([np.where(inside, part * np.where(inside, (place - first[axis]) / size, 1.0), part), part[inside] * (1 - share)])
            cell, sides = np.concatenate([cell, cell[inside]]), {n: np.concatenate([v, v[inside]]) for n, v in sides.items()}
            begins = {n: np.concatenate([v, place[inside] if n == axis else v[inside]]) for n, v in first.items()}
            last = {n: np.concatenate([np.where(inside, place, v) if n == axis else v, v[inside]]) for n, v in last.items()}
            first = begins
        sides[name] = np.sign(value(argument))
    return cell, part, first, last, sides


def turns_inside(expression, environment, low, high):
    """[(coordinate, places)] inside the cells where an absolute value or a sign turns, when its argument is a straight line along one coordinate."""
    found, (_, _, cuts) = [], _prepared(expression, tuple(low))
    if cuts:
        with np.errstate(all='ignore'):
            cell, _, first, _, _ = _cut(cuts, environment, low, high)
        for name in low:
            inside = first[name] > low[name][cell]
            if np.any(inside):
                found.append((name, np.unique(first[name][inside])))
    return found


def _halves(expressions, slopes, data, left, urgency, cell, part, first, last, marks, whole):
    """The pieces that are ``left``, each cut in two along the coordinate by which its most urgent expression changes most. ``whole``: the size of the places."""
    choice, moving = np.zeros(int(np.sum(left)), dtype=int), list(first)
    if len(moving) > 1:
        rows = {k: v[left] if np.ndim(v) else v for k, v in data.items()}
        worst = np.argmax(urgency[:, left], axis=0)
        reach = []
        for n in moving:
            alone = {**rows, **{o: (first[o][left], last[o][left]) if o == n else ((first[o][left] + last[o][left]) / 2,) * 2 for o in moving}}
            found = [bounds(e, alone, s) for e, s in zip(expressions, slopes)]
            found = np.stack([np.broadcast_to(h - l, choice.shape) for l, h in found])[worst, np.arange(len(choice))]
            sides = (last[n][left] - first[n][left]) / np.where(whole[n] > 0, whole[n], 1.0)[cell[left]]
            reach.append(np.where(np.isnan(found), np.inf, found) + 0.0)
            reach[-1] = np.where(np.isinf(reach[-1]), 1e300 * sides, reach[-1])
            reach[-1] = np.where(sides > 0, reach[-1], -1.0)
        choice = np.argmax(reach, axis=0)
    begins, ends = {}, {}
    for number, n in enumerate(moving):
        a, b = first[n][left], last[n][left]
        middle = np.where(choice == number, (a + b) / 2, np.nan)
        begins[n] = np.concatenate([a, np.where(np.isnan(middle), a, middle)])
        ends[n] = np.concatenate([np.where(np.isnan(middle), b, middle), b])
    return np.tile(cell[left], 2), np.tile(part[left] / 2, 2), begins, ends, {n: np.tile(v[left], 2) for n, v in marks.items()}


def means(expressions, environment, low, high, place, body=True):
    """(expressions, places): the mean of each expression in each place.

    ``environment`` holds a value per place or one for all; ``low`` and ``high`` map each coordinate to its ends (one per
    place). The expressions share their pieces, so terms that cancel at each point also cancel in the means. With
    ``body`` a place may be left with an error that is nothing beside the mean of all of them.
    """
    count = len(next(iter(low.values())))
    result = np.empty((len(expressions), count))
    moving = [n for n in low if any(symbol(n) in e.free_symbols for e in expressions) and np.any(high[n] > low[n])]
    environment = {**environment, **{n: (low[n] + high[n]) / 2 for n in low}}
    changing = [i for i, e in enumerate(expressions) if any(symbol(n) in e.free_symbols for n in moving)]
    for i, expression in enumerate(expressions):
        if i not in changing:
            with np.errstate(all='ignore'):
                result[i] = evaluate(expression, environment)
    if not changing:
        return result
    joined, slopes, cuts = zip(*(_prepared(expressions[i], tuple(moving)) for i in changing))
    doubt = np.zeros(len(joined))
    total, sure = (np.zeros((len(joined), count)) for _ in range(2))      # ``sure``: the mean of |f| is at least this
    looks = 0
    with np.errstate(all='ignore'):
        cell, part, first, last, marks = _cut(tuple(dict.fromkeys(c for row in cuts for c in row)), environment, {n: low[n] for n in moving}, {n: high[n] for n in moving})
        while len(cell):
            check()
            looks += len(cell)
            if looks > max(MAX_PIECES, 20 * count):
                raise _sharp(place)
            data = {k: v[cell] if np.ndim(v) else v for k, v in environment.items() if k not in moving}
            data.update(marks)
            ranges = {**data, **{n: (first[n], last[n]) for n in moving}}
            limits = [bounds(e, ranges, s) for e, s in zip(joined, slopes)]
            lowest, highest = (np.stack([np.broadcast_to(l[k], cell.shape) for l in limits]) for k in (0, 1))
            width, largest = highest - lowest, np.maximum(np.abs(lowest), np.abs(highest))
            least = np.maximum(np.maximum(lowest, -highest), 0.0)
            known = sure + np.stack([np.bincount(cell, row * part, count) for row in least])
            finer, seen = _gauss(joined, data, first, last, FOUR)
            apart = np.maximum(*(np.abs(finer - _gauss(joined, data, first, last, rule)[0]) for rule in (THREE, ENDS)))
            precision = PRECISION * 100.0 ** min(looks // max(PATIENCE, 10 * count), 2)
            allowed = precision * known
            if body:
                allowed = np.maximum(allowed, (NOTHING if precision == PRECISION else precision) * known.mean(axis=1)[:, None])
            # Bounds that do not hold a value found inside them say nothing of the piece, unless the amount outside is nothing in the cell.
            room = np.maximum(ROOM * largest, allowed[:, cell])
            width = np.where((finer < lowest - room) | (finer > highest + room), np.inf, width)
            pending = np.stack([np.bincount(cell, row * part, count) for row in width])
            plain = (width <= np.maximum(SAME_SIZE * largest, AS_SEEN * seen)) & (apart <= precision * largest) | (largest < NO_NUMBER)
            done = (part < TINIEST) | np.all((plain | (width <= allowed[:, cell]) | (pending <= allowed)[:, cell] | (width == 0)) & np.isfinite(width) & np.isfinite(finer), axis=0)
            doubt += np.sum(np.where(plain, 0.0, width * part)[:, done], axis=1)
            if not np.all(doubt <= DOUBT * np.sum(known, axis=1)):         # also when it has no limit
                raise _sharp(place)
            for k in range(len(joined)):
                total[k] += np.bincount(cell[done], (finer[k] * part)[done], count)
                sure[k] += np.bincount(cell[done], (least[k] * part)[done], count)
            left = ~done
            if not np.any(left):
                break
            urgency = np.where(np.isfinite(width), width / np.where(known[:, cell] > 0, known[:, cell], 1e-300), np.inf)
            cell, part, first, last, marks = _halves(joined, slopes, data, left, urgency, cell, part, first, last, marks, {n: high[n] - low[n] for n in moving})
        result[changing] = total
    return result


def beyond(expression, environment, low, high, least, most):
    """(how far, settled), each (places,): by how much a value of the expression found inside a place is under ``least`` or over ``most``, and
    whether nothing else can be: the bounds of every piece say so, or such a value was found. A spot cannot be too thin to be found."""
    count = len(least)
    found, settled = np.zeros(count), np.ones(count, dtype=bool)
    moving = [n for n in low if symbol(n) in expression.free_symbols and np.any(high[n] > low[n])]
    environment = {**environment, **{n: (low[n] + high[n]) / 2 for n in low}}
    if not moving:
        return found, settled
    joined, slopes, cuts = _prepared(expression, tuple(moving))
    looks = 0
    with np.errstate(all='ignore'):
        cell, part, first, last, marks = _cut(cuts, environment, {n: low[n] for n in moving}, {n: high[n] for n in moving})
        while len(cell):
            check()
            data = {k: v[cell] if np.ndim(v) else v for k, v in environment.items() if k not in moving}
            data.update(marks)
            under, over = (np.broadcast_to(l, cell.shape) for l in bounds(joined, {**data, **{n: (first[n], last[n]) for n in moving}}, slopes))
            middle = np.broadcast_to(np.asarray(evaluate(joined, {**data, **{n: (first[n] + last[n]) / 2 for n in moving}}), dtype=float), cell.shape)
            away = np.nan_to_num(np.maximum(least[cell] - middle, middle - most[cell]), nan=0.0)
            np.maximum.at(found, cell, away)
            room = np.maximum(least[cell] - under, over - most[cell])
            left = ~(room <= ROOM * np.maximum(np.abs(least), np.abs(most))[cell]) & (part > TINIEST) & (found[cell] <= 0)
            looks += len(cell)
            if looks > max(MAX_LOOKS, MAX_LOOKS_EACH * count):
                settled[cell[left]] = False
                break
            cell, part, first, last, marks = _halves((joined,), (slopes,), data, left, room[None], cell, part, first, last, marks, {n: high[n] - low[n] for n in moving})
    return np.maximum(found, 0.0), settled


def nested(expression, environment, ends, inside):
    """(4, places): the means of K and 1/K, and those of 1/mean(1/K) and 1/mean(K) with the inner mean over the axes ``inside``.

    The inner means use fixed points, so the caller must compare the first two with means that miss nothing; the rest of the
    axes are cut until the bounds at each of those points leave no room for anything unseen. Not a number where that takes too long.
    """
    outside, count = [a for a in ends if a not in inside], len(next(iter(ends.values()))[0])
    k = gathered(steps(expression))
    slopes = slopes_of(k, outside)
    offsets, weights = (v / 2 for v in np.polynomial.legendre.leggauss(8 if len(inside) == 1 else 5))
    grid = np.meshgrid(*[np.arange(len(offsets))] * len(inside), indexing='ij')
    points = {a: ((ends[a][0] + ends[a][1]) / 2)[:, None] + (ends[a][1] - ends[a][0])[:, None] * offsets[g.ravel()] for a, g in zip(inside, grid)}
    inner = np.prod([weights[g.ravel()] for g in grid], axis=0)
    data = {name: np.asarray(v, dtype=float) for name, v in environment.items() if name not in ends}
    total, lost = np.zeros((4, count)), np.zeros(count, dtype=bool)
    cell, part, looks = np.arange(count), np.ones(count), 0
    first, last = ({a: ends[a][side] for a in outside} for side in (0, 1))

    def looked(rule):
        """(4, pieces) and the range of K that each point of the inner means sees."""
        offsets, weights = rule
        picks = [g.ravel() for g in np.meshgrid(*[np.arange(len(offsets))] * len(outside), indexing='ij')]
        weight = np.prod([weights[p] for p in picks], axis=0)
        places = {a: (((first[a] + last[a]) / 2)[:, None] + (last[a] - first[a])[:, None] * offsets[p])[:, None, :] for a, p in zip(outside, picks)}
        values = {**{n: v[cell][:, None, None] if v.ndim else v for n, v in data.items()}, **{a: v[cell][:, :, None] for a, v in points.items()}, **places}
        values = np.broadcast_to(evaluate(k, values), (len(cell), len(inner), len(weight)))
        mean, resistance = (np.einsum('j,ijk->ik', inner, v) for v in (values, 1 / values))
        return np.stack([mean, resistance, 1 / resistance, 1 / mean]) @ weight, np.min(values, axis=2), np.max(values, axis=2)

    def width(ranges):
        low, high = bounds(k, {**{n: v[cell][:, None] if v.ndim else v for n, v in data.items()}, **{a: v[cell] for a, v in points.items()}, **ranges}, slopes)
        return np.broadcast_to(low, (len(cell), len(inner))), np.broadcast_to(high, (len(cell), len(inner)))
    with np.errstate(all='ignore'):
        while len(cell):
            check()
            looks += len(cell)
            if looks > MAX_NESTED:
                lost[cell] = True
                break
            whole = {a: (first[a][:, None], last[a][:, None]) for a in outside}
            low, high = width(whole)
            finer, lowest, highest = looked(FOUR)
            seen, room = highest - lowest, ROOM * np.abs(high)
            high = np.where((lowest < low - room) | (highest > high + room), np.inf, high)
            near = np.all(np.maximum(*(np.abs(finer - looked(rule)[0]) for rule in (THREE, ENDS))) <= ROUGH * np.abs(finer), axis=0)
            small = np.all((high - low) <= np.maximum(SAME_SIZE * np.abs(low), AS_SEEN * seen), axis=1)
            done = near & small & np.all(np.isfinite(finer), axis=0) | (np.max(np.where(low > 0, high / low, np.inf), axis=1) * part < ROUGH)
            for row, more in zip(total, finer * part):
                row += np.bincount(cell[done], more[done], count)
            left = ~done
            choice = np.zeros(len(cell), dtype=int)
            if len(outside) > 1:
                rest = []
                for a in outside:
                    low, high = width({**{o: (sum(whole[o]) / 2,) * 2 for o in outside}, a: whole[a]})
                    rest.append(np.nan_to_num(np.max(high - low, axis=1), nan=np.inf) + 1e-300 * (last[a] - first[a]))
                choice = np.argmax(rest, axis=0)
            cell, part = np.tile(cell[left], 2), np.tile(part[left] / 2, 2)
            for n, a in enumerate(outside):
                start, end = first[a][left], last[a][left]
                middle, cut = (start + end) / 2, choice[left] == n
                first[a], last[a] = np.concatenate([start, np.where(cut, middle, start)]), np.concatenate([np.where(cut, middle, end), end])
    return np.where(lost, np.nan, total)
