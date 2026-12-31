"""Recipe, Transform preview and Solve of one steady spatial model (``rage.spatial-execution`` v1).

The recipe holds the mesh, the material regions and the data; the equation and
the conditions are read again from the deduction on every request.
"""
import math
import re

import numpy as np

from core import unidades as un
from core.cancellation import check
from core.resultados import conjunto, eje, leer_resultados, serie

from .errors import SpatialError
from .expressions import evaluate
from .finite_volume import Boundary, solve
from .mesh import MAX_CELLS, MAX_RATIO, build
from .problem import EXECUTED_DIMENSIONS, read_problem

FORMAT = 'rage.spatial-execution'
PREVIEW = 'rage.spatial-discretization'
ENGINE = 'rage.spatial'
METHOD = 'finite_volume_sparse_lu'
MAX_REGIONS = 32
REFINEMENT = 3
RICHARDSON = 1.5    # 1/(1 - 3^-p) for p = 1; the factor of a second-order error is 1.125
RESIDUAL_TOLERANCE = 1e-10
BALANCE_TOLERANCE = 1e-9
CORNER_LIMIT = 1.0  # largest h d / k of a corner cell between unlike temperatures; the estimate stops covering the error near 2.5
NUMBER = re.compile(r'[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d{1,3})?\Z')
IDENTITY = re.compile(r'[A-Za-z][A-Za-z0-9_-]{0,63}\Z')


def _fail(code, path, message):
    raise SpatialError(code, path, message)


def _fields(value, path, required, optional=()):
    if not isinstance(value, dict) or not set(required) <= set(value) <= set(required) | set(optional):
        _fail('invalid_recipe', path, path + ': expected the fields ' + ', '.join(required) + '.')
    return value


def _text(value, path):
    if not isinstance(value, str) or len(value) > 200:
        _fail('invalid_recipe', path, path + ': expected a short text.')
    return value


def _number(value, path):
    text = _text(value, path).strip()
    if not text:
        _fail('missing_data', path, path + ': a value is missing.')
    if not NUMBER.match(text) or not math.isfinite(float(text)):
        _fail('invalid_number', path, path + ': "' + text + '" is not a number.')
    return float(text)


def _unit(unit, dimension, path, name, affine=False):
    try:
        read = un.interpretar(_text(unit, path))
    except un.ErrorUnidad as error:
        raise SpatialError('invalid_unit', path, path + ': ' + str(error)) from error
    if un.servicio.dimension_json(read['dimension']) != dimension:
        _fail('wrong_unit', path, 'The unit ' + unit + ' does not have the dimension of ' + name + '.')
    if read['afin'] and not affine:
        _fail('ambiguous_unit', path, name + ' may be a temperature difference here, so ' + unit + ' has two meanings; give it in K.')
    return unit


def _length(value, unit, path):
    return un.a_SI(_number(value, path), unit)


LENGTH = {'L': {'n': 1, 'd': 1}}


def _mesh_recipe(value, axes, path='mesh'):
    if not isinstance(value, dict) or set(value) != set(axes):
        _fail('invalid_recipe', path, path + ': expected one entry for each coordinate (' + ', '.join(axes) + ').')
    recipes = []
    for axis in axes:
        row, place = value[axis], path + '.' + axis
        if isinstance(row, dict) and 'edges' in row:
            _fields(row, place, ('edges', 'unit'))
            _unit(row['unit'], LENGTH, place + '.unit', 'a length')
            if not isinstance(row['edges'], list) or not 2 <= len(row['edges']) <= MAX_CELLS + 1:
                _fail('invalid_recipe', place, place + ': expected a list of edges.')
            recipes.append({'edges': [_length(e, row['unit'], place) for e in row['edges']]})
            continue
        _fields(row, place, ('cells', 'ratio'))
        if type(row['cells']) is not int or not 1 <= row['cells'] <= MAX_CELLS:
            _fail('invalid_cells', place, place + ': the number of cells must be between 1 and ' + format(MAX_CELLS, ',') + '.')
        ratio = _number(row['ratio'], place + '.ratio')
        if not 1 / MAX_RATIO <= ratio <= MAX_RATIO:
            _fail('invalid_ratio', place + '.ratio', place + ': the ratio of the last cell to the first must be between 0.001 and 1000.')
        recipes.append({'cells': row['cells'], 'ratio': ratio})
    return recipes


