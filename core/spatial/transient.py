"""The discrete balances of ``finite_volume`` advanced in time, with the amounts that cross every side.

The method has five implicit stages with one matrix, order four with an error
of order three, and damps completely what is faster than the step (SDIRK of
Hairer and Wanner, Solving Ordinary Differential Equations II, table 6.5). It
advances from one instant to the next without earlier values, so what a step
stores is the same weighted sum of stage flows that is counted at the sides:
the balance of every cell closes in every step, whatever the size of the step.

Steps are the interval between two results divided by a power of two. The
results are therefore exact instants of the calculation, never interpolated,
and a few factorizations serve many steps.
"""
import math
from collections import OrderedDict
from dataclasses import dataclass, replace

import numpy as np

from core.cancellation import check

from . import linear
from .errors import SpatialError
from .finite_volume import Solution, System, _exchange

GAMMA = 1 / 4
STAGES = np.array([[1 / 4, 0, 0, 0, 0], [1 / 2, 1 / 4, 0, 0, 0], [17 / 50, -1 / 25, 1 / 4, 0, 0], [371 / 1360, -137 / 2720, 15 / 544, 1 / 4, 0], [25 / 24, -49 / 48, 125 / 16, -85 / 12, 1 / 4]])
WEIGHTS = STAGES[-1]        # the last stage is the end of the step
ERROR = WEIGHTS - np.array([59 / 48, -17 / 96, 225 / 32, -85 / 12, 0])
PLACES = STAGES.sum(axis=1)
FINEST = 60                 # an interval is divided by 2^60 at most
KEPT, TOGETHER = 4, 1_000   # factorizations in memory, and the MB that they may take together; the one in use is always kept
SERVED = 20                 # solutions that each matrix is prepared for. It serves 50 to 100, but what a cell stores makes them two to three times cheaper for the iteration than those of a steady problem
MAX_WORK = 2e8              # steps times unknowns
CORRECTIONS = 4             # of each stage
LOOKS, SHARES = (np.polynomial.legendre.leggauss(8)[k] / 2 + (0.5, 0)[k] for k in (0, 1))      # places of a step where the supply is looked at apart from the stages
SAME = 1e-12                 # of the duration: a turn nearer than this to a result is at that result
GROUPS, HIGHEST = 10, 30.0  # of waves inside a cell: a spot as thin as a thousandth of it is 30 times higher than its spread
SMALLEST = 1e-280         # a row of smaller numbers has no digits left to check: they end at 1e-308, far from a side that has just changed
TINY = 1e-12                # of what the largest supply would make in the whole duration: a field that is still smaller has not begun to change
ROUNDED = 1e-5              # with the 1e-9 that a balance may fail by, 1e-14 of the flows that it is made of: their rounding
CLOSED = 1e-13              # imbalance of a cell, relative to all that is exchanged, that needs no correction


@dataclass(frozen=True)
class Forcing:
    """Sources and given amounts that change with time by themselves."""
    supplies: object            # (instant, inside) -> (source, gamma), as they are in the interval that contains the instant ``inside``
    turns: tuple = ()           # instants where they turn abruptly: a step ends at each one
    ahead: object = lambda instants, inside: None   # told all the instants of a step before they are asked for
    allows: object = lambda begins, ends: True      # whether a step may go from one instant to the other
    peaks: tuple = ()           # instants at which each of them is about its largest
    spreads: object = None      # (instant, inside) -> (7, m, cells and faces): their size, how large they are inside a cell where they change much, their mean, their spread, their ends in each cell and how far they go and come back there


@dataclass(frozen=True)
class Frame:
    """The body at one instant, and what happened since the start."""
    solution: Solution
    storing: np.ndarray = None      # (m, n): rate at which each cell stores
    stored: np.ndarray = None       # (m,): since the start
    made: np.ndarray = None         # (m,)
    left: np.ndarray = None         # (m, sides)
    within: np.ndarray = None       # (m, n): about how far the field is, somewhere inside each cell, from the value of the cell, because of data that change there. None without such data


