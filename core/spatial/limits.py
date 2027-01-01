"""Layers that begin at a limit between two regions and are thinner than the cells of the check mesh.

Where the flux of the start is not the same on both sides of a limit, or one side changes faster than the cells of the other can follow, a
layer grows from the limit. While it is thinner than the cells of both meshes, both give almost the same wrong flow, and their
difference does not show it. So the fields are calculated again with the cells next to the limits cut thin across them, and nothing else
changed, and what that changes is compared with the estimate.
"""
import numpy as np

from core.cancellation import check

from .errors import SpatialError
from .expressions import evaluate
from .finite_volume import Coefficients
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


def _limits(data, mesh, coefficients, i, field):
    """(faces, unlike slopes of the start): the inner faces where the data of a field are not the same on both sides."""
    inner, sides = mesh.inner, []
    balance, first = data.problem.balances[i], next(s.value for s in data.problem.starts if s.field == field)

    def at(expression, points, regions):        # where one is not a number, nothing is told from it
        return np.broadcast_to(np.asarray(evaluate(expression, data.environment(points, regions)), dtype=float), (inner,))
    for cells, reach, way in ((mesh.owner[:inner], mesh.owner_distance[:inner], -1), (mesh.neighbour, mesh.neighbour_distance, 1)):
        step, regions = way * BESIDE * 2 * reach, mesh.regions[cells]
        near, far = (mesh.face_centres[:inner] + n * step[:, None] * mesh.normals[:inner] for n in (1, 2))
        with np.errstate(all='ignore'):
            k, c = at(balance.diffusion, near, regions), at(balance.capacity, near, regions)
            flux = k * (at(first, far, regions) - at(first, near, regions)) / step
        sides.append((k, c, flux))
    (k, c, q), (l, d, p) = sides
    apart = lambda a, b: np.abs(a - b) > UNLIKE * np.maximum(np.abs(a), np.abs(b))
    # The flux of the start is compared with the largest of the body, so its rounding is not a difference.
    largest = np.max(np.abs(np.nan_to_num([q, p], posinf=0.0, neginf=0.0)), initial=0.0)
    return np.flatnonzero(apart(k, l) | apart(c, d) | (np.abs(q - p) > UNLIKE * largest)), q, p


def _cut(edges, places, thinnest):
    """The edges with the cells beside ``places`` (numbers of edges) cut thinner towards them, and the number of parts of each cell. ``thinnest``: the part of each cell that touches them."""
    rows, parts = [edges[:1]], []
    for n, (a, b) in enumerate(zip(edges, edges[1:])):
        size, ends = b - a, [n in places, n + 1 in places]
        if not any(ends):
            # The layer grows into the next ones.
            count = 3 if {n - 1, n - 2, n + 2, n + 3} & places else 1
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
    """{field: {number of the instant: (how wrong a mean may be, infinite where that could not be settled, place)}} where the estimate does not cover a layer at a limit between regions.

    ``estimates``: {field: the largest estimated error of its means at each instant}. ``sides``: (name, axis, end) of the body. ``march(mesh,
    coefficients, start, pick)`` gives [values (fields, cells)] at the instants on another mesh, where ``pick`` takes its sources and given
    amounts from those of this one.
    """
    problem, found, start, instants = data.problem, {}, data.starts(mesh), times.instants
    inner, axes, quick = mesh.inner, np.argmax(np.abs(mesh.normals), axis=1), instants[1] - instants[0]
    driven = any(data.turns.move(e) for e in (*(b.source for b in problem.balances), *(c.gamma for c in problem.conditions)))
    limits, scores = np.zeros(inner, dtype=bool), {}
    places = np.array(np.unravel_index(mesh.owner[:inner], grid.shape))[axes[:inner], np.arange(inner)] + 1     # number of the edge of each inner face
    for i, balance in enumerate(problem.balances):
        faces, *fluxes = _limits(data, mesh, coefficients, i, balance.field)
        needed = np.zeros(len(faces))
        for cells, reach in ((mesh.owner[faces], mesh.owner_distance[faces]), (mesh.neighbour[faces], mesh.neighbour_distance[faces])):
            needed = np.maximum(needed, (2 * reach) ** 2 * coefficients.capacity[i, cells] / coefficients.normal(mesh, i, cells, faces))
        faces = faces[driven | (CROSSED * needed > quick)]
        limits[faces] = True
        for score, face in zip(_score(mesh, coefficients, i, faces, fluxes, frames, instants, estimates[balance.field], start), faces):
            if not score < ASKED:
                key = int(axes[face]), int(places[face])
                scores[key] = max(scores.get(key, 0.0), float(score))
    changes, touched = np.zeros((len(instants), *start.shape)), []     # a cell in a corner of a region is changed by the cuts across each axis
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
        try:
            rows = _again(data, mesh, coefficients, start, to_mesh(thinner, sides), of, march)
        except SpatialError:        # what cannot be calculated again is not taken for right
            for balance in problem.balances:
                found.setdefault(balance.field, {})[len(instants) - 1] = np.inf, mesh.centres[beside[0]]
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
                found.setdefault(balance.field, {})[n] = float(away[worst]), mesh.centres[beside[worst]]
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
    return [gather(row) for row in march(mesh, mine, values, lambda source, gamma: (source[:, of], gamma[:, faces]))]