def _regions(value, axes, bounds):
    if not isinstance(value, list) or len(value) > MAX_REGIONS:
        _fail('invalid_recipe', 'regions', 'Expected at most ' + str(MAX_REGIONS) + ' regions.')
    boxes, seen = [], set()
    for number, row in enumerate(value):
        path = 'regions.' + str(number)
        _fields(row, path, ('id', 'name', 'unit', 'box'))
        if not isinstance(row['id'], str) or not IDENTITY.match(row['id']) or row['id'] in seen:
            _fail('invalid_recipe', path, path + ': every region needs its own identity.')
        seen.add(row['id'])
        if not _text(row['name'], path).strip():
            _fail('invalid_recipe', path, path + ': every region needs a name.')
        _unit(row['unit'], LENGTH, path + '.unit', 'a length')
        if not isinstance(row['box'], dict) or set(row['box']) != set(axes):
            _fail('invalid_recipe', path, path + ': the box needs two limits for each coordinate.')
        box = []
        for axis, (lower, upper) in zip(axes, bounds):
            pair = row['box'][axis]
            if not isinstance(pair, list) or len(pair) != 2:
                _fail('invalid_recipe', path, path + ': the box needs two limits for ' + axis + '.')
            low, high = (_length(v, row['unit'], path + '.' + axis) for v in pair)
            slack = 1e-9 * (upper - lower)
            if low >= high or low < lower - slack or high > upper + slack:
                _fail('region_outside_domain', path, 'The region ' + row['name'] + ' must lie inside the domain along ' + axis + ' ('
                      + format(lower, '.6g') + ' to ' + format(upper, '.6g') + ' m) with its first limit below the second.')
            box.append((lower if abs(low - lower) <= slack else low, upper if abs(high - upper) <= slack else high))
        boxes.append(box)
    return boxes


def _recipe(value, problem, bounds):
    _fields(value, 'spatialExecution', ('format', 'version', 'sourceSignature', 'mesh', 'regions', 'values', 'fields'))
    if value['format'] != FORMAT or type(value['version']) is not int or value['version'] != 1:
        _fail('invalid_recipe', 'spatialExecution', 'Expected ' + FORMAT + ' version 1.')
    if value['sourceSignature'] != problem.signature:
        _fail('outdated_recipe', 'spatialExecution.sourceSignature', 'The deduction changed after this discretization was chosen. Review it in Transform.')
    recipes, boxes = _mesh_recipe(value['mesh'], problem.axes), _regions(value['regions'], problem.axes, bounds)
    return build(problem.axes, bounds, recipes, boxes)


