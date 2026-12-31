"""Structured tensor meshes: edges per axis, with every material limit on a face."""
import math
from dataclasses import dataclass

import numpy as np

from .errors import SpatialError

MAX_CELLS = 40_000
MAX_RATIO = 1000.0


def _fail(code, path, message):
    raise SpatialError(code, path, message)


@dataclass(frozen=True)
class Mesh:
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
        return Mesh(tuple(edges), regions)


def spaced_edges(lower, upper, cells, ratio, limits, path):
    """Edges of ``cells`` cells whose size grows geometrically (last/first = ``ratio``), moved so that ``limits`` are edges.

    The nearest edge is moved to each limit and the cells between two limits are scaled by one factor.
    """
    if cells <= len(limits):
        _fail('too_few_cells', path, path + ': ' + str(len(limits)) + ' material limits need at least ' + str(len(limits) + 1) + ' cells.')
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
            _fail('limit_inside_cell', path, path + ': a material limit at ' + format(limit, '.6g') + ' m is not one of the given edges.')
        edges[nearest] = limit
    return edges


def build(axes, bounds, recipes, boxes):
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
    if math.prod(shape) > MAX_CELLS:
        _fail('too_many_cells', 'mesh', 'The mesh has ' + format(math.prod(shape), ',') + ' cells; the largest mesh is ' + format(MAX_CELLS, ',') + '.')
    regions = np.full(shape, -1)
    for index, box in enumerate(boxes):
        inside = np.ones(shape, dtype=bool)
        for number, (low, high) in enumerate(box):
            centre = (edges[number][1:] + edges[number][:-1]) / 2
            inside &= ((centre > low) & (centre < high)).reshape([-1 if a == number else 1 for a in range(len(shape))])
        if not np.any(inside):
            _fail('empty_region', 'regions.' + str(index), 'Region ' + str(index + 1) + ' is too thin to hold a cell of this domain.')
        if np.any(regions[inside] >= 0):
            _fail('overlapping_regions', 'regions.' + str(index), 'Region ' + str(index + 1) + ' overlaps region ' + str(int(regions[inside].max()) + 1) + '; each point has one material.')
        regions[inside] = index
    return Mesh(tuple(edges), regions)
