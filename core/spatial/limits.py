"""Layers that begin at a limit between two regions and are thinner than the cells of the check mesh.

Where the flux of the start is not the same on both sides of a limit, or one side changes faster than the cells of the other can follow, a
layer grows from the limit. While it is thinner than the cells of both meshes, both give almost the same wrong flow, and their
difference does not show it. So the fields are calculated again with the cells next to the limits cut thin across them, and nothing else
changed, and what that changes is compared with the estimate. A limit that lies inside a cell gets an edge of its own there first, with the
data of each side.
"""
import numpy as np

from core.cancellation import check

from .errors import SpatialError
from .expressions import evaluate
from .finite_volume import Coefficients
from .means import turns_inside
from .structured import REFINEMENT, Grid, to_mesh

UNLIKE = 1e-3       # relative difference of a coefficient, or of the flux of the start, that makes a limit of a face
BESIDE = 1e-3       # of a cell: how far from a face its two sides are looked at
CROSSED = 1.0       # times the time h^2 C/K of a cell: later, the cells of the check mesh follow what began before
THINNEST = 0.1      # of the depth of the layer at the first result: the cell next to the limit
LEAST = 1 / 3000    # of a cell of the mesh: no cell is thinner
GROWTH = 1.6        # from one thin cell to the next
ASKED = 0.1         # of the estimate: where less came in through a limit than this, nothing is calculated again
FEW = 2000          # cells that are always allowed; otherwise, as many as the check mesh has
STEPS = 0.1         # times the error of a step: less is not a difference
COVERED = 0.95      # of the estimate: with second order the error is 0.75 of it
SUPPLY = 0.02       # of the largest source: what its two sides differ by at a limit
LOOKS = 16          # parts of a cell where a step is looked for, and intervals between turns
WIDE, MOST = 4, 0.8   # parts that hold a step, and how much of the change in its cell is theirs
SAME = 1e-6         # of a cell: nearer places are one
NEAR = 1e-3         # the same for places that were only looked for: K and C that change together may be steepest a little apart


def _instants(data, expression):
    """The data in some of the intervals between turns, where the expression changes with time."""
    if not data.turns.move(expression):
        return [data]
    middles = [(a + b) / 2 for a, b in zip(data.stops, data.stops[1:])]
    return [data.at(middles[n], middles[n]) for n in sorted({int(n) for n in np.linspace(0, len(middles) - 1, LOOKS)})]


def _expressions(problem):
    """What may step inside a cell and begin a layer there."""
    return list(dict.fromkeys([e for b in problem.balances for e in (b.diffusion, b.capacity, b.source, *b.reaction.values())] + [s.value for s in problem.starts]))


def _seen(data, mesh, expression, axis):
    """(cells, places): where the expression goes from one value to another in a small part of a cell, along the line through its centre."""
    cells, places = [], []
    if axis not in {s.name for s in expression.free_symbols}:
        return np.zeros(0, dtype=int), np.zeros(0)
    along, count = data.problem.axes.index(axis), LOOKS + 1
    begins, size = mesh.centres[:, along] - mesh.cell_sizes[:, along] / 2, mesh.cell_sizes[:, along]

    def value(now, rows, at):
        points = np.repeat(mesh.centres[rows], at.shape[1], axis=0)
        points[:, along] = at.ravel()
        with np.errstate(all='ignore'):
            return np.broadcast_to(np.asarray(evaluate(expression, now.environment(points, np.repeat(mesh.regions[rows], at.shape[1]))), dtype=float), (at.size,)).reshape(at.shape)
    for now in _instants(data, expression):
        everyone = np.arange(mesh.cells)
        found = value(now, everyone, begins[:, None] + size[:, None] * np.linspace(BESIDE, 1 - BESIDE, count))
        with np.errstate(all='ignore'):
            jumps, span = np.abs(found[:, WIDE:] - found[:, :-WIDE]), np.max(found, axis=1) - np.min(found, axis=1)
            stepped = (np.max(jumps, axis=1) > MOST * span) & (np.abs(found[:, -1] - found[:, 0]) > span / 2) & (span > UNLIKE * np.max(np.abs(found), axis=1))
        rows = np.flatnonzero(stepped)
        if len(rows):
            part = np.argmax(jumps[rows], axis=1)
            low, high = (begins[rows] + size[rows] * np.linspace(BESIDE, 1 - BESIDE, count)[part + n] for n in (0, WIDE))
            for _ in range(40):
                middle = (low + high) / 2
                a, b, c = value(now, rows, np.stack([low, middle, high], axis=1)).T
                first = ~(np.abs(c - b) > np.abs(b - a))
                low, high = np.where(first, low, middle), np.where(first, middle, high)
            cells.append(rows)
            places.append((low + high) / 2)
    return (np.concatenate(cells), np.concatenate(places)) if cells else (np.zeros(0, dtype=int), np.zeros(0))