def _data(value, problem):
    """({name: SI number}, {name: SI value per region, background last}) for exactly the needed data."""
    constants, fields = {}, {}
    regions = [row['id'] for row in value['regions']]
    varying = {n for n in problem.data if problem.symbols[n]['dependsOn']}
    for key, wanted in (('values', set(problem.data) - varying), ('fields', varying)):
        if not isinstance(value[key], dict):
            _fail('invalid_recipe', key, key + ': expected one entry per quantity.')
        for name in value[key]:
            if name not in wanted:
                _fail('unknown_quantity', key + '.' + name, name + ' is not one of the data of this model.')
        for name in sorted(wanted):
            if name not in value[key]:
                _fail('missing_data', key + '.' + name, 'The value of ' + name + ' is missing.')

    def number(name, text, unit, path):
        found = un.a_SI(_number(text, path), unit)
        if not math.isfinite(found):
            _fail('invalid_number', path, name + ' is not a finite number in SI units.')
        if problem.symbols[name]['positive'] and found <= 0:
            _fail('premise_not_met', path, name + ' must be positive: the deduction recorded this condition.')
        if name in problem.absolute and found <= 0:
            _fail('below_absolute_zero', path, name + ' is ' + format(found, '.6g') + ' K; an absolute temperature must be positive.')
        return found
    for name, row in value['values'].items():
        path = 'values.' + name
        _fields(row, path, ('text', 'unit'))
        unit = _unit(row['unit'], problem.symbols[name]['dimension'], path + '.unit', name, name in problem.absolute)
        constants[name] = number(name, row['text'], unit, path)
    for name, row in value['fields'].items():
        path = 'fields.' + name
        _fields(row, path, ('unit', 'background', 'regions'))
        unit = _unit(row['unit'], problem.symbols[name]['dimension'], path + '.unit', name, name in problem.absolute)
        if not isinstance(row['regions'], dict) or set(row['regions']) != set(regions):
            _fail('missing_data', path, name + ' needs one value for each region.')
        inside = [number(name, row['regions'][r], unit, path + '.' + r) for r in regions]
        background = _text(row['background'], path + '.background').strip()
        fields[name] = np.array([*inside, number(name, background, unit, path + '.background') if background else math.nan])
    return constants, fields


class _Data:
    """Values of the coefficients on a mesh."""

    def __init__(self, problem, constants, fields):
        self.problem, self.constants, self.fields = problem, constants, fields

    def _environment(self, coordinates, regions, whole=False):
        environment = {**self.constants, **coordinates}
        for name, values in self.fields.items():
            found = values[regions]         # -1 selects the background, stored last
            if np.any(np.isnan(found)):
                _fail('uncovered_cell', 'fields.' + name, name + ' has no background value and some cells are outside every region.')
            missing = [n for n, axis in enumerate(self.problem.axes) if axis not in self.problem.symbols[name]['dependsOn']]
            if whole and any(found.shape[n] > 1 and np.any(np.diff(found, axis=n)) for n in missing):
                _fail('unexpected_variation', 'fields.' + name, name + ' depends only on ' + ', '.join(self.problem.symbols[name]['dependsOn'])
                      + ' in the deduction, but the regions make it change along ' + ', '.join(self.problem.axes[n] for n in missing) + '.')
            environment[name] = found
        return environment

    def _value(self, expression, environment, path):
        with np.errstate(all='ignore'):
            value = np.asarray(evaluate(expression, environment), dtype=float)
        if not np.all(np.isfinite(value)):
            _fail('not_finite', path, path + ': the data give a value that is not a finite number.')
        return value

    def cells(self, mesh):
        count = len(mesh.shape)
        coordinates = {axis: mesh.centres[n].reshape([-1 if m == n else 1 for m in range(count)]) for n, axis in enumerate(self.problem.axes)}
        environment = self._environment(coordinates, mesh.regions, whole=True)
        conductivity = np.broadcast_to(self._value(self.problem.conductivity, environment, 'conductivity'), mesh.shape)
        if np.any(conductivity <= 0):
            place = np.unravel_index(int(np.argmin(conductivity)), mesh.shape)
            _fail('nonpositive_conductivity', 'conductivity', 'The thermal conductivity is ' + format(float(conductivity.min()), '.6g') + ' W/(m K) at '
                  + ', '.join(axis + ' = ' + format(float(mesh.centres[n][place[n]]), '.4g') + ' m' for n, axis in enumerate(self.problem.axes)) + '; it must be positive.')
        return conductivity, np.broadcast_to(self._value(self.problem.source, environment, 'source'), mesh.shape)

    def _side_environment(self, mesh, side, fixed=None):
        """At the face centres of a side; ``fixed`` moves other coordinates to an end (a corner)."""
        fixed = {side.axis: side.end, **(fixed or {})}
        others = [n for n in range(len(mesh.shape)) if n not in fixed]
        coordinates, place = {}, []
        for n, axis in enumerate(self.problem.axes):
            if n in fixed:
                index = 0 if fixed[n] == 'lower' else -1
                coordinates[axis] = float(mesh.edges[n][index])
                place.append(index)
            else:
                coordinates[axis] = mesh.centres[n].reshape([-1 if m == n else 1 for m in others])
                place.append(slice(None))
        return self._environment(coordinates, mesh.regions[tuple(place)])

    def boundary(self, mesh, side):
        environment = self._side_environment(mesh, side)
        alpha, beta, gamma = (self._value(e, environment, 'conditions.' + side.id) for e in (side.alpha, side.beta, side.gamma))
        return Boundary(side.id, side.axis, side.end, alpha, beta, gamma, self._value(self.problem.conductivity, environment, 'conductivity'))

    def corner_temperature(self, mesh, side, other):
        environment = self._side_environment(mesh, side, {other.axis: other.end})
        return float(self._value(side.gamma, environment, side.id) / self._value(side.alpha, environment, side.id))

    def solve(self, mesh):
        conductivity, source = self.cells(mesh)
        return solve(mesh, conductivity, source, [self.boundary(mesh, side) for side in self.problem.sides])


