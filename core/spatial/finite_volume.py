"""Conservative finite volumes for div(k grad T) + S = 0 on a tensor mesh of any number of axes.

Each inner face carries one heat, the series resistance of its two half cells,
used with opposite signs by both cells. Each side closes its half cell with the
published condition alpha T + beta dT/dn = gamma at the face centre.
"""
from dataclasses import dataclass

import numpy as np
import scipy.sparse as sparse
from scipy.sparse.linalg import splu

from core.cancellation import check

from .errors import SpatialError

CORRECTIONS = 8     # of the direct solution; each one stops the loop when it no longer halves the largest cell imbalance


@dataclass(frozen=True)
class Boundary:
    """One side with its data at the face centres (arrays broadcast to the shape of the side)."""
    id: str
    axis: int
    end: str
    alpha: np.ndarray
    beta: np.ndarray
    gamma: np.ndarray
    conductivity: np.ndarray    # at the face, as it occurs in the condition


@dataclass(frozen=True)
class Solution:
    temperature: np.ndarray
    fluxes: tuple               # cell-centre heat flux density along each axis
    sides: dict                 # id -> {'heat', 'flux', 'temperature'}; heat and flux are positive outwards
    generation: float
    residual: float
    balance: float
    cell_balance: float
    limits: tuple | None        # lowest and highest surrounding temperature when nothing else drives heat


def _across(values, axis, dimensions):
    return np.asarray(values).reshape([-1 if a == axis else 1 for a in range(dimensions)])


def _slice(axis, index, dimensions):
    return tuple(index if a == axis else slice(None) for a in range(dimensions))


def _exchange(boundary, conductance):
    """How a side acts on its cells: (fixed, h, g, wall temperature), with outward flux h T_wall - g where not fixed."""
    alpha, beta, gamma = (np.broadcast_to(v, conductance.shape) for v in (boundary.alpha, boundary.beta, boundary.gamma))
    fixed = beta == 0
    if np.any(fixed & (alpha == 0)):
        raise SpatialError('empty_condition', boundary.id, 'With these data the condition of ' + boundary.id + ' no longer contains the temperature.')
    with np.errstate(divide='ignore', invalid='ignore'):
        coefficient = np.where(fixed, 0.0, boundary.conductivity * alpha / np.where(fixed, 1.0, beta))
        supply = np.where(fixed, 0.0, boundary.conductivity * gamma / np.where(fixed, 1.0, beta))
        value = np.where(fixed, gamma / np.where(fixed, alpha, 1.0), 0.0)
    if np.any(coefficient < 0):
        raise SpatialError('negative_exchange', boundary.id, 'The heat transfer coefficient of ' + boundary.id + ' is negative with these data; heat would flow from cold to hot.')
    return fixed, coefficient, supply, value


def _outward(side, conductance, reference):
    """(K, g) with outward flux K (T_cell - reference) - g."""
    fixed, coefficient, supply, value = side
    total = conductance + coefficient
    return (np.where(fixed, conductance, conductance * coefficient / total),
            np.where(fixed, conductance * (value - reference), conductance * (supply - coefficient * reference) / total))


def _refuse_flux_only(outer, generation):
    # Without any temperature the outward flux of every side is -supply, so the given heats must balance the generation.
    heats = [-area * supply for _, _, area, _, (_, _, supply, _) in outer]
    leaving = sum(float(np.sum(heat)) for heat in heats)
    scale = abs(generation) + sum(float(np.sum(np.abs(heat))) for heat in heats)
    if abs(generation - leaving) > 1e-10 * scale:
        raise SpatialError('no_steady_state', 'spatial.conditions', 'Every side has a given heat flux and they do not balance the generation: ' + format(generation, '.6g')
                           + ' is generated and ' + format(leaving, '.6g') + ' leaves (SI). There is no steady state. Give a temperature or convection on one side.')
    raise SpatialError('undetermined_temperature', 'spatial.conditions', 'Every side has a given heat flux. They balance the generation, so the temperature is known only up to a constant. '
                       'Give a temperature or convection on one side.')