def _with_edges(grid, axis, places, apart=SAME):
    """The grid with more edges along one axis."""
    old = grid.edges[axis]
    size = np.diff(old)
    kept = []
    for place in np.sort(places):
        n = min(max(int(np.searchsorted(old, place, side='right')) - 1, 0), len(size) - 1)
        if min(place - old[n], old[n + 1] - place) > apart * size[n] and not (kept and place - kept[-1] <= apart * size[n]):
            kept.append(float(place))
    if not kept:
        return grid
    edges = np.sort(np.concatenate([old, kept]))
    of = np.searchsorted(old, (edges[1:] + edges[:-1]) / 2) - 1
    return Grid(tuple(edges if n == axis else e for n, e in enumerate(grid.edges)), np.take(grid.regions, of, axis=axis))


def _cut_at_steps(data, grid, mesh, sides):
    """(grid with an edge at every step that lies inside a cell, its mesh)."""
    axes, expressions = data.problem.axes, _expressions(data.problem)
    if not any(set(axes) & {s.name for s in e.free_symbols} for e in expressions):
        return grid, mesh
    given = grid
    low, high = ({a: mesh.centres[:, n] + way * mesh.cell_sizes[:, n] / 2 for n, a in enumerate(axes)} for way in (-1, 1))
    for expression in expressions:
        for axis, places in turns_inside(expression, _instants(data, expression)[0].environment(mesh.centres, mesh.regions), low, high):
            grid = _with_edges(grid, axes.index(axis), places)
    cut, cut_edges = mesh if grid is given else to_mesh(grid, sides), grid.edges
    for expression in expressions:
        straight, crooked = [], False
        for n, axis in enumerate(axes):
            cells, places = _seen(data, cut, expression, axis)
            column = np.array(np.unravel_index(cells, tuple(len(e) - 1 for e in cut_edges)))[n]
            for c in np.unique(column):
                mine, size = places[column == c], cut_edges[n][c + 1] - cut_edges[n][c]
                if np.ptp(mine) > NEAR * size:
                    crooked = True
                else:
                    straight.append((n, mine[:1]))
        for n, places in () if crooked else straight:        # no edge follows a curved or slanted limit
            grid = _with_edges(grid, n, places, NEAR)
    return grid, mesh if grid is given else to_mesh(grid, sides)


