"""Data that reach inside a cell values that neither the cell nor those around it show.

A result gives the mean of each cell. Where a datum has a spot thinner than the cell, its amount is in that mean, and its peak is not in
any number of the result. This is told from the datum alone: what it does to the field is not predicted.
"""

import numpy as np
from sympy import Integer

from .errors import SpatialError
from .expressions import symbol
from .means import beyond

UNSEEN = 0.05            # of the size of the datum there: how far beyond the means around it a value inside a cell may be
NOTHING_THERE = 1e-6    # of the largest mean of the datum: a smaller one is the tail of something else
TAIL = 1e-200            # the means of smaller numbers are written as zero
ROUNDING = 1e-9         # of the mean of a start or a given value: less is not a difference
BENDS = 1.5             # times what the means bend: how far from their line a smooth datum, or a step, may be
INTERVALS, MOMENTS = 16, 8      # between turns, and of the whole time, in which a datum that changes with time is looked at
MORE, TRIES = 1.25, 60  # steps by which the largest value of one cell is looked for


def _shown(means, widths, halves):
    """(lowest, highest) that the means show in each place: its own, those of the places around it, and the line through them up to an end of the body,
    all with the curve of a parabola through three of them, which a smooth hill has between its means.
    ``halves``: for an axis with one place, the means of its two halves."""
    low, high = means, means
    for axis, width in enumerate(widths):
        if len(width) == 1:
            reach = np.abs(halves[axis][1] - halves[axis][0]).reshape(means.shape)
            low, high = low - reach, high + reach
            continue
        rows, curve = [], 0.0
        if len(width) > 2:
            bend = np.abs(np.diff(np.moveaxis(means, axis, 0), 2, axis=0))
            curve = np.moveaxis(np.concatenate([2 * bend[:1], bend, 2 * bend[-1:]]), 0, axis) / 6
        for values, pick in ((np.moveaxis(low, axis, 0), np.minimum), (np.moveaxis(high, axis, 0), np.maximum)):
            first, last = (values[a] + (values[a] - values[b]) * width[a] / (width[a] + width[b]) for a, b in ((0, 1), (-1, -2)))
            whole = np.concatenate([pick(first, values[0])[None], values, pick(last, values[-1])[None]])
            rows.append(np.moveaxis(pick(pick(whole[:-2], whole[1:-1]), whole[2:]), 0, axis))
        low, high = rows[0] - curve, rows[1] + curve
    return low, high


def _line(means, centres):
    """(slopes (axes, *places), room): the line through the means of the places beside each one, and how far from it a smooth datum, or a step, may
    be: what the means bend there. None with fewer than three places along a coordinate, where nothing tells a bend."""
    if min(means.shape) < 3:
        return None
    slopes, room = [], np.zeros(means.shape)

    def around(values, axis):
        """The largest of each place and the two beside it."""
        whole = np.pad(values, [(1, 1) if n == axis else (0, 0) for n in range(values.ndim)], mode='edge')
        cut = lambda a, b: np.take(whole, range(a, whole.shape[axis] - b), axis)
        return np.maximum(np.maximum(cut(0, 2), cut(1, 1)), cut(2, 0))
    for axis, place in enumerate(centres):
        slopes.append(np.gradient(means, place, axis=axis))
        ends = np.diff(np.moveaxis(means, axis, 0), axis=0)
        bend = np.zeros((len(place), *ends.shape[1:]))
        step = np.diff(place).reshape([-1] + [1] * (means.ndim - 1))
        bend[1:-1] = np.abs(np.diff(ends / step, axis=0)) * np.maximum(step[1:], step[:-1])
        bend[0], bend[-1] = bend[1], bend[-2]
        bend = around(bend, 0)
        bend[[0, -1]] *= 2      # at an end the slope is that of one side alone
        room += np.moveaxis(bend, 0, axis)
        for other in range(axis):
            mixed = np.abs(np.diff(np.diff(means, axis=axis), axis=other))
            whole = np.pad(mixed, [(0, 1) if n in (axis, other) else (0, 0) for n in range(means.ndim)], mode='edge')
            room += around(around(whole, axis), other)
    return np.stack(slopes), BENDS * room