@dataclass(frozen=True)
class Record:
    steps: int
    rejected: int
    smallest: float
    largest: float
    residual: float             # worst componentwise backward error of the linear systems
    balance: np.ndarray         # (m,): worst step, relative to all that is exchanged in it
    cell_balance: np.ndarray    # (m,): worst cell of the worst step
    accumulated: np.ndarray     # (m,): stored + left - made at the end, relative to their size
    limits: tuple               # per field: lowest and highest value of the start and the surroundings when nothing else drives it, or None
    spans: np.ndarray           # (m,): range of each field, which measures the error of a step
    path: tuple                 # (instants at which the steps begin, their sizes)
    given: tuple = None         # what the sources, and the sides with a given flux, supplied, each (2, m): by the stages, how far a finer look is from it in all the cells, and the sizes added
    highest: np.ndarray = None  # (m, cells and faces): of the sources and given amounts at any step
    uneven: np.ndarray = None   # (7, m, cells and faces): ``Forcing.spreads`` added over the time


def _growth(data):
    """The fastest rate, in 1/s, at which the reactions alone could make the fields grow or turn. It does not depend on their units."""
    if not np.any(data.reaction):
        return 0.0
    blocks = np.unique((data.reaction / data.capacity[:, None]).transpose(2, 0, 1), axis=0)
    values = np.linalg.eigvals(blocks)
    size = np.abs(values)
    noise = 1e-12 * np.max(size, axis=1, keepdims=True)      # equal rates come out as a pair that seems to turn slowly
    return float(np.max(np.where((np.real(values) > noise) | (np.abs(np.imag(values)) > 1e-4 * size), size, 0.0), initial=0.0))