def _limits(data, mesh, coefficients, i, field):
    """(faces, unlike slopes of the start): the inner faces where the data of a field are not the same on both sides."""
    inner, sides = mesh.inner, []
    balance, first = data.problem.balances[i], next(s.value for s in data.problem.starts if s.field == field)

    def at_instant(now, expression, points, regions):        # where one is not a number, nothing is told from it
        return np.broadcast_to(np.asarray(evaluate(expression, now.environment(points, regions)), dtype=float), (inner,))

    def at(expression, points, regions):
        return at_instant(data, expression, points, regions)
    rates = []
    for cells, reach, way in ((mesh.owner[:inner], mesh.owner_distance[:inner], -1), (mesh.neighbour, mesh.neighbour_distance, 1)):
        step, regions = way * BESIDE * 2 * reach, mesh.regions[cells]
        near, far = (mesh.face_centres[:inner] + n * step[:, None] * mesh.normals[:inner] for n in (1, 2))
        with np.errstate(all='ignore'):
            k, c = at(balance.diffusion, near, regions), at(balance.capacity, near, regions)
            flux = k * (at(first, far, regions) - at(first, near, regions)) / step
            supply = [at_instant(now, balance.source, near, regions) for now in _instants(data, balance.source)]
            lost = [at(e, near, regions) for e in balance.reaction.values()]
        sides.append((k, c, flux))
        rates.append(([supply], [[row] for row in lost]))
    (k, c, q), (l, d, p) = sides
    apart = lambda a, b: np.abs(a - b) > UNLIKE * np.maximum(np.abs(a), np.abs(b))
    # The flux of the start is compared with the largest of the body, so its rounding is not a difference.
    largest = np.max(np.abs(np.nan_to_num([q, p], posinf=0.0, neginf=0.0)), initial=0.0)
    unlike = apart(k, l) | apart(c, d) | (np.abs(q - p) > UNLIKE * largest)
    for a, b in zip(*((np.array(s), *map(np.array, r)) for s, r in rates)):
        # What is made or lost, at any instant, beside the largest of the body.
        unlike |= np.any(np.abs(a - b) > SUPPLY * np.max(np.abs(np.nan_to_num([a, b], posinf=0.0, neginf=0.0)), initial=0.0), axis=tuple(range(a.ndim - 1)))
    return np.flatnonzero(unlike), q, p


def _cut(edges, places, thinnest):
    """The edges with the cells beside ``places`` (numbers of edges) cut thinner towards them, and the number of parts of each cell. ``thinnest``: the part of each cell that touches them."""
    rows, parts = [edges[:1]], []
    for n, (a, b) in enumerate(zip(edges, edges[1:])):
        size, ends = b - a, [n in places, n + 1 in places]
        if not any(ends):
            # The layer grows into the next ones, which are cut finer where a limit is much nearer than their size.
            near = {n - 1, n - 2, n + 2, n + 3} & places
            count = max(3, int(np.ceil(size / ((GROWTH - 1) * min(a - edges[p] if p < n else edges[p] - b for p in near))))) if near else 1
            inside = a + size * np.arange(1, count) / count
        else:
            reach, cuts = size / (2 if all(ends) else 1), []
            for end in ends:
                if end:
                    thin, count = min(max(thinnest[n], LEAST * size), reach / 3), 1
                    while thin * (GROWTH ** count - 1) / (GROWTH - 1) < reach:
                        count += 1
                    cuts.append(reach * (GROWTH ** np.arange(1, count) - 1) / (GROWTH ** count - 1))
            inside = np.concatenate([a + cuts[0], [a + reach], b - cuts[1][::-1]]) if all(ends) else a + cuts[0] if ends[0] else b - cuts[0][::-1]
        rows += [inside, [b]]
        parts.append(len(inside) + 1)
    return np.concatenate(rows), np.array(parts)


def _score(mesh, coefficients, i, faces, fluxes, frames, instants, estimates, start):
    """How much of the change of the cells beside each face came in before they were crossed, over the estimate at some instant: where to look first."""
    worst = np.zeros(len(faces))
    for cells, reach, sign, flux in ((mesh.owner[faces], mesh.owner_distance[faces], -1, fluxes[0]), (mesh.neighbour[faces], mesh.neighbour_distance[faces], 1, fluxes[1])):
        k, c = coefficients.normal(mesh, i, cells, faces), coefficients.capacity[i, cells]
        for n, frame in enumerate(frames):
            if n:
                flow = frame.solution.flows[i, faces] / mesh.areas[faces]
                change = flow + flux[faces]                     # of the flow since the start
                wall = frame.solution.values[i, cells] - start[i, cells] + sign * change * reach / k
                elapsed = instants[n] - instants[0]
                moved = (np.abs(change) * np.minimum(elapsed, 4 * reach ** 2 * c / k) + np.abs(wall) * np.sqrt(k * c * np.minimum(elapsed, 4 * reach ** 2 * c / k))) / (2 * reach * c)
                worst = np.maximum(worst, moved / max(estimates[n], 1e-300))
    return worst


