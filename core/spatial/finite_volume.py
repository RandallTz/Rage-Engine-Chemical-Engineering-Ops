"""Conservative finite volumes for steady balances div(K_i grad u_i) + S_i + sum_j R_ij u_j = 0 on any orthogonal mesh.

Several scalar fields are solved together. Each inner face carries one flow per
field, the series resistance of its two half cells, used with opposite signs by
both cells. A boundary face closes its half cell with the published condition
alpha u + beta du/dn = gamma at the face centre.
"""
from dataclasses import dataclass

import numpy as np

from core.cancellation import check

from . import linear
from .errors import SpatialError

CORRECTIONS = 8     # of the direct solution; each one stops the loop when it no longer halves the largest cell imbalance

ROUNDING = 1e-13    # of a sum of reaction terms that cancel


@dataclass(frozen=True)
class Coefficients:
    """Plain arrays: m fields, n cells, b boundary faces (in the order of the mesh)."""
    diffusion: np.ndarray       # (m, n), positive
    source: np.ndarray          # (m, n)
    reaction: np.ndarray        # (m, m, n): what field j adds to balance i, per unit of field j
    alpha: np.ndarray           # (m, b)
    beta: np.ndarray            # (m, b)
    gamma: np.ndarray           # (m, b)
    face_diffusion: np.ndarray  # (m, b), as it occurs in the condition
    uneven: tuple = ()          # (field, what, side or None) of the data that change much inside a cell
    along: np.ndarray = None    # (m, n, axes): the coefficient of the flux along each axis, when it changes inside the cells; None is ``diffusion`` along all
    apart: tuple = ()           # per field, how far the two limits of what passes through a cell are from each other; empty is nothing

    def normal(self, mesh, field, cells, faces):
        """The coefficient of the flux of the given cells across the given faces, which lie along the axes when it depends on the direction."""
        if self.along is None:
            return self.diffusion[field, cells]
        return self.along[field, cells, np.argmax(np.abs(mesh.normals[faces]), axis=1)]


@dataclass(frozen=True)
class Solution:
    values: np.ndarray          # (m, n)
    flows: np.ndarray           # (m, faces): total through each face, positive along its normal
    boundary_values: np.ndarray  # (m, b)
    production: np.ndarray      # (m, n): source plus reaction, integrated on the cell
    residual: float
    balance: np.ndarray         # (m,)
    cell_balance: np.ndarray    # (m,)
    limits: tuple               # per field: lowest and highest surrounding value when nothing else drives it, or None

    def flux_vectors(self, mesh, field):
        """Flux density at the cell centres: sum of F (x_f - x_P) / V, exact for a uniform flux."""
        inner, result = mesh.inner, np.zeros((mesh.cells, mesh.dimension))
        flow = self.flows[field]
        for cells, sign, rows in ((mesh.owner, 1.0, slice(None)), (mesh.neighbour, -1.0, slice(None, inner))):
            arm = mesh.face_centres[rows] - mesh.centres[cells]
            for axis in range(mesh.dimension):
                result[:, axis] += sign * np.bincount(cells, flow[rows] * arm[:, axis], mesh.cells)
        return result / mesh.volumes[:, None]


def _place(mesh, face):
    return mesh.parts[mesh.part[face]]


def _exchange(mesh, data, field):
    """(fixed, h, g, value): outward flux h u_wall - g where the value is not fixed."""
    alpha, beta, gamma, k = data.alpha[field], data.beta[field], data.gamma[field], data.face_diffusion[field]
    fixed = beta == 0
    empty = fixed & (alpha == 0)
    if np.any(empty):
        name = _place(mesh, int(np.argmax(empty)))
        raise SpatialError('empty_condition', name, 'With these data the condition of ' + name + ' no longer contains the unknown.')
    slope = np.where(fixed, 1.0, beta)
    coefficient, supply = np.where(fixed, 0.0, k * alpha / slope), np.where(fixed, 0.0, k * gamma / slope)
    if np.any(coefficient < 0):
        name = _place(mesh, int(np.argmin(coefficient)))
        raise SpatialError('negative_exchange', name, 'The transfer coefficient of ' + name + ' is negative with these data; the flow would go from low to high.')
    return fixed, coefficient, supply, np.where(fixed, gamma / np.where(fixed, alpha, 1.0), 0.0)


def _groups(coupled):
    """Fields that depend on each other in both directions, from the matrix "balance i contains field j"."""
    reach = coupled | np.eye(len(coupled), dtype=bool)
    for middle in range(len(coupled)):
        reach |= reach[:, middle:middle + 1] & reach[middle:middle + 1]
    both = reach & reach.T
    return [np.flatnonzero(row) for n, row in enumerate(both) if n == np.argmax(row)]


