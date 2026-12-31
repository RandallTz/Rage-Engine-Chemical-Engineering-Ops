"""First producer of ``rage.mesh``: boxes cut by edges along each axis, with every region limit on a face."""
import math
from dataclasses import dataclass

import numpy as np

from .errors import SpatialError
from .mesh import Mesh, check

MAX_CELLS = {1: 10_000, 2: 100_000, 3: 64_000}    # of the chosen mesh, by number of coordinates
MAX_CELLS_IN_TIME = {1: 2_000, 2: 10_000, 3: 1_728}     # when the system is solved at many instants
REFINEMENT = 3      # parts of each cell of the check mesh
MAX_RATIO = 1000.0


def _fail(code, path, message):
    raise SpatialError(code, path, message)


@dataclass(frozen=True)
class Grid:
    edges: tuple            # one increasing array per axis
    regions: np.ndarray     # region index of each cell; -1 is the background

    @property
    def widths(self):
        return tuple(np.diff(e) for e in self.edges)

    @property
    def centres(self):
        return tuple((e[1:] + e[:-1]) / 2 for e in self.edges)

    @property
    def shape(self):
        return tuple(len(e) - 1 for e in self.edges)

    @property
    def cells(self):
        return math.prod(self.shape)

    def refined(self, parts=3):
        """Each cell cut in equal parts; with an odd number the old cell centres are cell centres again."""
        edges = []
        for old in self.edges:
            inner = old[:-1, None] + np.diff(old)[:, None] * np.arange(parts) / parts
            edges.append(np.append(inner.ravel(), old[-1]))
        regions = self.regions
        for axis in range(regions.ndim):
            regions = np.repeat(regions, parts, axis=axis)
        return Grid(tuple(edges), regions)


def to_mesh(grid, sides):
    """The cells and faces of a grid. ``sides``: (name, axis, 'lower' or 'upper') for each side of the box.

    Cells follow the C order of the grid, and the faces of one side the C order of its other axes.
    """
    shape, count, widths, centres = grid.shape, len(grid.shape), grid.widths, grid.centres
    number = np.arange(grid.cells).reshape(shape)

    def spread(rows):
        """Product grid of one array per axis: (points, axes)."""
        return np.stack([c.ravel() for c in np.meshgrid(*rows, indexing='ij')], axis=1)

    def faces(axis, planes):
        rows = list(centres)
        rows[axis] = planes
        others = np.ones([len(planes) if n == axis else shape[n] for n in range(count)])
        for n in range(count):
            if n != axis:
                others = others * widths[n].reshape([-1 if m == n else 1 for m in range(count)])
        return spread(rows), others.ravel()

    def along(axis, values):
        return np.broadcast_to(values.reshape([-1 if m == axis else 1 for m in range(count)]), [len(values) if n == axis else shape[n] for n in range(count)]).ravel()
    rows = {name: [] for name in ('owner', 'neighbour', 'areas', 'normals', 'face_centres', 'owner_distance', 'neighbour_distance', 'part')}
    for axis in range(count):
        points, areas = faces(axis, grid.edges[axis][1:-1])
        rows['owner'].append(np.take(number, range(shape[axis] - 1), axis).ravel())
        rows['neighbour'].append(np.take(number, range(1, shape[axis]), axis).ravel())
        rows['areas'].append(areas)
        rows['normals'].append(np.eye(count)[np.full(len(areas), axis)])
        rows['face_centres'].append(points)
        rows['owner_distance'].append(along(axis, widths[axis][:-1] / 2))
        rows['neighbour_distance'].append(along(axis, widths[axis][1:] / 2))
    for index, (_, axis, end) in enumerate(sides):
        place, sign = (0, -1.0) if end == 'lower' else (-1, 1.0)
        points, areas = faces(axis, grid.edges[axis][[place]])
        rows['owner'].append(np.take(number, place, axis).ravel())
        rows['areas'].append(areas)
        rows['normals'].append(sign * np.eye(count)[np.full(len(areas), axis)])
        rows['face_centres'].append(points)
        rows['owner_distance'].append(np.full(len(areas), widths[axis][place] / 2))
        rows['part'].append(np.full(len(areas), index))
    outer = [index for _, axis, end in sides for index in [(axis, 0 if end == 'lower' else -1)]]
    face_sizes = [np.stack([np.zeros(math.prod(n for a, n in enumerate(shape) if a != axis)) if a == axis else np.take(along(a, widths[a]).reshape(shape), place, axis).ravel() for a in range(count)], axis=1)
                  for axis, place in outer]
    volumes = np.ones(shape)
    for axis, width in enumerate(widths):
        volumes = volumes * along(axis, width).reshape(shape)
    joined = {name: np.concatenate(values) for name, values in rows.items()}
    return check(Mesh(volumes=volumes.ravel(), centres=spread(centres), regions=grid.regions.ravel(), parts=tuple(s[0] for s in sides),
                      cell_sizes=np.stack([along(axis, width) for axis, width in enumerate(widths)], axis=1), face_sizes=np.concatenate(face_sizes), **joined))


