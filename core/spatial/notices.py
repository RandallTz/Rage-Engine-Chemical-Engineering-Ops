"""Corners, edges and contacts of a structured box where the exact flow is infinite, or where the mesh cannot resolve it yet.

There the error estimate would be too low, so the result says it at the sides it affects.
"""
import math

import numpy as np

from core import unidades as un

CORNER_LIMIT = 1.0  # largest h d / K of a corner cell between unlike surroundings; the estimate stops covering the error near 2.5
EARLY_LIMIT = 0.4   # part of the flow through a side that must reach the next cells for the estimate to cover the error of that flow
SMALL_PART = 0.01   # part of all that crosses a side or a limit between regions that may pass where it is not resolved
WEAK_EXCHANGE = 0.5  # h d / K below which the flow through a side hardly depends on the cells
LAYER_LIMIT = 3.0   # largest cell size over the depth sqrt(K/rate) of a reaction layer that the estimate still covers
RELEVANT = 0.01     # of the flow of a side: what a layer that is not followed may change
DRIVEN = ('value', 'exchange')


def _unlike(a, b):
    return np.abs(a - b) > 1e-9 * np.maximum(np.abs(a), np.abs(b))


def notices(problem, data, grid, mesh, coefficients, solution):
    """([{code, field, sides, message}], {(field, side)} whose total depends on the mesh)."""
    rows, marked = [], set()

    def noter(field):
        def note(code, sides, message):
            marked.update((field, s) for s in sides)
            rows.append({'code': code, 'field': field, 'sides': sides, 'message': message})
        return note
    for number, balance in enumerate(problem.balances):
        values = np.concatenate([solution.values[number], solution.boundary_values[number]])
        # Where the field is uniform nothing flows, so no point can spoil it.
        if np.ptp(values) > 1e-12 * np.max(np.abs(values)):
            _of_field(problem, data, grid, coefficients.diffusion[number].reshape(grid.shape), balance.field, noter(balance.field))
    _layers(problem, mesh, coefficients, solution, noter)
    _uneven(problem, coefficients, solution, noter)
    return rows, marked


def time_layers(problem, data, mesh, coefficients, frames, instants):
    """({(field, side): [instants, by number]}, notices) where a change that began at a side, or at a jump of the start, has not yet gone through its first cells.

    Then almost all the flow of the face stays in the cell next to it: its value says how large the cell is, and not how much passes.
    Each face is looked at by itself, because the parts of a side may differ and their flows may cancel.
    """
    found, rows, inner = {}, [], mesh.inner

    def when(numbers):
        first, last = (format(float(instants[n]), '.4g') + ' s' for n in (min(numbers), max(numbers)))
        name = problem.time + ' = '
        return ('Until ' + name + last if min(numbers) <= 1 else 'At ' + name + first if first == last else 'At instants from ' + name + first + ' to ' + last)
    for i, field in enumerate(problem.fields):
        for condition in problem.conditions:
            if condition.field != field or condition.kind not in DRIVEN:
                continue
            faces = mesh.on(condition.side)
            cells, size = mesh.owner[inner + faces], 2 * mesh.owner_distance[inner + faces]
            alpha, beta = coefficients.alpha[i, faces], coefficients.beta[i, faces]
            strong = np.abs(alpha) * size > WEAK_EXCHANGE * np.abs(beta)
            early = []
            for number, frame in enumerate(frames):
                flows = frame.solution.flows[i]
                all_sides = np.bincount(mesh.owner[inner:], flows[inner:], mesh.cells)[cells]       # a cell of a corner has several
                kept, through = frame.storing[i, cells], np.abs(flows[inner + faces])
                passed = np.abs(frame.solution.production[i, cells] - kept - all_sides)
                inside = strong & (passed < EARLY_LIMIT * through) & (np.abs(kept) > EARLY_LIMIT * through)
                if np.sum(through[inside]) > SMALL_PART * np.sum(through):
                    early.append(number)
            if early:
                found[field, condition.side] = early
        sides = [s for (f, s) in found if f == field]
        if sides:
            marked = [n for s in sides for n in found[field, s]]
            rows.append({'code': 'time_layer', 'field': field, 'sides': sides, 'message': ('At the start, ' + field + ' in the body is not the one given at ' + ', '.join(sides) + '. Such an abrupt change begins with a very large or infinite flow, so the flow there at ' + problem.time + ' = ' + format(float(instants[0]), '.4g')
                         + ' s depends on the size of the cells and means nothing. The later instants are not affected.' if max(marked) == 0 else
                         when(marked) + ', a fast change of ' + field + ' at ' + ', '.join(sides) + ' is still inside the first cells. The flows there at the marked instants depend on the size of the cells, '
                         'and their estimated errors, those of ' + field + ' next to these sides and those of the amounts that have passed may be too low. Use smaller cells next to these sides if that matters.')})
        numbers = _start_jumps(data, mesh, i, field, frames)
        if numbers:
            rows.append({'code': 'start_jump', 'field': field, 'sides': [], 'message': 'At the start, ' + field + ' jumps where the region changes. ' + ('Its flux there at that instant depends on the size of the cells and means nothing. The later instants are not affected.' if max(numbers) == 0 else
                         when(numbers) + ', this change is still inside the cells that touch that limit. The flux there depends on the size of the cells, and the estimated error of ' + field + ' next to it may be too low. Use smaller cells there if those instants matter.')})
    return found, rows