def unfollowed(data, grid, mesh, coefficients, frames, views, times, estimates, sides, march):
    """{field: {number of the instant: (how wrong a mean may be, infinite where that could not be settled, place)}} where the estimate does not cover a layer at a limit between regions or between two parts of a cell.

    ``estimates``: {field: the largest estimated error of its means at each instant}. ``sides``: (name, axis, end) of the body. ``march(mesh,
    coefficients, start, whole, pick)`` gives [values (fields, cells)] at the instants on another mesh, where ``pick`` takes its sources and
    given amounts from those of the mesh ``whole``.
    """
    problem, found, instants = data.problem, {}, times.instants
    last, given = len(instants) - 1, mesh

    def unsettled(place):
        for balance in problem.balances:
            found.setdefault(balance.field, {})[last] = np.inf, place
    grid_of, whole = _cut_at_steps(data, grid, mesh, sides)
    inside = whole is not mesh
    if inside:
        try:
            coefficients = data.coefficients(whole)
        except SpatialError:
            unsettled(mesh.centres[int(np.argmin(np.abs(whole.cell_sizes[:, 0])))])
            return found
    shape, grid, mesh = grid.shape, grid_of, whole
    # The cell of the chosen mesh that holds each one.
    of_given = np.ravel_multi_index(tuple(np.searchsorted(np.unique(given.centres[:, n] - given.cell_sizes[:, n] / 2), mesh.centres[:, n]) - 1 for n in range(len(shape))), shape) if inside else None
    start = data.starts(mesh)
    inner, axes, quick = mesh.inner, np.argmax(np.abs(mesh.normals), axis=1), instants[1] - instants[0]
    driven = any(data.turns.move(e) for e in (*(b.source for b in problem.balances), *(c.gamma for c in problem.conditions)))
    limits, scores = np.zeros(inner, dtype=bool), {}
    places = np.array(np.unravel_index(mesh.owner[:inner], grid.shape))[axes[:inner], np.arange(inner)] + 1     # number of the edge of each inner face
    for i, balance in enumerate(problem.balances):
        faces, *fluxes = _limits(data, mesh, coefficients, i, balance.field)
        needed = np.zeros(len(faces))
        for cells, reach in ((mesh.owner[faces], mesh.owner_distance[faces]), (mesh.neighbour[faces], mesh.neighbour_distance[faces])):
            needed = np.maximum(needed, (2 * reach) ** 2 * coefficients.capacity[i, cells] / coefficients.normal(mesh, i, cells, faces))
        faces = faces[driven | inside | (CROSSED * needed > quick)]     # inside a cell the two meshes do not share the place of the limit, at any time
        limits[faces] = True
        for score, face in zip(np.full(len(faces), np.inf) if inside else _score(mesh, coefficients, i, faces, fluxes, frames, instants, estimates[balance.field], start), faces):
            if not score < ASKED:
                key = int(axes[face]), int(places[face])
                scores[key] = max(scores.get(key, 0.0), float(score))
    changes, touched = np.zeros((len(instants), len(start), given.cells)), []     # a cell in a corner of a region is changed by the cuts across each axis
    for axis in sorted({a for a, _ in scores}):
        check()
        along = np.moveaxis(np.arange(grid.cells).reshape(grid.shape), axis, 0).reshape(grid.shape[axis], -1)
        k = coefficients.diffusion if coefficients.along is None else coefficients.along[:, :, axis]
        depth = np.min(np.sqrt(quick * k / coefficients.capacity), axis=0)[along].min(axis=1)
        chosen, cut = set(), None
        for _, place in sorted(((-score, place) for (a, place), score in scores.items() if a == axis)):
            edges, parts = _cut(grid.edges[axis], chosen | {place}, THINNEST * depth)
            if cut is not None and len(parts) and parts.sum() * grid.cells // grid.shape[axis] > max(FEW, grid.cells * REFINEMENT ** len(grid.shape)):
                break
            chosen, cut = chosen | {place}, (edges, parts)
        edges, parts = cut
        thinner = Grid(tuple(edges if n == axis else e for n, e in enumerate(grid.edges)), np.repeat(grid.regions, parts, axis))
        of = np.repeat(np.arange(grid.cells).reshape(grid.shape), parts, axis).ravel()
        mine = np.flatnonzero(limits & (axes[:inner] == axis) & np.isin(places, list(chosen)))
        beside = np.unique(np.concatenate([mesh.owner[mine], mesh.neighbour[mine]]))
        if inside:
            # The cell with the limit gives a wrong flow to the next ones too.
            at = np.array(np.unravel_index(np.unique(of_given[beside]), shape))
            near = [at + way * (np.arange(len(shape)) == axis)[:, None] for way in (-1, 0, 1)]
            beside = np.unique(np.concatenate([np.ravel_multi_index(tuple(n[:, (n[axis] >= 0) & (n[axis] < shape[axis])]), shape) for n in near]))
            if any(a == axis and place not in chosen for a, place in scores):
                unsettled(given.centres[beside[0]])
        try:
            thin = to_mesh(thinner, sides)
            if inside:      # the step may be a steep slope, which the thin cells follow with data of their own
                rows = [np.stack([np.bincount(of_given[of], row * thin.volumes, given.cells) for row in values]) / given.volumes
                        for values in march(thin, data.coefficients(thin), data.starts(thin), thin, lambda source, gamma: (source, gamma))]
            else:
                rows = _again(data, mesh, coefficients, start, thin, of, march)
        except SpatialError:        # what cannot be calculated again is not taken for right
            unsettled(given.centres[beside[0]])
            continue
        touched.append(beside)
        for n in range(1, len(instants)):
            changes[n] += rows[n] - views[n].values
    beside = np.unique(np.concatenate(touched)) if touched else ()
    for i, balance in enumerate(problem.balances):
        least = STEPS * times.tolerance * max(np.ptp(v.values[i]) for v in views)
        for n in range(1, len(instants)) if touched else ():
            away = np.abs(changes[n, i, beside])
            worst = int(np.argmax(away))
            if away[worst] > COVERED * estimates[balance.field][n] + least and n not in found.get(balance.field, {}):
                found.setdefault(balance.field, {})[n] = float(away[worst]), given.centres[beside[worst]]
    return found