def _open(request):
    if not isinstance(request, dict) or set(request) not in ({'draft', 'spatialExecution'}, {'modelo', 'spatialExecution'}):
        _fail('invalid_request', 'request', 'Expected a draft or a modelo, and spatialExecution.')
    model_id, problem = read_problem({k: v for k, v in request.items() if k != 'spatialExecution'})
    if len(problem.axes) > EXECUTED_DIMENSIONS:
        _fail('dimension_limit', 'spatial.domains', 'The model has ' + str(len(problem.axes)) + ' coordinates; one or two are executed.')
    return model_id, problem, [(float(a), float(b)) for a, b in problem.bounds]


def _axis_summary(axis, edges):
    widths = np.diff(edges)
    return {'id': axis, 'edges': [float(e) for e in edges], 'cells': len(widths), 'smallest': float(widths.min()), 'largest': float(widths.max())}


def _formulas(problem):
    """The scheme as the preview shows it. The symbols are those of the published equation."""
    t = problem.latex['unknown'].split(r'{\left(')[0].split('(')[0]
    kinds = {side.kind for side in problem.sides}
    rows = [('Balance of cell P', r'\sum_{f\in\partial P} Q_f = S_P V_P' if problem.source != 0 else r'\sum_{f\in\partial P} Q_f = 0'),
            ('Heat through an inner face, from P to its neighbour N', r'Q_f=\frac{A_f\,(%s_P-%s_N)}{d_P/\kappa_P+d_N/\kappa_N}' % (t, t))]
    if 'temperature' in kinds:
        rows.append(('Side with a given temperature', r'Q_b=\frac{\kappa_P A_b}{d_P}\,(%s_P-%s_b)' % (t, t)))
    if 'convection' in kinds:
        rows.append(('Side with convection', r'Q_b=\frac{A_b\,(%s_P-%s_\infty)}{d_P/\kappa_P+1/h}' % (t, t)))
    if 'flux' in kinds:
        rows.append(('Side with a given heat flux', r'Q_b=q_b A_b'))
    if 'insulated' in kinds:
        rows.append(('Insulated side', r'Q_b=0'))
    return [{'title': title, 'latex': latex} for title, latex in rows]