def _start_jumps(data, mesh, i, field, frames):
    """Numbers of the instants when a jump of the start between two regions is still inside the cells that touch it."""
    inner = mesh.inner
    faces = np.flatnonzero(mesh.regions[mesh.owner[:inner]] != mesh.regions[mesh.neighbour])
    if not faces.size:
        return []
    low, high = mesh.owner[faces], mesh.neighbour[faces]
    before, after = (data.start_of(field, mesh.face_centres[faces], mesh.regions[cells]) for cells in (low, high))
    faces = faces[_unlike(before, after)]
    low, high, early = mesh.owner[faces], mesh.neighbour[faces], []
    for number, frame in enumerate(frames if faces.size else ()):
        flows, near = frame.solution.flows[i], np.zeros(mesh.cells)
        # What crosses the jumps into each cell, to compare with what the cell keeps.
        np.add.at(near, low, -flows[faces])
        np.add.at(near, high, flows[faces])
        through, inside = np.abs(flows[faces]), False
        for cells in (low, high):
            kept = frame.storing[i, cells]
            passed = np.abs(near[cells] + frame.solution.production[i, cells] - kept)
            inside |= (passed < EARLY_LIMIT * through) & (np.abs(kept) > EARLY_LIMIT * through)
        if np.sum(through[inside]) > SMALL_PART * np.sum(through):
            early.append(number)
    return early