def _certified(block):
    """(dissipative, strictly) for the reaction block of fields that depend on each other.

    With off-diagonal terms >= 0 the discrete system is an M-matrix when the same positive weights w make R w <= 0 in every
    cell (or w R <= 0 in every cell). The Perron vector of the mean block is tried first: it is exact where an amount only
    changes form. Otherwise a linear program looks for weights over the different blocks, measured with that vector, so the
    units of the fields do not matter.
    """
    results = []
    for matrix in (block, block.transpose(1, 0, 2)):
        values, vectors = np.linalg.eig(matrix.mean(axis=2))
        first = np.abs(np.real(vectors[:, np.argmax(np.real(values))]))
        if not np.all(first > 0):
            continue
        rows = np.unique(matrix.transpose(0, 2, 1).reshape(-1, len(first)), axis=0) * first
        rows = rows[np.any(rows != 0, axis=1)]
        rows = rows / np.sum(np.abs(rows), axis=1)[:, None]
        for weight in (np.ones(len(first)), linear.weights(rows)):
            if weight is None or not np.all(weight > 0):
                continue
            total, terms = rows @ weight, np.abs(rows) @ weight
            if np.all(total <= ROUNDING * terms):
                results.append(bool(np.any(total < -ROUNDING * terms)))
    return bool(results), any(results)


def _require_one_solution(mesh, data, sides, names):
    """Refuse the problems whose steady solution does not exist, is not unique, or cannot be shown here to be unique."""
    coupled = np.any(data.reaction != 0, axis=2)
    for group in _groups(coupled):
        block = data.reaction[np.ix_(group, group)]
        diagonal = np.einsum('iin->in', block)
        together = ', '.join(names[g] for g in group)
        if np.any(diagonal > 0):
            name = names[group[int(np.argmax(np.max(diagonal, axis=1)))]]
            raise SpatialError('growing_source', 'spatial.fieldEquations', 'The balance of ' + name + ' has a source that grows with ' + name
                               + '; a steady state may not exist or may not be the only one, so it is not calculated.')
        strictly = bool(np.any(diagonal < 0))
        if len(group) > 1:
            dissipative, strictly = _certified(block)
            if np.any(block - np.einsum('in,ij->ijn', diagonal, np.eye(len(group))) < 0) or not dissipative:
                raise SpatialError('coupling_not_certified', 'spatial.fieldEquations', 'The balances of ' + together
                                   + ' depend on each other in a way for which one steady solution is not guaranteed, so it is not calculated.')
        if strictly or any(np.any(fixed | (coefficient > 0)) for fixed, coefficient, *_ in (sides[g] for g in group)):
            continue
        if len(group) == 1 and not np.any(coupled[group[0]]):
            i, area = group[0], mesh.areas[mesh.inner:]
            entering, made = area * sides[i][2], data.source[i] * mesh.volumes
            scale = float(np.sum(np.abs(entering)) + np.sum(np.abs(made)))
            if abs(float(np.sum(made) + np.sum(entering))) > 1e-10 * scale:
                raise SpatialError('no_steady_state', 'spatial.conditions', 'Every side has a given flux of ' + together + ' and they do not balance the source: ' + format(float(np.sum(made)), '.6g')
                                   + ' is produced and ' + format(-float(np.sum(entering)), '.6g') + ' leaves (SI). There is no steady state. Give a value or an exchange with the surroundings on one side.')
        raise SpatialError('undetermined_field', 'spatial.conditions', 'Every side has a given flux of ' + together + ', so it is known at most up to a constant. '
                           'Give a value or an exchange with the surroundings on one side.')