def _further(data, expression, environment, centres, sizes, widths, along, means, zero, path):
    """How many times its size there a datum goes beyond what the means show inside some place: 0.0 where it does not, infinite where that cannot be settled.

    ``along``: the coordinates of ``widths``. Where there is a ``zero``, the size is what the datum differs from it, and not less than half of its range."""
    axes, shape, count = data.problem.axes, tuple(map(len, widths)), len(centres)
    halves, means = {}, np.asarray(means, dtype=float)
    for axis, width in enumerate(widths):
        if len(width) == 1:
            n = along[axis]
            box = sizes.copy()
            box[:, n] /= 2
            halves[axis] = [data.means([expression], environment, centres + side * np.eye(len(axes))[n] * box[:, n:n + 1] / 2, box, path)[0] for side in (-1, 1)]
    low, high = (v.ravel() for v in _shown(means.reshape(shape), widths, halves))
    size = np.maximum(np.maximum(np.abs(low), np.abs(high)), NOTHING_THERE * np.max(np.abs(means)))
    if zero is not None:
        size = np.maximum(np.maximum(np.abs(low - zero), np.abs(high - zero)), max(np.ptp(means) / 2, ROUNDING * abs(zero)))
    names = {s.name for s in expression.free_symbols}
    used, rows = [n for n, a in enumerate(axes) if a in names], {k: v for k, v in environment.items() if k in names and k not in axes}
    varying = [k for k, v in rows.items() if np.ndim(v)]
    slopes, bends = _line(means.reshape(shape), [np.unique(centres[:, n]) for n in along]) or (None, None)
    bent = [] if slopes is None else [bends.ravel(), *(row.ravel() for row in slopes)]
    _, first = np.unique(np.column_stack([centres[:, used], sizes[:, used], low, high, size, means.ravel(), *bent, *(np.broadcast_to(rows[k], (count,)) for k in varying)]), axis=0, return_index=True)
    rows = {k: v[first] if k in varying else v for k, v in rows.items()}
    low, high, size = low[first], high[first], size[first]
    ends = [{axes[n]: centres[first, n] + side * sizes[first, n] / 2 for n in used} for side in (-1, 1)]
    room = UNSEEN * size + TAIL
    found, settled = beyond(expression, rows, *ends, low - room, high + room)
    if not np.any(found > 0) and np.all(settled) and slopes is not None:
        # A spot lower than what a slope changes from one cell to the next is seen once the slope is taken out.
        for n, slope in zip(along, slopes):
            if n in used:
                middle, rate = 'middle along ' + axes[n], 'slope along ' + axes[n]
                rows.update({middle: centres[first, n], rate: slope.ravel()[first]})
                expression = expression - symbol(rate) * (symbol(axes[n]) - symbol(middle))
        varying, room = list(rows), room + bends.ravel()[first]
        low = high = means.ravel()[first]
        rows = {k: np.broadcast_to(v, low.shape) for k, v in rows.items()}
        found, settled = beyond(expression, rows, *ends, low - room, high + room)
    if not np.any(found > 0):
        return 0.0 if np.all(settled) else np.inf
    one = [int(np.argmax(np.where(found > 0, (found + room) / np.where(size > 0, size, 1.0), 0.0)))]
    rows, ends, far = {k: v[one] if k in varying else v for k, v in rows.items()}, [{a: v[one] for a, v in e.items()} for e in ends], (found + room)[one]
    for _ in range(TRIES):
        more, _ = beyond(expression, rows, *ends, low[one] - MORE * far, high[one] + MORE * far)
        if not more[0] > 0:
            break
        far = MORE * far + more
    return float(far[0] / size[one[0]]) if size[one[0]] > 0 else np.inf