def solve(mesh, conductivity, source, boundaries):
    """Temperature, fluxes and checks. ``conductivity`` and ``source`` are cell arrays; every side needs one boundary."""
    shape, dimensions = mesh.shape, len(mesh.shape)
    widths = mesh.widths
    k = np.broadcast_to(np.asarray(conductivity, dtype=float), shape)
    s = np.broadcast_to(np.asarray(source, dtype=float), shape)
    volume = np.ones(shape)
    for axis in range(dimensions):
        volume = volume * _across(widths[axis], axis, dimensions)
    if {(b.axis, b.end) for b in boundaries} != {(a, e) for a in range(dimensions) for e in ('lower', 'upper')} or len(boundaries) != 2 * dimensions:
        raise SpatialError('missing_condition', 'boundaries', 'Every side of the domain needs exactly one condition.')
    number = np.arange(mesh.cells).reshape(shape)
    diagonal, rhs = np.zeros(shape), s * volume
    rows, columns, values, inner = [], [], [], []
    for axis in range(dimensions):
        check()
        area = volume / _across(widths[axis], axis, dimensions)
        half = _across(widths[axis], axis, dimensions) / (2 * k)
        low, high = _slice(axis, slice(None, -1), dimensions), _slice(axis, slice(1, None), dimensions)
        conductance = area[low] / (half[low] + half[high])
        inner.append(conductance)
        diagonal[low] += conductance
        diagonal[high] += conductance
        a, b = number[low].ravel(), number[high].ravel()
        rows += [a, b]
        columns += [b, a]
        values += [-conductance.ravel()] * 2
    outer = []
    for boundary in boundaries:
        place = _slice(boundary.axis, 0 if boundary.end == 'lower' else -1, dimensions)
        width = _across(widths[boundary.axis], boundary.axis, dimensions)
        conductance = (2 * k / width)[place]
        outer.append((boundary, place, (volume / width)[place], conductance, _exchange(boundary, conductance)))
    generation = float(np.sum(s * volume))
    for boundary, *_, (fixed, _, _, value) in outer:
        if np.any(fixed & (value <= 0)):
            raise SpatialError('below_absolute_zero', 'spatial.conditions', 'The given temperature of ' + boundary.id + ' is ' + format(float(np.min(value)), '.6g')
                               + ' K; temperatures are absolute and must be positive.')
    # For a side that is not fixed this is the surrounding temperature that would give the same heat; it may be any number.
    walls = np.concatenate([np.ravel(np.where(fixed, value, supply / np.where(coefficient > 0, coefficient, 1.0))[fixed | (coefficient > 0)])
                            for *_, (fixed, coefficient, supply, value) in outer])
    if not walls.size:
        _refuse_flux_only(outer, generation)
    # The shift keeps digits: only differences of temperature drive heat.
    reference = float(np.mean(walls))
    given_heat = any(np.any(~fixed & (coefficient == 0) & (supply != 0)) for *_, (fixed, coefficient, supply, _) in outer)
    limits = None if given_heat or np.any(s != 0) else (float(walls.min()), float(walls.max()))
    outer = [(boundary, place, area, conductance, side, *_outward(side, conductance, reference)) for boundary, place, area, conductance, side in outer]
    for _, place, area, _, _, exchange, supply in outer:
        diagonal[place] += area * exchange
        rhs[place] += area * supply
    check()
    cells = number.ravel()
    matrix = sparse.coo_matrix((np.concatenate([*values, diagonal.ravel()]), (np.concatenate([*rows, cells]), np.concatenate([*columns, cells]))),
                               shape=(mesh.cells, mesh.cells)).tocsc()
    right = rhs.ravel()
    if not (np.all(np.isfinite(matrix.data)) and np.all(np.isfinite(right))):
        raise SpatialError('not_finite', 'spatial', 'The data give coefficients that are not finite numbers.')
    try:
        factor = splu(matrix, permc_spec='MMD_AT_PLUS_A', diag_pivot_thresh=0.0, options={'SymmetricMode': True})
    except RuntimeError as error:
        raise SpatialError('singular_system', 'spatial', 'The discrete system is singular with these data.') from error
    check()
    # The heat of every face is accumulated from each correction, so the balances are corrected in the heats themselves:
    # a weak cooling is lost in the diagonal of the matrix, and small differences are lost in the final temperature.
    field = np.zeros(shape)
    through = [np.zeros_like(conductance) for conductance in inner]
    leaves = [-supply for *_, supply in outer]
    worst = np.inf
    for _ in range(CORRECTIONS + 1):
        net = -s * volume
        for (_, place, area, *_), flux in zip(outer, leaves):
            net[place] += area * flux
        for axis, heat in enumerate(through):
            net[_slice(axis, slice(None, -1), dimensions)] += heat
            net[_slice(axis, slice(1, None), dimensions)] -= heat
        defect = float(np.max(np.abs(net)))
        if defect == 0 or defect > worst / 2:
            break
        worst = defect
        change = factor.solve(-net.ravel()).reshape(shape)
        field = field + change
        through = [heat + conductance * (change[_slice(axis, slice(None, -1), dimensions)] - change[_slice(axis, slice(1, None), dimensions)])
                   for axis, (heat, conductance) in enumerate(zip(through, inner))]
        leaves = [flux + exchange * change[place] for flux, (_, place, _, _, _, exchange, _) in zip(leaves, outer)]
        check()
    net = -s * volume
    x = field.ravel()
    size = (abs(matrix) @ np.abs(x) + np.abs(right)).reshape(shape)
    fluxes, sides, leaving, exchanged = [], {}, 0.0, abs(generation)
    ends = {}
    for flux, (boundary, place, area, conductance, (fixed, _, _, value), exchange, supply) in zip(leaves, outer):
        wall = np.where(fixed, value, field[place] + reference - flux / conductance)
        heat = float(np.sum(area * flux))
        sides[boundary.id] = {'heat': heat, 'flux': flux, 'temperature': wall}
        ends[(boundary.axis, boundary.end)] = flux
        net[place] += area * flux
        leaving += heat
        exchanged += float(np.sum(np.abs(area * flux)))
    for axis in range(dimensions):
        low, high = _slice(axis, slice(None, -1), dimensions), _slice(axis, slice(1, None), dimensions)
        heat = through[axis]
        net[low] += heat
        net[high] -= heat
        area = volume / _across(widths[axis], axis, dimensions)
        density = heat / area[low]
        before = np.concatenate([-np.expand_dims(ends[(axis, 'lower')], axis), density], axis=axis)
        after = np.concatenate([density, np.expand_dims(ends[(axis, 'upper')], axis)], axis=axis)
        fluxes.append((before + after) / 2)
    residual = float(np.max(np.divide(np.abs(net), size, out=np.zeros_like(net), where=size > 0)))
    return Solution(field + reference, tuple(fluxes), sides, generation, residual, abs(leaving - generation) / exchanged if exchanged else 0.0,
                    float(np.max(np.abs(net))) / exchanged if exchanged else 0.0, limits)
