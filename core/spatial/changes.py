"""What sources and given amounts do in time: where they turn, and how far a step may go without jumping over a change.

Both answers are bounds over a whole interval of time (interval arithmetic),
because the rate at one instant says nothing of what happens later: a pulse
is flat at its centre.
"""
import numpy as np
import sympy as sp
from scipy.optimize import brentq

from .errors import SpatialError
from .expressions import evaluate, fixed, gathered, steps, symbol
from .means import bounds, slopes_of

SAME = 1e-12            # of the duration: instants nearer than this are one
FOLLOWED = 1e-7         # of the duration: what lies between two turns nearer than this is lost in the digits of the instants
MAX_TURNS = 500
MAX_LOOKS = 20_000      # intervals examined to find the turns of one expression
CUTS = 10               # halvings of a cell to see whether a step passes over a change in some part of it
NOTHING_LEFT = -745.0   # the exponential of less than this is zero
AWAY = 1e10             # times its least value: from there on, what a denominator divides is nothing


def closer(expression, rate, environment, time, begins, ends):
    """``bounds`` in an interval of time, narrowed with the value in the middle and the bounds of the rate."""
    low, high = bounds(expression, {**environment, time: (begins, ends)})
    slowest, fastest = bounds(rate, {**environment, time: (begins, ends)})
    middle, half = evaluate(expression, {**environment, time: (begins + ends) / 2}), (ends - begins) / 2
    reach = half * np.maximum(np.abs(slowest), np.abs(fastest))
    known = np.isfinite(middle) & np.isfinite(reach)
    return np.where(known, np.maximum(low, middle - reach), low), np.where(known, np.minimum(high, middle + reach), high)


class Turns:
    """Each abs(a) of an expression that depends on time, written as s a with a sign s that is fixed between two turns.

    So a source that starts, stops or bends is smooth inside each step, and its two sides are never mixed.
    """

    def __init__(self, time):
        self.time, self.arguments = time, {}

    def without(self, expression):
        """The same expression with signs in the place of the absolute values."""
        t, kept = symbol(self.time), {}
        expression = steps(expression)
        while True:
            inner = [a for a in expression.atoms(sp.Abs, sp.sign) if t in a.free_symbols and not any(t in b.free_symbols for b in a.args[0].atoms(sp.Abs, sp.sign))]
            if not inner:
                break
            part = min(inner, key=str)
            name = next((n for n, a in self.arguments.items() if a == part.args[0]), None) or 'sign of change ' + str(len(self.arguments) + 1)
            self.arguments[name] = part.args[0]
            # A root of abs(a) keeps it: s a is a rounding below zero at the turn.
            for root in [p for p in expression.atoms(sp.Pow) if p.exp.is_number and not p.exp.is_Integer and p.base.has(part)]:
                kept[sp.Dummy(real=True)] = root
                expression = expression.xreplace({root: next(reversed(kept))})
            expression = expression.xreplace({part: symbol(name) if part.func is sp.sign else symbol(name) * part.args[0]})
        while kept:
            name, root = kept.popitem()
            expression = expression.xreplace({name: root})
        return expression

    def move(self, expression):
        """Whether an expression without absolute values changes with time: by itself, or because one of its signs does."""
        return any(s.name == self.time or s.name in self.arguments for s in expression.free_symbols)

    def signs(self, environment, inside):
        """The value of each sign in the interval that contains the instant ``inside``."""
        found = dict(environment)
        for name, argument in self.arguments.items():
            found[name] = np.where(np.asarray(evaluate(argument, {**found, self.time: inside})) < 0, -1.0, 1.0)
        return found

    def instants(self, environments, begins, ends):
        """Every instant between ``begins`` and ``ends`` where an argument passes through zero, for the data of any region."""
        # Turns that differ by the rounding of the instants are one. Those that are only near bound something, and it is not left out in silence.
        found, near = set(), 32 * np.finfo(float).eps * max(abs(begins), abs(ends))
        for environment in environments:
            stops = [begins, ends]
            for argument in self.arguments.values():
                rate, more = sp.diff(argument, symbol(self.time)), []
                for low, high in zip(stops, stops[1:]):
                    more += self._zeros(argument, rate, self.signs(environment, (low + high) / 2), low, high, near)
                stops = self._apart([*stops, *more], near)
            found.update(stops[1:-1])
        found = self._apart([begins, *found, ends], near)[1:-1]
        if found and min(b - a for a, b in zip([begins, *found], [*found, ends])) < FOLLOWED * (ends - begins):
            raise SpatialError('too_short_change', 'time', 'A source or a given amount turns abruptly twice, or next to the start or the end, in less than ' + format(FOLLOWED * (ends - begins), '.2g')
                               + ' s. Next to a duration of ' + format(ends - begins, '.6g') + ' s this cannot be followed. Use a shorter duration, or give what it supplies in a longer time.')
        if len(found) > MAX_TURNS:
            raise SpatialError('too_many_changes', 'time', 'The sources and given amounts turn abruptly at more than ' + str(MAX_TURNS) + ' instants of this duration. Use a shorter duration.')
        return found

    @staticmethod
    def _apart(values, near):
        first, last, kept = min(values), max(values), []
        for value in sorted(values):
            if value == first or value - (kept[-1] if kept else first) > near and last - value > near:
                kept += [value] if value not in kept else []
        return [*kept, last]

    def _zeros(self, argument, rate, environment, low, high, near):
        value = lambda at: float(evaluate(argument, {**environment, self.time: at}))
        found, rows, looks, start, end = [], [(low, high)], 0, low, high
        while rows:
            first, last = rows.pop()
            looks += 1
            if looks > MAX_LOOKS:
                raise SpatialError('too_many_changes', 'time', 'The instants at which a source or a given amount turns abruptly could not be separated. Use a shorter duration or a simpler expression.')
            lowest, highest = closer(argument, rate, environment, self.time, first, last)
            if lowest > 0 or highest < 0:
                continue
            slowest, fastest = bounds(rate, {**environment, self.time: (first, last)})
            if slowest == fastest == 0:
                continue                    # the same value all along
            if last - first <= max(near, SAME * (end - start)):
                found.append((first + last) / 2)
            elif slowest > 0 or fastest < 0:
                a, b = value(first), value(last)
                if a * b < 0:
                    found.append(brentq(value, first, last, xtol=near / 8, rtol=8.9e-16))
                elif a == 0 or b == 0:
                    found.append(first if a == 0 else last)
            else:
                rows += [(first, (first + last) / 2), ((first + last) / 2, last)]
        return found