def prepare(request):
    """What Transform shows: the published problem, the data it needs and, with a recipe, its mesh."""
    model_id, problem, bounds = _open(request)
    recipe, mesh = request['spatialExecution'], None
    if recipe is not None:
        built = _recipe(recipe, problem, bounds)
        mesh = {'axes': [_axis_summary(axis, edges) for axis, edges in zip(problem.axes, built.edges)], 'cells': built.cells,
                'checkCells': built.cells * REFINEMENT ** len(problem.axes), 'regions': built.regions.tolist()}
    heat = {'M': 1, 'L': len(problem.axes) - 1, 'T': -3}
    return {'format': PREVIEW, 'version': 1, 'modelId': model_id, 'sourceSignature': problem.signature,
            'unknown': {'id': problem.unknown, 'latex': problem.latex['unknown'], 'unit': 'K'},
            'equation': {'id': problem.equation_id, 'latex': problem.latex['equation']}, 'fluxLaw': problem.latex['fourier'],
            'axes': [{'id': axis, 'lower': low, 'upper': high, 'unit': 'm'} for axis, (low, high) in zip(problem.axes, bounds)],
            'sides': [{'id': s.id, 'axis': problem.axes[s.axis], 'end': s.end, 'kind': s.kind, 'equationId': s.equation_id, 'latex': s.latex} for s in problem.sides],
            'data': [{'id': name, 'latex': problem.symbols[name]['latex'], 'unit': problem.symbols[name]['unit'], 'varies': bool(problem.symbols[name]['dependsOn']),
                      'positive': problem.symbols[name]['positive'], 'absoluteTemperature': name in problem.absolute} for name in problem.data],
            'scheme': _formulas(problem), 'heatUnit': un.unidad_SI(heat), 'limits': {'cells': MAX_CELLS, 'regions': MAX_REGIONS}, 'mesh': mesh}


def _checks(solution):
    checks = [{'id': 'linear_residual', 'valor': solution.residual, 'tolerancia': RESIDUAL_TOLERANCE, 'descripcion': 'Linear system: largest componentwise backward error'},
              {'id': 'energy_balance', 'valor': solution.balance, 'tolerancia': BALANCE_TOLERANCE, 'descripcion': 'Heat through the sides minus heat generated, relative to the heat exchanged'},
              {'id': 'cell_balance', 'valor': solution.cell_balance, 'tolerancia': BALANCE_TOLERANCE, 'descripcion': 'Largest heat imbalance of one cell, relative to the heat exchanged'}]
    if solution.limits is not None:
        low, high = solution.limits
        beyond = max(0.0, low - float(solution.temperature.min()), float(solution.temperature.max()) - high)
        checks.append({'id': 'maximum_principle', 'valor': beyond, 'tolerancia': 1e-9 * float(solution.temperature.max()), 'descripcion': 'Without generation, no temperature is outside those of the surroundings (K)'})
    return checks


def _surroundings(data, mesh, side, corner=None):
    """(conductivity, exchange coefficient, temperature) of a side at its face centres or at a corner; an exchange of
    infinity is a given temperature and one of zero has no surrounding temperature."""
    environment = data._side_environment(mesh, side, corner)
    k, alpha, beta, gamma = (data._value(e, environment, side.id) for e in (data.problem.conductivity, side.alpha, side.beta, side.gamma))
    with np.errstate(divide='ignore', invalid='ignore'):
        return k, np.where(alpha == 0, 0.0, np.where(beta == 0, np.inf, k * alpha / np.where(beta == 0, 1.0, beta))), np.where(alpha == 0, np.nan, gamma / np.where(alpha == 0, 1.0, alpha))