def _again(data, whole, coefficients, start, mesh, of, march):
    """[(fields, cells of ``whole``)]: the means at every instant, calculated on ``mesh``, whose cells are parts of those of ``whole`` with the same data. ``of``: the cell that each one is part of."""
    number = np.zeros((len(whole.parts), whole.cells), dtype=int)
    number[whole.part, whole.owner[whole.inner:]] = np.arange(len(whole.part))
    faces = number[mesh.part, of[mesh.owner[mesh.inner:]]]
    c = coefficients
    mine = Coefficients(c.diffusion[:, of], c.source[:, of], c.reaction[:, :, of], c.alpha[:, faces], c.beta[:, faces], c.gamma[:, faces], c.face_diffusion[:, faces], c.capacity[:, of],
                        None if c.along is None else c.along[:, of])
    gather = lambda values: np.stack([np.bincount(of, row * mesh.volumes, whole.cells) for row in values]) / whole.volumes
    values = np.stack([data.start_of(b.field, mesh.centres, mesh.regions) for b in data.problem.balances])
    values = values + (start - gather(values))[:, of]       # the values at the centres, moved so that each cell keeps its mean
    return [gather(row) for row in march(mesh, mine, values, whole, lambda source, gamma: (source[:, of], gamma[:, faces]))]