class Within:
    """What data that change inside the cells leave there, which no mean shows: about how much the field differs inside each cell from its mean.

    A spot of amount a in a cell of size h is a(1 + 2 cos(2 pi x/h) + 2 cos(4 pi x/h) + ...), and diffusion takes away each wave of number k at
    the rate K (2 pi k/h)^2/C. The waves are kept in groups k = 1, 2-3, 4-7, ..., as many as the height of the spot needs. How high it is follows
    from the spread in the cell, once the slope that the cells beside it show is taken out: a smooth source leaves nothing.
    """

    def __init__(self, mesh, coefficients, fields):
        self.mesh, axes = mesh, mesh.centres.shape[1]
        self.capacity = coefficients.capacity if np.any(coefficients.capacity) else np.ones_like(coefficients.capacity)     # a steady field has none
        slowest = np.min(coefficients.diffusion, axis=0) if coefficients.diffusion.ndim == 3 else coefficients.diffusion
        waves = 2.0 ** np.arange(GROUPS)
        self.count = np.array([(4 * k - 1) ** axes - (2 * k - 1) ** axes for k in waves])
        self.rate = (2 * np.pi * waves[:, None, None] / np.max(mesh.cell_sizes, axis=1)) ** 2 * slowest / self.capacity
        self.left = np.zeros((GROUPS, fields, mesh.cells))
        low, high = mesh.owner[:mesh.inner], mesh.neighbour[:mesh.inner]
        self.sides, apart = (low, high), mesh.centres[high] - mesh.centres[low]
        self.along = np.argmax(np.abs(apart), axis=1)
        self.apart = apart[np.arange(mesh.inner), self.along]

    def _excess(self, mean, spread, ends=None):
        """(how much higher than its mean, or with ``ends`` than what the cells beside it show, how far the mean is from those of the cells beside it)."""
        (low, high), cells = self.sides, self.mesh.cells
        count = np.maximum(np.bincount(low, minlength=cells) + np.bincount(high, minlength=cells), 1)
        beside = (np.bincount(low, mean[high], cells) + np.bincount(high, mean[low], cells)) / count
        slope, linear = (mean[high] - mean[low]) / self.apart, np.zeros(cells)
        for axis in range(self.mesh.centres.shape[1]):
            some = self.along == axis
            total = np.bincount(low[some], slope[some], cells) + np.bincount(high[some], slope[some], cells)
            linear += (total / np.maximum(np.bincount(low[some], minlength=cells) + np.bincount(high[some], minlength=cells), 1) * self.mesh.cell_sizes[:, axis]) ** 2 / 12
        rest = np.sqrt(np.maximum(spread ** 2 - linear, 0.0))
        rest = np.where(rest > np.sqrt(linear), rest, 0.0)
        away = np.abs(mean - beside)
        height = np.clip(np.nan_to_num(np.sqrt(2) * rest * (rest / away), posinf=np.inf), rest, HIGHEST * rest)
        if ends is not None:        # a step between two cells is not higher than both, and it does not come back; what a smooth curve comes back is less than half of ``away``
            least, most = mean.copy(), mean.copy()
            for a, b in ((low, high), (high, low)):
                np.minimum.at(least, a, mean[b])
                np.maximum.at(most, a, mean[b])
            height = np.where(np.isnan(ends[0]), height, np.maximum(np.where(rest > 0, np.maximum(ends[1] - most, least - ends[0]), 0.0), np.maximum(ends[2] - away / 2, 0.0)))
        return height, away

    def pass_by(self, step, mean, spread, ends=None):
        """``mean``, ``spread``: (m, n), of the supplies of a step in each unit of volume and time. A step without end leaves what a steady field has."""
        self.left *= np.exp(-self.rate * step)
        self._add(mean, spread, ends, lambda group, i: np.where(self.rate[group, i] * step > 1e-9, -np.expm1(-self.rate[group, i] * step) / self.rate[group, i], step) / self.capacity[i])

    def begin(self, mean, spread, ends=None):
        """The same of the fields themselves when the time begins."""
        self._add(mean, spread, ends, lambda group, i: 1.0)

    def _add(self, mean, spread, ends, lasting):
        if not np.any(spread):
            return
        with np.errstate(all='ignore'):
            for i in range(len(mean)):
                size = max(np.max(np.abs(mean[i])), np.max(spread[i]))
                if not (size > 0 and np.isfinite(size)) or not np.any(spread[i]):
                    continue
                rest, away = self._excess(mean[i] / size, spread[i] / size, None if ends is None else ends[:, i] / size)
                for group, waves in enumerate(self.count):
                    part = np.minimum(waves * away, rest) if group < GROUPS - 1 else rest
                    rest = rest - part
                    self.left[group, i] += part * size * lasting(group, i)