def _moments(data, mesh, steps):
    """[(instant, inside)] at which the sources and the given amounts of a model in time are looked at: where each of their parts is largest, alone and beside the others."""
    begins, sizes = steps
    middles, stops, found = begins + sizes / 2, data.stops, {}
    intervals = [(a, b) for a, b in zip(stops[:-1], stops[1:])]
    for k in sorted({int(k) for k in np.linspace(0, len(intervals) - 1, INTERVALS)}):
        (a, b), inside = intervals[k], (intervals[k][0] + intervals[k][1]) / 2
        own = middles[(middles > a) & (middles < b)]
        if not len(own):
            own = np.array([inside])
        picks = {len(own) // 2}
        for parts in data.at(own[0], inside).parts(mesh, own):
            size = np.abs(parts)
            together = np.sum(size, axis=0)
            picks |= {int(np.argmax(v)) for row in size for v in (row, row / np.where(together > 0, together, 1.0))}
        found.update({float(own[n]): inside for n in picks})
    for n in np.linspace(0, len(middles) - 1, MOMENTS).astype(int):
        at = int(np.clip(np.searchsorted(stops, middles[n]), 1, len(stops) - 1))
        found.setdefault(float(middles[n]), (stops[at - 1] + stops[at]) / 2)
    return sorted(found.items())


def _between(data, expression, environment):
    """What an expression with signs is in one interval between turns: two intervals with the same answer have the same datum."""
    signs = {s: np.unique(environment[s.name]) for s in expression.free_symbols if s.name in data.turns.arguments}
    if all(len(v) == 1 for v in signs.values()):
        return expression.xreplace({s: Integer(int(v[0])) for s, v in signs.items()})
    return tuple((s.name, environment[s.name].tobytes()) for s in sorted(signs, key=str))       # a turn that is not at the same instant in every region


def unseen(data, grid, mesh, coefficients, start=None, steps=None):
    """{(field, what, side or None): how far, in times its size there} of the data of the problem with values inside some cell that no mean shows.

    ``start``: (fields, cells), the means when the time begins. ``steps``: (begins, sizes) of those of the calculation.
    """
    problem, axes, found = data.problem, [symbol(a) for a in data.problem.axes], {}
    if mesh.cell_sizes is None:
        return found
    order, count = {b.field: i for i, b in enumerate(problem.balances)}, len(grid.shape)

    def look(now, key, expression, means, side=None, zero=None, path='spatial'):
        normal = None if side is None else next(c.axis for c in problem.conditions if c.side == side)
        if not expression.free_symbols & {a for n, a in enumerate(axes) if n != normal}:     # along a side its own coordinate does not change
            return
        cells, walls = now._places(mesh)
        if side is None:
            places, along = (cells, mesh.centres, mesh.cell_sizes), list(range(count))
        else:
            rows = mesh.on(side)
            places, along = ({k: v[rows] if np.ndim(v) else v for k, v in walls.items()}, mesh.face_centres[mesh.inner:][rows], mesh.face_sizes[rows]), [n for n in range(count) if n != normal]
        try:
            far = _further(now, expression, *places, [grid.widths[n] for n in along], along, means, zero, path)
        except SpatialError as error:
            if error.code not in ('not_integrated', 'not_finite'):
                raise
            far = np.inf
        if far > 0:
            found[key] = max(found.get(key, 0.0), far)

    def given(now, condition, gamma):
        """A given value, or that of the surroundings, is told from what it differs along its side: 350 K beside 300 K is a spot."""
        rows = mesh.on(condition.side)
        zero = None if condition.alpha == 0 else float(np.average(gamma, weights=mesh.areas[mesh.inner:][rows]))
        look(now, (condition.field, 'condition', condition.side), condition.gamma, gamma, condition.side, zero, 'conditions.' + condition.side)
    for i, b in enumerate(problem.balances):
        place = 'balances.' + b.field
        look(data, (b.field, 'source', None), b.source, coefficients.source[i], path=place + '.source')
        for other, rate in b.reaction.items():
            look(data, (b.field, 'reaction rate', None), rate, coefficients.reaction[i, order[other]], path=place + '.source')
        if b.diffusion.free_symbols & set(axes):       # what passes a cell is not its mean: a film that lets little through holds the whole cell back
            look(data, (b.field, 'flux coefficient', None), b.diffusion, data.means([b.diffusion], data._places(mesh)[0], mesh.centres, mesh.cell_sizes, place + '.diffusion')[0], path=place + '.diffusion')
        if problem.time is not None:
            look(data, (b.field, 'coefficient of the rate', None), b.capacity, coefficients.capacity[i], path=place + '.capacity')
            look(data, (b.field, 'value at the start', None), next(s.value for s in problem.starts if s.field == b.field), start[i], zero=float(np.average(start[i], weights=mesh.volumes)), path='starts')
    for c in problem.conditions:
        rows, i = mesh.on(c.side), order[c.field]
        for part in ('alpha', 'beta'):
            if getattr(c, part) != problem.balances[i].diffusion:
                look(data, (c.field, 'condition', c.side), getattr(c, part), getattr(coefficients, part)[i, rows], c.side, path='conditions.' + c.side)
        given(data, c, coefficients.gamma[i, rows])
    if steps is not None:
        # What is only switched has no t of its own: it is the same all along each interval between turns, and many intervals repeat it.
        moving = [(which, row) for which, rows in enumerate(([b for b in problem.balances if data.turns.move(b.source)], [c for c in problem.conditions if data.turns.move(c.gamma)])) for row in rows]
        switched = [(which, row) for which, row in moving if symbol(problem.time) not in (row.gamma if which else row.source).free_symbols]
        other = [pair for pair in moving if pair not in switched]
        middles = [((a + b) / 2, (a + b) / 2) for a, b in zip(data.stops, data.stops[1:])]
        for pairs, instants, repeats in ((other, _moments(data, mesh, steps) if other else (), False), (switched, middles if switched else (), True)):
            seen = set()
            for instant, inside in instants:
                now = data.at(instant, inside)
                source, gamma = now.supplies(mesh)
                for number, (which, row) in enumerate(pairs):
                    means = gamma[order[row.field], mesh.on(row.side)] if which else source[order[row.field]]
                    if repeats:
                        key = number, _between(data, row.gamma if which else row.source, now._places(mesh)[which])
                        if key in seen:
                            continue
                        seen.add(key)
                    if which:
                        given(now, row, means)
                    else:
                        look(now, (row.field, 'source', None), row.source, means, path='balances.' + row.field + '.source')
    return found


MULTIPLY = ('reaction rate', 'flux coefficient', 'coefficient of the rate')


def told(problem, found):
    """The notices of ``unseen``, one for each field."""
    rows = []
    for field in problem.fields:
        mine = [(what, side, far) for (name, what, side), far in found.items() if name == field]
        if not mine:
            continue
        name = lambda what, side: 'its ' + what if side is None else 'what is given on ' + side
        known, unknown = [r for r in mine if np.isfinite(r[2])], [r for r in mine if not np.isfinite(r[2])]
        text = ['In the balance of ' + field + ', inside some cells, ' + ' and '.join(
            [name(what, side) + ' changes by up to about ' + format(far, '.2g') + ' times its size around there' for what, side, far in known]
            + [name(what, side) + ' may change more than the cells around show, and how much could not be settled' for what, side, _ in unknown]) + '.',
            'The result gives the mean of each cell. Use smaller cells there to see the peak.']
        free = {c.side for c in problem.conditions if c.field == field and c.alpha == 0}
        strong = [name(what, side) for what, side, _ in mine if what in MULTIPLY or side is not None and side not in free]
        if strong:
            text.append('The effect of ' + ' and '.join(strong) + ' depends on ' + field + ' next to that change, so the means and the flows there may be wrong too, by more than their estimated errors.')
        else:
            text.append('The estimated error of those means may be too low.')
        rows.append({'code': 'uneven_data', 'field': field, 'sides': [], 'message': ' '.join(text)})
    return rows