class Watch:
    """Whether a step may go from one instant to another without passing over a change of ``expression``.

    A function f(a) changes while a is of the order of one, and far from there it is flat or grows for everyone to see.
    A quotient or a root changes as its base does; a root only hides something where its base turns.
    """

    def __init__(self, expression, time, axes=()):
        t, self.time, self.axes, self.rows = symbol(time), time, tuple(axes), []
        for part in sp.preorder_traversal(gathered(expression)):
            if t not in part.free_symbols or not (part.is_Function or part.is_Pow) or part.func in (sp.Abs, sp.sign):
                continue
            if part.is_Pow and t in part.exp.free_symbols:
                self._add('exponential', part.exp * sp.log(part.base), t)
            elif part.is_Pow and not part.exp.is_number:        # one exponent for each region
                self._add('exponential', part.exp * sp.log(part.base), t)
                self._add('root', part.base, t)
            elif part.is_Pow:
                if -1 < part.exp < 0:
                    self._add('exponential', part.exp * sp.log(part.base), t)
                elif not (part.exp.is_Integer and part.exp.is_positive):      # a whole power hides nothing: its base is looked at by itself
                    self._add('root' if part.exp.is_positive else 'ratio', part.base, t)
            elif part.func is sp.log:
                self._add('function', part, t)
            else:
                self._add('wave' if part.func in (sp.sin, sp.cos, sp.tan) else 'exponential' if part.func is sp.exp else 'function', part.args[0], t)

    def _add(self, kind, argument, t):
        places = [a for a in self.axes if symbol(a) in argument.free_symbols]
        rate = sp.diff(argument, t)
        row = (kind, argument, rate, slopes_of(argument, [self.time, *places]) if places else None)
        if row not in self.rows:
            self.rows.append(row)

    def _limits(self, argument, rate, slopes, environment, begins, ends):
        """(lowest, highest, how much it changes at one place)."""
        if slopes is None:
            low, high = closer(argument, rate, environment, self.time, begins, ends)
            return low, high, high - low
        ranges = {**environment, self.time: (begins, ends)}
        low, high = bounds(argument, ranges, slopes)
        slowest, fastest = bounds(rate, ranges)
        return low, high, np.minimum((ends - begins) * np.maximum(np.abs(slowest), np.abs(fastest)), high - low)

    def allows(self, prepared, begins, ends):
        for row in prepared:
            environment = row[4]
            for cut in range(CUTS + 1):
                fine = self._fine(*row[:4], environment, row[5], begins, ends)
                if np.all(fine):
                    break
                places = [n for n, v in environment.items() if isinstance(v, tuple)]
                if not places or cut == CUTS or 2 * np.size(fine) > MAX_LOOKS:
                    return False
                # The bounds over a whole cell are much wider than what happens at each of its points: look at its halves.
                name, left = places[cut % len(places)], np.ravel(~fine)
                kept = {n: tuple(e[left] if np.size(e) == left.size else e for e in v) if isinstance(v, tuple) else v[left] if np.size(v) == left.size and np.ndim(v) else v for n, v in environment.items()}
                a, b = kept[name]
                double = lambda v: np.concatenate([v, v]) if np.ndim(v) else v
                environment = {n: tuple(map(double, v)) if isinstance(v, tuple) else double(v) for n, v in kept.items()}
                environment[name] = (np.concatenate([a, (a + b) / 2]), np.concatenate([(a + b) / 2, b]))
        return True

    def _fine(self, kind, argument, rate, slopes, environment, least, begins, ends):
        with np.errstate(all='ignore'):
            low, high, width = self._limits(argument, rate, slopes, environment, begins, ends)
            nearest = np.where((low < 0) & (high > 0), 0.0, np.minimum(np.abs(low), np.abs(high)))
            same = np.isinf(low) & (low == high)
            if kind not in ('ratio', 'root'):
                return (width <= (1.0 if kind == 'wave' else 1 + 0.5 * nearest)) | same | (kind == 'exponential') & (high < NOTHING_LEFT)
            fine = (width <= nearest) | same
            fine |= (low > 0) & np.isinf(high)      # 1/a is zero there
            if kind == 'ratio':
                return fine | (nearest > AWAY * least)
            slowest, fastest = bounds(rate, {**environment, self.time: (begins, ends)})
            return fine | (slowest >= 0) | (fastest <= 0)

    def _least(self, argument, data, begins, ends):
        """The least size of the argument that is reached at some instant, so nothing beside it is taken for negligible too early."""
        data = {n: v[:, None] if np.ndim(v) else v for n, v in data.items()}
        first, last, found = np.array([[begins]]), np.array([[ends]]), np.inf
        for _ in range(4):          # each time nearer to the least of the ones before
            places = first + (last - first) * np.linspace(0, 1, 257)
            size = np.abs(evaluate(argument, {**data, self.time: places}))
            size = np.where(np.isnan(size), np.inf, size)
            size, places = np.broadcast_arrays(size, places)
            best = np.argmin(size, axis=1)[:, None]
            found = np.minimum(found, np.take_along_axis(size, best, axis=1))
            at, gap = np.take_along_axis(places, best, axis=1), (last - first) / 256
            first, last = np.maximum(begins, at - gap), np.minimum(ends, at + gap)
        return found[:, 0]

    def prepare(self, environment, spans, begins, ends):
        """The rows for the data of one interval between turns: each different set of data once, since most do not change from cell to cell.

        ``spans`` maps each coordinate to the ends of every place; a row that depends on position is bounded over the whole of them.
        """
        found, t = [], symbol(self.time)
        for kind, argument, rate, slopes in self.rows:
            if slopes is not None:
                data = {n: v for n, v in {**environment, **spans}.items() if symbol(n) in argument.free_symbols}
                least = np.inf      # the least value beside this one is not known for each place, so nothing is left out
                found.append((kind, argument, rate, slopes, data, least))
                continue
            names = sorted({s.name for s in argument.free_symbols | rate.free_symbols} - {self.time})
            values = [np.asarray(environment[n], dtype=float) for n in names]
            data = dict(zip(names, values))
            if any(v.ndim for v in values):
                table = np.unique(np.stack(np.broadcast_arrays(*values), axis=1), axis=0)
                data = {n: table[:, k] for k, n in enumerate(names)}
            with np.errstate(all='ignore'):
                least = self._least(argument, data, begins, ends) if kind == 'ratio' else np.inf
            (first, some), (second, more) = fixed(argument, data, t), fixed(rate, data, t)
            second = second.xreplace({symbol(n): symbol('rate ' + n) for n in more})
            found.append((kind, first, second, None, {**some, **{'rate ' + n: v for n, v in more.items()}}, least))
        return found