def solve(mesh, data, names):
    """Fields, flows and checks of the coupled steady balances. ``names`` are the fields as messages show them."""
    m, n, inner = len(names), mesh.cells, mesh.inner
    low, high, last = mesh.owner[:inner], mesh.neighbour, mesh.owner[inner:]
    area, inside = mesh.areas[inner:], mesh.areas[:inner]
    if np.any(~np.isfinite(data.alpha)) or np.any(~np.isfinite(data.beta)) or np.any(~np.isfinite(data.gamma)):
        raise SpatialError('not_finite', 'spatial.conditions', 'The data give a condition that is not a finite number.')
    sides = [_exchange(mesh, data, i) for i in range(m)]
    _require_one_solution(mesh, data, sides, names)
    # Shift: only differences drive a flow, so the unknown is measured from a surrounding value to keep digits.
    reference, limits = np.zeros(m), []
    for i, (fixed, coefficient, supply, value) in enumerate(sides):
        held = fixed | (coefficient > 0)
        walls = np.where(fixed, value, supply / np.where(coefficient > 0, coefficient, 1.0))[held]
        reference[i] = np.mean(walls) if walls.size else 0.0
        free = walls.size and not np.any(supply[~held]) and not np.any(data.source[i]) and not np.any(data.reaction[i])
        limits.append((float(walls.min()), float(walls.max())) if free else None)
    made = (data.source + np.einsum('ijn,j->in', data.reaction, reference)) * mesh.volumes
    rows, columns, values = [], [], []

    def add(i, j, at, to, amount):
        rows.append(i * n + at)
        columns.append(j * n + to)
        values.append(amount)
    conductance, half, exchange, supplied = [], [], [], []
    for i, (fixed, coefficient, supply, value) in enumerate(sides):
        check()
        through = inside / (mesh.owner_distance[:inner] / data.normal(mesh, i, low, slice(inner)) + mesh.neighbour_distance / data.normal(mesh, i, high, slice(inner)))
        near = data.normal(mesh, i, last, slice(inner, None)) / mesh.owner_distance[inner:]
        total = near + coefficient
        conductance.append(through)
        half.append(near)
        exchange.append(np.where(fixed, near, near * coefficient / total))
        supplied.append(np.where(fixed, near * (value - reference[i]), near * (supply - coefficient * reference[i]) / total))
        add(i, i, low, high, -through)
        add(i, i, high, low, -through)
        diagonal = np.bincount(low, through, n) + np.bincount(high, through, n) + np.bincount(last, area * exchange[i], n)
        add(i, i, np.arange(n), np.arange(n), diagonal)
        for j in range(m):
            if np.any(data.reaction[i, j]):
                add(i, j, np.arange(n), np.arange(n), -data.reaction[i, j] * mesh.volumes)
    check()
    matrix = linear.matrix_of(m * n, *map(np.concatenate, (rows, columns, values)))
    invert = linear.factorize(matrix)
    check()
    # The flow of every face is accumulated from each correction, so the balances are corrected in the flows themselves:
    # a weak exchange is lost in the diagonal of the matrix, and small differences are lost in the final values.
    x, worst = np.zeros((m, n)), np.inf
    flows = np.zeros((m, len(mesh.owner)))
    for i in range(m):
        flows[i, inner:] = -area * supplied[i]
    given = np.abs(flows[:, inner:]).copy()

    def imbalance():
        return np.stack([np.bincount(low, flow[:inner], n) - np.bincount(high, flow[:inner], n) + np.bincount(last, flow[inner:], n) for flow in flows]) - made
    net = imbalance()
    for _ in range(CORRECTIONS + 1):
        scale = np.sum(np.abs(made), axis=1) + np.sum(given, axis=1) + np.sum(np.abs(flows[:, inner:]), axis=1)
        defect = float(np.max(np.max(np.abs(net), axis=1) / np.where(scale > 0, scale, 1.0)))
        if defect == 0 or defect > worst / 2:
            break
        worst = defect
        change = invert(-net.ravel()).reshape(m, n)
        x = x + change
        for i in range(m):
            flows[i, :inner] += conductance[i] * (change[i, low] - change[i, high])
            flows[i, inner:] += area * exchange[i] * change[i, last]
        made = made + np.einsum('ijn,jn->in', data.reaction, change) * mesh.volumes
        net = imbalance()
        check()
    size = (abs(matrix) @ np.abs(x).ravel()).reshape(m, n) + np.abs(made) + np.stack([np.bincount(last, g, n) for g in given])
    residual = float(np.max(np.divide(np.abs(net), size, out=np.zeros_like(net), where=size > 0)))
    leaving = flows[:, inner:]
    exchanged = np.sum(np.abs(leaving), axis=1) + np.sum(np.abs(made), axis=1)
    walls = np.stack([np.where(fixed, value, x[i, last] + reference[i] - leaving[i] / (area * half[i])) for i, (fixed, _, _, value) in enumerate(sides)])

    def relative(amount):
        return np.divide(amount, exchanged, out=np.zeros(m), where=exchanged > 0)
    return Solution(x + reference[:, None], flows, walls, made, residual, relative(np.abs(leaving.sum(axis=1) - made.sum(axis=1))), relative(np.max(np.abs(net), axis=1)), tuple(limits))