def _layers(problem, mesh, coefficients, solution, noter):
    """A fast consumption acts within sqrt(K/rate) of a face where the field is held away from the value at which nothing is made.

    The flow of that layer, K/depth times the distance to that value, is compared with the flow of each side: a layer that the
    cells do not follow matters where it is not small beside it, whatever the field does in the rest of the body.
    """
    inner, reaction = mesh.inner, coefficients.reaction
    low, high = mesh.owner[:inner], mesh.neighbour
    left, right = (np.stack([coefficients.normal(mesh, i, cells, slice(inner)) for i in range(len(problem.fields))]) / reach for cells, reach in ((low, mesh.owner_distance[:inner]), (high, mesh.neighbour_distance)))
    between = (left * solution.values[:, low] + right * solution.values[:, high]) / (left + right)
    cells = np.concatenate([mesh.owner[inner:], low, high])
    size = 2 * np.concatenate([mesh.owner_distance[inner:], mesh.owner_distance[:inner], mesh.neighbour_distance])
    face = np.concatenate([np.arange(inner, len(mesh.owner)), np.arange(inner), np.arange(inner)])
    faces = np.concatenate([solution.boundary_values, between, between], axis=1)
    part, found = np.concatenate([mesh.part, np.full(2 * inner, -1)]), {}
    for i, field in enumerate(problem.fields):
        rate = -reaction[i, i, cells]
        with np.errstate(over='ignore', under='ignore'):
            depth = np.sqrt(coefficients.normal(mesh, i, cells, face) / np.where(rate > 0, rate, np.inf))
            away = np.abs(coefficients.source[i, cells] + np.einsum('jn,jn->n', reaction[i][:, cells], faces)) / np.where(rate > 0, rate, np.inf)
            thin = (rate > 0) & (size > LAYER_LIMIT * depth) & (away > 1e-9 * np.max(np.abs(np.concatenate([solution.values[i], solution.boundary_values[i]]))))
            if not np.any(thin):
                continue
            missing = np.where(thin, mesh.areas[face] * coefficients.normal(mesh, i, cells, face) * away / np.where(depth > 0, depth, 1.0), 0.0)
        flows = {mesh.parts.index(c.side): float(np.sum(np.abs(solution.flows[i, inner + mesh.on(c.side)]))) for c in problem.conditions if c.field == field and c.kind in DRIVEN}
        others = float(np.sum(np.abs(solution.production[i])))
        least = min(flows.values(), default=others)
        parts = {p for p in range(len(mesh.parts)) if np.sum(missing[part == p]) > RELEVANT * flows.get(p, least)}
        inside = float(np.sum(missing[part == -1]))
        reached = {p for p, flow in flows.items() if inside > RELEVANT * flow}
        if inside > RELEVANT * least:
            parts.add(-1)
        if parts:
            worst = int(np.argmax(np.where(thin & np.isin(part, list(parts)), size / np.where(depth > 0, depth, 1.0) * (missing > RELEVANT * least), 0)))
            found[i] = (depth[worst], size[worst], parts, reached | parts - {-1}, face[worst])
    reach = np.any(reaction != 0, axis=2)
    for middle in range(len(reach)):
        reach |= reach[:, middle:middle + 1] & reach[middle:middle + 1]
    for i, field in enumerate(problem.fields):
        causes = [j for j in found if j == i or reach[i, j]]
        if not causes:
            continue
        driven = [c.side for c in problem.conditions if c.field == field and c.kind in DRIVEN]
        sides = [s for s in driven if mesh.parts.index(s) in found[i][3]] if causes == [i] else driven
        cause = min(causes, key=lambda j: found[j][0] / found[j][1])
        depth, size, parts, _, where = found[cause]
        closed = {c.side for c in problem.conditions if c.field == problem.fields[cause] and c.kind == 'closed'}
        if parts - {-1} and not {mesh.parts[p] for p in parts if p >= 0} <= closed:
            parts = {p for p in parts if p < 0 or mesh.parts[p] not in closed}      # a closed side only shares the corner cells
        places = [mesh.parts[p] for p in sorted(parts) if p >= 0]
        if where < inner and mesh.regions[mesh.owner[where]] != mesh.regions[mesh.neighbour[where]]:
            places.append('the limits of the regions')
        elif not places:
            places.append(', '.join(a + ' = ' + format(float(x), '.4g') + ' m' for a, x in zip(problem.axes, mesh.face_centres[where])))
        noter(field)('reaction_layer', sides, problem.fields[cause] + ' is consumed within about ' + format(float(depth), '.2g') + ' m of ' + ', '.join(places) + ', and cells there are ' + format(float(size), '.2g')
                     + ' m. ' + ('The totals of ' + ', '.join(sides) + ', the production and ' if sides else 'The ') + field + ' next to ' + ('it' if len(places) == 1 else 'them')
                     + ' may be far from exact, and their estimated errors too low. Use smaller cells there.')