def _notices(problem, data, mesh):
    """Points where the exact heat is infinite, or where the mesh cannot yet resolve it and the estimate would be too low."""
    rows, marked = [], set()
    if len(mesh.shape) != 2:
        return rows, marked

    def note(code, sides, message):
        marked.update(sides)
        rows.append({'code': code, 'sides': sides, 'message': message})

    def unlike(a, b):
        return np.abs(a - b) > 1e-9 * np.maximum(np.abs(a), np.abs(b))

    for side in problem.sides:
        for other in problem.sides:
            if side.axis != 0 or other.axis != 1 or 'temperature' not in (side.kind, other.kind) and {side.kind, other.kind} != {'convection'}:
                continue
            (k, h, t), (_, g, u) = _surroundings(data, mesh, side, {1: other.end}), _surroundings(data, mesh, other, {0: side.end})
            weakest = float(min(h, g))
            if weakest == 0 or not unlike(t, u):
                continue
            text = 'The sides ' + side.id + ' and ' + other.id + ' meet at one corner with ' + format(float(t), '.6g') + ' K and ' + format(float(u), '.6g') + ' K. '
            if math.isinf(weakest):
                note('corner_jump', [side.id, other.id], text + 'The exact heat through each of them is infinite at that corner, so their heat grows as the mesh is refined. The temperature away from the corner is not affected.')
            elif weakest * max(mesh.widths[n][0 if s.end == 'lower' else -1] for n, s in enumerate((side, other))) > CORNER_LIMIT * float(k):
                note('corner_layer', [side.id, other.id], text + 'The convection there is so strong that most of the heat passes in less than ' + format(float(k) / weakest, '.2g')
                     + ' m from the corner, and the cells are larger. The heat of these sides is too low and its estimated error too. Use smaller cells next to that corner.')
        strip = mesh.regions[tuple((0 if side.end == 'lower' else -1) if n == side.axis else slice(None) for n in range(2))]
        if not data.fields or side.kind not in ('temperature', 'convection') or not np.any(np.diff(strip)):
            continue
        k, h, t = (np.broadcast_to(v, strip.shape) for v in _surroundings(data, mesh, side))
        width = mesh.widths[1 - side.axis]
        weakest, size = np.minimum(h[1:], h[:-1]), np.maximum(width[1:], width[:-1])
        jumps = (np.diff(strip) != 0) & unlike(t[1:], t[:-1]) & (weakest * size > CORNER_LIMIT * np.maximum(k[1:], k[:-1]))
        if np.any(jumps):
            note('side_jump', [side.id], 'The surrounding or given temperature of ' + side.id + ' jumps where the region changes. The exact heat is very large or infinite at that point, '
                 'so the heat of this side grows as the mesh is refined.')
    # Four materials around a point: the temperature varies there as r^p, tan^2(p pi/2) = (sum k)(sum 1/k) k1 k2 k3 k4 / (k1 k3 - k2 k4)^2.
    # The error of the heat falls as h^(2p), slower than first order when p < 1/2.
    k = np.log(data.cells(mesh)[0])
    around = np.stack([k[:-1, :-1], k[1:, :-1], k[1:, 1:], k[:-1, 1:]])
    spread = np.logaddexp.reduce(around, axis=0) + np.logaddexp.reduce(-around, axis=0)
    cross = np.abs(around[0] + around[2] - around[1] - around[3])
    slow = spread < 2 * np.log(2 * np.sinh(np.maximum(np.minimum(cross, 1400.0), 1e-300) / 2))
    if np.any(slow):
        i, j = np.argwhere(slow)[0]
        note('material_point', [s.id for s in problem.sides if s.kind in ('temperature', 'convection')], 'At ' + problem.axes[0] + ' = ' + format(float(mesh.edges[0][i + 1]), '.4g') + ' m, '
             + problem.axes[1] + ' = ' + format(float(mesh.edges[1][j + 1]), '.4g') + ' m two conducting materials touch only at one point. The heat through that point converges very slowly with the mesh: '
             'the heat of the sides and the temperatures may be far from exact, and the estimated errors are too low.')
    return rows, marked