def spaced_edges(lower, upper, cells, ratio, limits, path):
    """Edges of ``cells`` cells whose size grows geometrically (last/first = ``ratio``), moved so that ``limits`` are edges.

    The nearest edge is moved to each limit and the cells between two limits are scaled by one factor.
    """
    if cells <= len(limits):
        _fail('too_few_cells', path, path + ': ' + str(len(limits)) + ' region limits need at least ' + str(len(limits) + 1) + ' cells.')
    sizes = ratio ** (np.arange(cells) / max(cells - 1, 1))
    edges = np.concatenate([[0.0], np.cumsum(sizes)])
    edges = lower + (upper - lower) * edges / edges[-1]
    edges[-1] = upper
    if not limits:
        return edges
    places = []
    for position, limit in enumerate(limits):
        nearest = int(np.argmin(np.abs(edges - limit)))
        places.append(min(max(nearest, (places[-1] if places else 0) + 1), cells - (len(limits) - position)))
    anchors, targets = [0, *places, cells], [lower, *limits, upper]
    moved = edges.copy()
    for (a, b), (x, y) in zip(zip(anchors, anchors[1:]), zip(targets, targets[1:])):
        moved[a:b + 1] = x + (y - x) * (edges[a:b + 1] - edges[a]) / (edges[b] - edges[a])
        moved[a], moved[b] = x, y
    return moved


def given_edges(edges, lower, upper, limits, path):
    edges = np.asarray(edges, dtype=float)
    slack = 1e-12 * max(abs(lower), abs(upper), upper - lower)
    if len(edges) < 2 or abs(edges[0] - lower) > slack or abs(edges[-1] - upper) > slack:
        _fail('edges_outside_domain', path, path + ': the edges must start and end at the ends of the domain.')
    if np.any(np.diff(edges) <= 0):
        _fail('edges_not_increasing', path, path + ': the edges must increase.')
    edges[0], edges[-1] = lower, upper
    for limit in limits:
        nearest = int(np.argmin(np.abs(edges - limit)))
        if abs(edges[nearest] - limit) > slack:
            _fail('limit_inside_cell', path, path + ': a region limit at ' + format(limit, '.6g') + ' m is not one of the given edges.')
        edges[nearest] = limit
    return edges


def largest(axes, fields, in_time=False):
    """Largest number of cells: every field adds as many unknowns."""
    return (MAX_CELLS_IN_TIME if in_time else MAX_CELLS)[len(axes)] // fields


def build(axes, bounds, recipes, boxes, fields=1, in_time=False):
    """Mesh of the domain. ``recipes``: per axis {'cells', 'ratio'} or {'edges'}; ``boxes``: per region, (low, high) per axis."""
    edges = []
    for number, (axis, (lower, upper)) in enumerate(zip(axes, bounds)):
        slack = 1e-12 * max(abs(lower), abs(upper), upper - lower)
        limits = []
        for limit in sorted(v for box in boxes for v in box[number]):
            if min(abs(limit - lower), abs(limit - upper), *(abs(limit - l) for l in limits)) > slack:
                limits.append(limit)
        recipe, path = recipes[number], 'mesh.' + axis
        edges.append(given_edges(recipe['edges'], lower, upper, limits, path) if 'edges' in recipe
                     else spaced_edges(lower, upper, recipe['cells'], recipe['ratio'], limits, path))
    shape = tuple(len(e) - 1 for e in edges)
    limit = largest(axes, fields, in_time)
    if math.prod(shape) > limit:
        _fail('too_many_cells', 'mesh', 'The mesh has ' + format(math.prod(shape), ',') + ' cells; the largest mesh is ' + format(limit, ',') + ' for ' + str(len(shape)) + ' coordinate' + 's' * (len(shape) > 1) + ' and ' + str(fields) + ' field' + 's' * (fields > 1) + (' that change' + 's' * (fields == 1) + ' in time' if in_time else '') + '.')
    regions = np.full(shape, -1)
    for index, box in enumerate(boxes):
        inside = np.ones(shape, dtype=bool)
        for number, (low, high) in enumerate(box):
            centre = (edges[number][1:] + edges[number][:-1]) / 2
            inside &= ((centre > low) & (centre < high)).reshape([-1 if a == number else 1 for a in range(len(shape))])
        if not np.any(inside):
            _fail('empty_region', 'regions.' + str(index), 'Region ' + str(index + 1) + ' is too thin to hold a cell of this domain.')
        if np.any(regions[inside] >= 0):
            _fail('overlapping_regions', 'regions.' + str(index), 'Region ' + str(index + 1) + ' overlaps region ' + str(int(regions[inside].max()) + 1) + '; each point belongs to one.')
        regions[inside] = index
    return Grid(tuple(edges), regions)