def _reached(problem, coefficients, first):
    """The fields whose balance contains ``first``, by themselves or through others."""
    found, coupled = {first}, np.any(coefficients.reaction != 0, axis=2)
    while True:
        more = {i for i in range(len(problem.fields)) if any(coupled[i, j] for j in found)} | found
        if more == found:
            return found
        found = more


def _uneven(problem, coefficients, solution, noter):
    """Data that change much inside a cell: the amount of a source is exact, but the field beside it is not followed.

    A flux coefficient that changes along and across the flow inside one cell gives only two limits of what passes. Then the
    flows of its field, and of those that depend on it, have no estimate.
    """
    limited = {}
    for i, wide in enumerate(coefficients.apart):
        values = np.concatenate([solution.values[i], solution.boundary_values[i]])
        if wide > RELEVANT and np.ptp(values) > 1e-12 * np.max(np.abs(values)):
            for j in _reached(problem, coefficients, i):
                limited[j] = max(limited.get(j, (0.0, i)), (wide, i))
    for number, field in enumerate(problem.fields):
        rows = [('its ' + what if side is None else 'what is given on ' + side) for name, what, side in coefficients.uneven if name == field]
        text, sides = [], []
        if rows:
            text.append('In the balance of ' + field + ', ' + ' and '.join(rows) + (' change' if len(rows) > 1 else ' changes') + ' much inside one cell. Sources and given amounts are integrated over each cell, '
                        'but ' + field + ' next to the change is only a mean, and its estimated error may be too low there. Use smaller cells where the data change.')
        if number in limited:
            wide, cause = limited[number]
            sides = [c.side for c in problem.conditions if c.field == field and c.kind in DRIVEN]
            text.append('The flux coefficient of ' + problem.fields[cause] + (' or its exchange with the surroundings' if any(c.kind == 'exchange' and c.field == problem.fields[cause] for c in problem.conditions) else '')
                        + ' changes inside one cell in a way for which only two limits of what passes are known, and they differ by ' + format(100 * wide, '.2g') + ' %. The middle is used. '
                        + ('The totals of ' + ', '.join(sides) + ' have no estimated error, and that of ' if sides else 'The estimated error of ') + field + ' may be too low. Use cells that follow the change.')
        if text:
            noter(field)('uneven_data', sides, ' '.join(text))


def _edge(grid, places):
    """Points and regions along the edge (or at the corner) where the axes of ``places`` {axis: 0 or -1} are at an end."""
    rows = [grid.edges[n][[places[n]]] if n in places else grid.centres[n] for n in range(len(grid.shape))]
    points = np.stack([c.ravel() for c in np.meshgrid(*rows, indexing='ij')], axis=1)
    return points, grid.regions[np.ix_(*([places[n] % size] if n in places else range(size) for n, size in enumerate(grid.shape)))].ravel()