class _Walk:
    def __init__(self, mesh, coefficients, start, forcing, duration=0.0):
        self.mesh, self.system, self.forcing = mesh, System(mesh, coefficients), forcing
        self.m, self.n = start.shape
        self.capacity = coefficients.capacity * mesh.volumes
        around = [self.system.surroundings(i)[1] for i in range(self.m)]
        self.reference = np.array([np.mean(np.concatenate([[row.mean()], walls])) for row, walls in zip(start, around)])
        self.values, self.start = start - self.reference[:, None], start
        self.lowest = np.array([min([row.min(), *walls]) for row, walls in zip(start, around)])
        self.highest = np.array([max([row.max(), *walls]) for row, walls in zip(start, around)])
        # Flows of the current state without the part that the sides supply, and its reactions. Each step adds its own change.
        self.flowing, self.reacting = self.system.flows(self.values), self.system.reacted(self.values)
        self.gross = self._gross()
        self.constant = np.einsum('ijn,j->in', coefficients.reaction, self.reference) * mesh.volumes
        self.free = np.array([not np.any(coefficients.source[i]) and not np.any(coefficients.reaction[i]) for i in range(self.m)])
        self.least = self._least(coefficients, duration)
        self._take(coefficients.source, coefficients.gamma)
        self.growth = _growth(coefficients)
        self.factors, self.each = OrderedDict(), 0.0        # by level, and the MB of the latest
        self.stored, self.made, self.left = np.zeros(self.m), np.zeros(self.m), np.zeros((self.m, len(mesh.parts)))
        self.turned = np.zeros(self.m)      # all that was exchanged, to compare the accumulated balance
        self.given, self.uneven = np.zeros((3, self.m, self.n + len(self.system.last))), np.zeros((7, self.m, self.n + len(self.system.last)))
        self.within = Within(mesh, coefficients, self.m) if forcing is not None and forcing.spreads is not None and mesh.cell_sizes is not None else None
        self.largest = np.zeros_like(self.uneven[0])
        self.most = self.gross.max(axis=1)       # of the flows between cells
        self.balance, self.cell_balance, self.residual = np.zeros(self.m), np.zeros(self.m), 0.0

    def _least(self, data, duration):
        """(m,): a change of each field that is nothing beside what its supplies will make of it.

        A pulse begins with a tail that grows by hundreds of orders of magnitude. Without this, a field that is zero until
        then would follow all of them with the precision that only its last values need.
        """
        size, n, volumes = np.zeros(self.m), self.n, self.mesh.volumes
        with np.errstate(divide='ignore', over='ignore'):       # what is consumed fast does not gather
            life = np.stack([np.minimum(duration, c / np.maximum(-data.reaction[i, i], 0.0)) for i, c in enumerate(data.capacity)])
        for instant in self.forcing.peaks if self.forcing is not None else ():
            source, gamma = self.forcing.supplies(instant, instant)
            for i in range(self.m):
                fixed, coefficient, supply, value = _exchange(self.mesh, replace(data, gamma=gamma), i)
                held = fixed | (coefficient > 0)
                around = np.where(fixed, value, supply / np.where(coefficient > 0, coefficient, 1.0))[held]
                entering = np.bincount(self.system.last, np.where(held, 0.0, self.system.area * np.abs(supply)), n)
                made = (np.abs(source[i]) + entering / volumes) / data.capacity[i] * life[i]
                size[i] = max([size[i], float(np.max(made)), *np.abs(around - self.reference[i])])
        for _ in range(self.m):         # what one field makes of another, and no more of it than there is
            for i in range(self.m):
                for j in range(self.m):
                    if i != j and np.any(data.reaction[i, j]):
                        passed = np.abs(data.reaction[i, j]) / data.capacity[i] * np.minimum(life[i], life[j])
                        size[i] = max(size[i], float(np.max(passed)) * size[j])
        return TINY * size

    def _take(self, source, gamma):
        """Sources and given amounts of the sides at one instant."""
        if gamma is not self.system.data.gamma:
            self.system.follow(gamma)
        self.supplied = self.system.supplied(self.reference)
        self.source = source * self.mesh.volumes + self.constant
        self.pure = np.zeros((self.m, self.n + len(self.system.last)))
        self.pure[:, :self.n] = source * self.mesh.volumes
        for i in range(self.m):
            held, walls = self.system.surroundings(i)
            if walls.size:
                self.lowest[i], self.highest[i] = min(self.lowest[i], walls.min()), max(self.highest[i], walls.max())
            self.pure[i, self.n:] = np.where(held, 0.0, self.system.area * self.system.sides[i][2])
            self.free[i] &= not np.any(source[i]) and not np.any(self.system.sides[i][2][~held])

    def _supply(self):
        """(m, n): what the sources and the sides give to each cell by themselves."""
        return self.source + np.stack([np.bincount(self.system.last, row, self.n) for row in self.supplied])

    def _gross(self):
        """(m, n): the flows of each cell before what enters cancels what leaves. Their rounding is the least imbalance possible."""
        n, system = self.n, self.system
        rows = []
        for i, row in enumerate(np.abs(self.values)):
            through = system.conductance[i] * (row[system.low] + row[system.high])
            rows.append(np.bincount(system.low, through, n) + np.bincount(system.high, through, n) + np.bincount(system.last, system.area * system.exchange[i] * row[system.last], n))
        return np.stack(rows)

    def _factor(self, level, step):
        """The matrix of a stage and its factorization."""
        if level not in self.factors:
            matrix = self.system.matrix(self.capacity / (GAMMA * step))
            # The oldest ones leave before the new one takes memory. They are not refreshed for it: the groups of another
            # step cost the iteration more, over the many solutions of each matrix, than making them again.
            while self.factors and (len(self.factors) >= KEPT or sum(solver.memory for _, solver in self.factors.values()) + self.each > TOGETHER):
                self.factors.popitem(last=False)
            solver = linear.factorize(matrix, solutions=SERVED)
            self.factors[level], self.each = (matrix, solver), solver.memory
            check()
        self.factors.move_to_end(level)
        return self.factors[level]

    def _stage(self, earlier, step, matrix, invert):
        """Change of the fields since the start of the step that closes the balances of one stage: stored = made - outflow."""
        inner = self.mesh.inner
        change, best = np.zeros((self.m, self.n)), np.inf
        flows, made = self.flowing.copy(), self.source + self.reacting
        flows[:, inner:] -= self.supplied
        rate = self.capacity * (change - earlier) / (GAMMA * step)
        net = made - self.system.outflow(flows) - rate
        for _ in range(CORRECTIONS):
            more = invert(net.ravel()).reshape(self.m, self.n)
            change = change + more
            flows += self.system.flows(more)
            made = made + self.system.reacted(more)
            rate = self.capacity * (change - earlier) / (GAMMA * step)
            net = made - self.system.outflow(flows) - rate
            exchanged = np.sum(np.abs(flows[:, inner:]), axis=1) + np.sum(np.abs(made), axis=1) + np.sum(np.abs(rate), axis=1)
            defect = float(np.max(np.max(np.abs(net), axis=1) / np.where(exchanged > 0, exchanged, 1.0)))
            if not defect > CLOSED or defect > best / 2:
                break
            best = defect
        size = (abs(matrix) @ np.abs(change).ravel()).reshape(self.m, self.n) + np.abs(made) + self.capacity * np.abs(earlier) / (GAMMA * step) \
            + self.gross + np.stack([np.bincount(self.system.last, row, self.n) for row in np.abs(self.supplied)])
        return change, flows, made, net, np.max(np.divide(np.abs(net), size, out=np.zeros_like(net), where=size > SMALLEST))

    def attempt(self, at, step, level, tolerance):
        """(error over the tolerance, what the step would leave) for one step."""
        matrix, invert = self._factor(level, step)
        speeds, rows, residual, supply, inside = [], [], 0.0, 0.0, at + step / 2
        given, uneven, largest = np.zeros_like(self.given), np.zeros_like(self.uneven), self.largest
        if self.forcing is not None:
            self.forcing.ahead([float(at + place * step) for place in (*LOOKS, *PLACES)], inside)
            for place, share in zip(LOOKS, SHARES):
                now = self.forcing.supplies(at + place * step, inside)
                self._take(*now)
                largest = np.maximum(largest, np.abs(np.concatenate(now, axis=1)))
                given[1] += step * share * self.pure
                given[2] += step * share * np.abs(self.pure)
                if self.forcing.spreads is not None:
                    uneven += step * share * self.forcing.spreads(at + place * step, inside)
                supply = supply + share * self._supply()
        for i, place in enumerate(PLACES):
            check()
            if self.forcing is not None:
                self._take(*self.forcing.supplies(at + place * step, inside))
                supply = supply - WEIGHTS[i] * self._supply()
                given[0] += step * WEIGHTS[i] * self.pure
            earlier = step * sum((STAGES[i, j] * speeds[j] for j in range(i)), np.zeros((self.m, self.n)))
            change, flows, made, net, found = self._stage(earlier, step, matrix, invert)
            speeds.append((change - earlier) / (GAMMA * step))
            rows.append((flows[:, self.mesh.inner:], made, net))
            residual = max(residual, found)
        error = step * sum(e * s for e, s in zip(ERROR, speeds))
        # What is faster than the step is damped in the error as it is in the solution.
        error = invert((self.capacity / (GAMMA * step) * error).ravel()).reshape(self.m, self.n)
        # What the stages took from the sources and the sides, against a finer look at them: a change between two stages is not missed.
        missed = np.abs(invert(supply.ravel() / GAMMA)).reshape(self.m, self.n) if self.forcing is not None else 0.0
        values = self.values + change
        spans = np.maximum(self.spans, np.maximum(self.highest - self.lowest, np.max(np.abs(change), axis=1)))
        spans = np.maximum(spans, np.ptp(np.concatenate([values, self.start - self.reference[:, None]], axis=1), axis=1))
        size = np.maximum(np.maximum(spans, self.least), 1e-10 * np.max(np.abs(values + self.reference[:, None]), axis=1))
        ratio = float(np.max(np.max(np.maximum(np.abs(error), missed), axis=1) / np.where(size > 0, size, 1.0))) / tolerance
        return (ratio if math.isfinite(ratio) else math.inf), (change, flows, made, rows, residual, spans, given, uneven, largest)

    def accept(self, step, found):
        change, flows, made, rows, residual, self.spans, given, uneven, self.largest = found
        self.given += given
        self.uneven += uneven
        if self.within is not None:
            self.within.pass_by(step, uneven[2, :, :self.n] / step, uneven[3, :, :self.n] / step, uneven[4:, :, :self.n] / step)
        self.values = self.values + change
        self.flowing += self.system.flows(change)
        self.reacting = self.reacting + self.system.reacted(change)
        self.gross = self._gross()
        self.most = np.maximum(self.most, self.gross.max(axis=1))
        left = step * sum(b * row[0] for b, row in zip(WEIGHTS, rows))
        produced = step * sum(b * row[1] for b, row in zip(WEIGHTS, rows))
        defect = step * sum(b * row[2] for b, row in zip(WEIGHTS, rows))
        stored = self.capacity * change
        exchanged = np.sum(np.abs(left), axis=1) + np.sum(np.abs(produced), axis=1) + np.sum(np.abs(stored), axis=1)
        # Near equilibrium the flows cancel: what is left of them is rounding of what they would be one by one.
        gross = np.stack([np.sum(self.system.area * e * np.abs(row[self.system.last])) for e, row in zip(self.system.exchange, self.values)]) + np.sum(np.abs(self.supplied), axis=1)
        # A closed body that has settled exchanges nothing, and the flows between its cells still carry the rounding of the largest that they were.
        scale = np.maximum(exchanged, ROUNDED * step * np.maximum(gross, self.most))
        self.turned += scale
        scale = np.where(scale > 0, scale, 1.0)
        self.balance = np.maximum(self.balance, np.abs(stored.sum(axis=1) + left.sum(axis=1) - produced.sum(axis=1)) / scale)
        self.cell_balance = np.maximum(self.cell_balance, np.max(np.abs(defect), axis=1) / scale)
        self.residual = max(self.residual, residual)
        self.stored += stored.sum(axis=1)
        self.made += produced.sum(axis=1)
        self.left += np.stack([np.bincount(self.mesh.part, row, len(self.mesh.parts)) for row in left])
        self.flows, self.producing = flows, made

    def frame(self):
        leaving = self.flows[:, self.mesh.inner:]
        storing = self.producing - self.system.outflow(self.flows)
        values = self.values + self.reference[:, None]
        return Frame(Solution(values, self.flows, self.system.walls(values, leaving), self.producing, self.residual, self.balance, self.cell_balance, (None,) * self.m),
                     storing, self.stored.copy(), self.made.copy(), self.left.copy(), None if self.within is None else self.within.left.sum(axis=0))

    def begin(self):
        """The rates at the start, before any step."""
        self.flows, self.producing = self.flowing.copy(), self.source + self.reacting
        self.flows[:, self.mesh.inner:] -= self.supplied
        self.spans = np.maximum(self.highest - self.lowest, np.ptp(self.start, axis=1))