def _estimate(problem, coarse, fine, mesh):
    centre = tuple(slice(REFINEMENT // 2, None, REFINEMENT) for _ in problem.axes)
    difference = RICHARDSON * np.abs(coarse.temperature - fine.temperature[centre])
    place = np.unravel_index(int(np.argmax(difference)), mesh.shape)
    volume = np.ones(mesh.shape)
    for n, width in enumerate(mesh.widths):
        volume = volume * width.reshape([-1 if m == n else 1 for m in range(len(mesh.shape))])
    return {'method': 'cells_cut_in_three', 'factor': RICHARDSON, 'maximum': float(difference.max()),
            'rootMeanSquare': float(np.sqrt(np.sum(difference ** 2 * volume) / np.sum(volume))),
            'location': [float(mesh.centres[n][place[n]]) for n in range(len(problem.axes))],
            'sides': {s.id: RICHARDSON * abs(coarse.sides[s.id]['heat'] - fine.sides[s.id]['heat']) for s in problem.sides}}


def resolve(request):
    """Solve the published problem with the recipe and return a common result set."""
    model_id, problem, bounds = _open(request)
    recipe = request['spatialExecution']
    if recipe is None:
        _fail('missing_recipe', 'spatialExecution', 'Choose the mesh in Transform first.')
    mesh = _recipe(recipe, problem, bounds)
    data = _Data(problem, *_data(recipe, problem))
    check()
    solution = data.solve(mesh)
    check()
    fine = data.solve(mesh.refined(REFINEMENT))
    check()
    lowest = min(float(solution.temperature.min()), *(float(np.min(s['temperature'])) for s in solution.sides.values()))
    if lowest <= 0:
        _fail('below_absolute_zero', 'spatial', 'With these data the temperature falls to ' + format(lowest, '.6g') + ' K. The given heat leaves faster than a real body allows; review the data.')
    for found, which in ((solution, 'chosen'), (fine, 'check')):
        failed = [row for row in _checks(found) if not row['valor'] <= row['tolerancia']]
        if failed:
            _fail('not_accurate', 'spatial', 'The solution on the ' + which + ' mesh is not accurate enough: ' + '; '.join(row['descripcion'] + ' is ' + format(row['valor'], '.2e') for row in failed)
                  + '. The numbers of this problem (cell sizes, conductivities, exchange with the surroundings) differ too much for this calculation.')
    return _publish(request, model_id, problem, recipe, mesh, data, solution, fine)


def _publish(request, model_id, problem, recipe, mesh, data, solution, fine):
    axes, count = problem.axes, len(problem.axes)
    estimate = _estimate(problem, solution, fine, mesh)
    # Where the temperature is uniform no heat flows, so no point can spoil it.
    notices, marked = _notices(problem, data, mesh) if np.ptp(solution.temperature) > 1e-12 * float(solution.temperature.max()) else ([], set())
    heat_unit = un.unidad_SI({'M': 1, 'L': count - 1, 'T': -3})
    series = [serie('temperature', 'Temperature', 'K', axes, solution.temperature.tolist())]
    for n, axis in enumerate(axes):
        series.append(serie('heat_flux_' + axis, 'Heat flux along ' + axis, 'W/m^2', axes, solution.fluxes[n].tolist()))
    for side in problem.sides:
        along = [a for n, a in enumerate(axes) if n != side.axis]
        found = solution.sides[side.id]
        shape = tuple(len(mesh.centres[n]) for n in range(count) if n != side.axis)
        series += [serie('heat:' + side.id, 'Heat leaving through ' + side.id, heat_unit, [], found['heat']),
                   serie('side_flux:' + side.id, 'Outward heat flux on ' + side.id, 'W/m^2', along, np.broadcast_to(found['flux'], shape).tolist()),
                   serie('side_temperature:' + side.id, 'Temperature of ' + side.id, 'K', along, np.broadcast_to(found['temperature'], shape).tolist())]
    series.append(serie('generation', 'Heat generated inside', heat_unit, [], solution.generation))
    checks = _checks(solution)
    report = {'version': 1, 'sourceSignature': problem.signature, 'recipe': recipe, 'unknown': problem.unknown,
              'axes': [_axis_summary(axis, edges) for axis, edges in zip(axes, mesh.edges)], 'cells': mesh.cells, 'checkCells': mesh.cells * REFINEMENT ** count,
              'regions': mesh.regions.tolist(), 'heatUnit': heat_unit,
              'sides': [{'id': s.id, 'axis': axes[s.axis], 'end': s.end, 'kind': s.kind, 'meshDependent': s.id in marked} for s in problem.sides],
              'errorEstimate': estimate, 'notices': notices}
    result = conjunto(str(model_id) + '.spatial', 'Steady temperature field', 'resuelto',
                      {'motor': ENGINE, 'metodo': METHOD, 'firma': None, 'spatial': report},
                      [eje(axis, axis, 'coordenada', 'm', mesh.centres[n]) for n, axis in enumerate(axes)], series, verificaciones=checks, modeloId=model_id)
    return leer_resultados(result)