def _of_field(problem, data, grid, diffusion, field, note):
    conditions, count = [c for c in problem.conditions if c.field == field], len(grid.shape)
    unit = un.unidad_SI({k: str(v['n']) + '/' + str(v['d']) for k, v in problem.symbols[field]['dimension'].items()})
    corner = 'corner' if count < 3 else 'edge'
    for side in conditions:
        for other in conditions:
            if side.axis >= other.axis or 'value' not in (side.kind, other.kind) and {side.kind, other.kind} != {'exchange'}:
                continue
            places = {c.axis: 0 if c.end == 'lower' else -1 for c in (side, other)}
            points, regions = _edge(grid, places)
            (k, h, t), (_, g, u) = data.surroundings(side, points, regions), data.surroundings(other, points, regions)
            weakest = np.minimum(h, g)
            apart = (weakest > 0) & _unlike(t, u)
            if not np.any(apart):
                continue
            size = max(grid.widths[n][p] for n, p in places.items())
            worst = int(np.argmax(np.where(apart, weakest / k, 0)))
            text = ('The sides ' + side.side + ' and ' + other.side + ' meet at one ' + corner + ' with ' + field + ' at ' + format(float(t[worst]), '.6g') + ' ' + unit + ' and '
                    + format(float(u[worst]), '.6g') + ' ' + unit + '. ')
            if math.isinf(weakest[worst]):
                note('corner_jump', [side.side, other.side], text + 'The exact flow through each of them is infinite at that ' + corner + ', so their totals grow as the mesh is refined. '
                     'The field away from it is not affected.')
            elif weakest[worst] * size > CORNER_LIMIT * k[worst]:
                note('corner_layer', [side.side, other.side], text + 'The exchange there is so strong that most of the flow passes in less than ' + format(float(k[worst] / weakest[worst]), '.2g')
                     + ' m from the ' + corner + ', and the cells are larger. The totals of these sides are too low and their estimated errors too. Use smaller cells next to it.')
    for side in conditions:
        if not data.fields or side.kind not in DRIVEN or count == 1:
            continue
        points, regions = _edge(grid, {side.axis: 0 if side.end == 'lower' else -1})
        shape = tuple(1 if n == side.axis else size for n, size in enumerate(grid.shape))
        if np.all(regions == regions[0]):
            continue
        k, h, t, regions = (v.reshape(shape) for v in (*data.surroundings(side, points, regions), regions))
        for along in range(count):
            if along == side.axis:
                continue
            first, second = (tuple(part if n == along else slice(None) for n in range(count)) for part in (slice(None, -1), slice(1, None)))
            width = grid.widths[along].reshape([-1 if n == along else 1 for n in range(count)])
            weakest, size = np.minimum(h[first], h[second]), np.maximum(width[first], width[second])
            if np.any((regions[first] != regions[second]) & _unlike(t[first], t[second]) & (weakest * size > CORNER_LIMIT * np.maximum(k[first], k[second]))):
                note('side_jump', [side.side], 'The surrounding or given value of ' + field + ' on ' + side.side + ' jumps where the region changes. The exact flow is very large or infinite there, '
                     'so the total of this side grows as the mesh is refined.')
                break
    for a in range(count):
        for b in range(a + 1, count):
            _contacts(problem, grid, np.moveaxis(diffusion, (a, b), (0, 1)), (a, b), field, [c.side for c in conditions if c.kind in DRIVEN], note)


def _contacts(problem, grid, diffusion, axes, field, sides, note):
    """Four materials around a point (a line in three coordinates). The field varies there as r^p, with
    tan^2(p pi/2) = (sum K)(sum 1/K) K1 K2 K3 K4 / (K1 K3 - K2 K4)^2. The error of the totals falls as h^(2p), slower than first order when p < 1/2."""
    k = np.log(diffusion)
    around = np.stack([k[:-1, :-1], k[1:, :-1], k[1:, 1:], k[:-1, 1:]])
    if not around.size:
        return
    spread = np.logaddexp.reduce(around, axis=0) + np.logaddexp.reduce(-around, axis=0)
    cross = np.abs(around[0] + around[2] - around[1] - around[3])
    slow = np.argwhere(spread < 2 * np.log(2 * np.sinh(np.maximum(np.minimum(cross, 1400.0), 1e-300) / 2)))
    places = sorted({(int(row[0]), int(row[1])) for row in slow})
    if places:
        what = 'point' if len(grid.shape) == 2 else 'line'
        note('material_point', sides, 'At ' + ', '.join(problem.axes[n] + ' = ' + format(float(grid.edges[n][i + 1]), '.4g') + ' m' for n, i in zip(axes, places[0]))
             + ' two regions with a high flux coefficient touch only at one ' + what + (' (and at ' + str(len(places) - 1) + ' more)' if len(places) > 1 else '')
             + '. The flow through it converges very slowly with the mesh: the totals of the sides and the field may be far from exact, and the estimated errors are too low.')