def _supplied(given, cells):
    """(3, 2, m) from the counts of every cell and face. Differences are added without their signs: a source may have a total of zero."""
    rows = given[0], np.abs(given[0] - given[1]), given[2]
    return tuple(np.stack([row[:, part].sum(axis=1) for part in (slice(cells), slice(cells, None))]) for row in rows)


def march(mesh, coefficients, start, instants, tolerance, keep, forcing=None, longest=None, watch=None):
    """Advance the fields from ``start`` and call ``keep(number, Frame)`` at each instant. Returns the Record.

    ``forcing`` is needed when sources or given amounts change with time and ``longest(t)`` limits the steps further.
    ``tolerance`` is the error of one step, relative to the range of each field. ``watch(t, walk)`` is called after each step.
    """
    walk = _Walk(mesh, coefficients, start, forcing, instants[-1] - instants[0])
    walk.begin()
    keep(0, walk.frame())
    results = {float(t): number for number, t in enumerate(instants)}
    near = SAME * (instants[-1] - instants[0])
    stops = sorted({*results, *(t for t in (forcing.turns if forcing else ()) if min(abs(t - r) for r in results) > near)})
    steps, rejected, sizes, places, level, before = 0, 0, [], [], 0, None
    for begins, ends in zip(stops, stops[1:]):
        interval, place, whole = ends - begins, 0, 2 ** FINEST
        if before is not None and not math.isclose(before, interval, rel_tol=1e-12):
            walk.factors, level = OrderedDict(), min(max(0, math.ceil(level + math.log2(interval / before))), FINEST // 2)
        before = interval
        while place < whole:
            at = begins + interval * (place / whole)
            limit = min(longest(at) if longest else math.inf, 0.5 / walk.growth if walk.growth else math.inf)
            if limit < interval:
                level = max(level, math.ceil(math.log2(interval / limit) - 1e-9))
            # A step of level k starts at a multiple of its own size, so it always reaches the end of the interval exactly.
            while level < FINEST and (place % (whole >> level) or forcing and not forcing.allows(at, at + interval / 2 ** level)):
                level += 1
            if level > FINEST - 8:
                raise SpatialError('step_too_small', 'spatial', 'At t = ' + format(at, '.6g') + ' s the field, a source or a given amount changes too fast to be followed with this tolerance.')
            step = interval / 2 ** level
            error, found = walk.attempt(at, step, level, tolerance)
            steps += error <= 1
            if (steps + rejected) * start.size > MAX_WORK:
                raise SpatialError('too_many_steps', 'time', 'The calculation needs more than ' + format(int(MAX_WORK / start.size), ',') + ' steps on this mesh and only reached t = ' + format(at, '.6g')
                                   + ' s. Use fewer cells, a shorter duration or a larger tolerance.')
            wanted = math.log2(max(0.9 * max(error, 1e-8) ** -0.25, 1e-3)) if math.isfinite(error) else -4
            if error > 1:
                rejected += 1
                level += max(1, math.ceil(-wanted))
                continue
            walk.accept(step, found)
            sizes.append(step)
            places.append(at)
            place += whole >> level
            if watch is not None:
                watch(ends if place == whole else at + step, walk)
            level = max(0, level - max(0, math.floor(wanted))) if wanted >= 1 else level
        if ends in results:
            keep(results[ends], walk.frame())
    turned = np.where(walk.turned > 0, walk.turned, 1.0)
    limits = tuple((float(low), float(high)) if free else None for low, high, free in zip(walk.lowest, walk.highest, walk.free))
    return Record(steps, rejected, min(sizes), max(sizes), float(walk.residual), walk.balance, walk.cell_balance, np.abs(walk.stored + walk.left.sum(axis=1) - walk.made) / turned, limits, walk.spans,
                  (np.array(places), np.array(sizes)), _supplied(walk.given, walk.n), walk.largest, walk.uneven)
