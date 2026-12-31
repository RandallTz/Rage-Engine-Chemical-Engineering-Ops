"""The recipe ``rage.spatial-execution`` v1: mesh, regions and data chosen by the user, checked against the published problem."""
import math
import re

import numpy as np

from core import unidades as un

from .errors import SpatialError
from .expressions import evaluate
from .means import means
from .finite_volume import Coefficients
from .structured import MAX_CELLS, MAX_RATIO, build

FORMAT = 'rage.spatial-execution'
MAX_REGIONS = 32
MOST = max(MAX_CELLS.values())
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
        _fail('ambiguous_unit', path, name + ' may be a difference here, so ' + unit + ' has two meanings; give it in K.')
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
            if not isinstance(row['edges'], list) or not 2 <= len(row['edges']) <= MOST + 1:
                _fail('invalid_recipe', place, place + ': expected a list of edges.')
            recipes.append({'edges': [_length(e, row['unit'], place) for e in row['edges']]})
            continue
        _fields(row, place, ('cells', 'ratio'))
        if type(row['cells']) is not int or not 1 <= row['cells'] <= MOST:
            _fail('invalid_cells', place, place + ': the number of cells must be between 1 and ' + format(MOST, ',') + '.')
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


def read_mesh(value, problem, bounds):
    _fields(value, 'spatialExecution', ('format', 'version', 'sourceSignature', 'mesh', 'regions', 'values', 'fields'))
    if value['format'] != FORMAT or type(value['version']) is not int or value['version'] != 1:
        _fail('invalid_recipe', 'spatialExecution', 'Expected ' + FORMAT + ' version 1.')
    if value['sourceSignature'] != problem.signature:
        _fail('outdated_recipe', 'spatialExecution.sourceSignature', 'The deduction changed after this discretization was chosen. Review it in Transform.')
    recipes, boxes = _mesh_recipe(value['mesh'], problem.axes), _regions(value['regions'], problem.axes, bounds)
    return build(problem.axes, bounds, recipes, boxes, len(problem.fields))


def read_data(value, problem):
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
            _fail('below_absolute_zero', path, name + ' is ' + format(found, '.6g') + ' K; this absolute scale starts at zero.')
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


UNEVEN = 0.5        # standard deviation of a term inside its cells, over its size, from which the result says that the mesh does not follow it


class Data:
    """Values of the coefficients of a problem at the points of any mesh."""

    def __init__(self, problem, constants, fields):
        self.problem, self.constants, self.fields = problem, constants, fields

    def environment(self, points, regions):
        """``points``: (n, axes); ``regions``: (n,), -1 for the background."""
        found = {**self.constants, **{axis: points[:, n] for n, axis in enumerate(self.problem.axes)}}
        for name, values in self.fields.items():
            found[name] = values[regions]         # -1 selects the background, stored last
            if np.any(np.isnan(found[name])):
                _fail('uncovered_cell', 'fields.' + name, name + ' has no background value and some cells are outside every region.')
        return found

    def value(self, expression, environment, path, count):
        with np.errstate(all='ignore'):
            value = np.asarray(evaluate(expression, environment), dtype=float)
        if not np.all(np.isfinite(value)):
            _fail('not_finite', path, path + ': the data give a value that is not a finite number.')
        return np.broadcast_to(value, (count,))

    def _check_dependence(self, mesh, environment):
        """A quantity may jump only through faces whose normal lies along the coordinates it depends on."""
        owner = mesh.owner[:mesh.inner]
        for name in self.fields:
            missing = [n for n, axis in enumerate(self.problem.axes) if axis not in self.problem.symbols[name]['dependsOn']]
            jumps = environment[name][owner] != environment[name][mesh.neighbour]
            wrong = [n for n in missing if np.any(np.abs(mesh.normals[:mesh.inner][jumps, n]) > 1e-9)]
            if wrong:
                _fail('unexpected_variation', 'fields.' + name, name + ' depends only on ' + ', '.join(self.problem.symbols[name]['dependsOn'])
                      + ' in the deduction, but the regions make it change along ' + ', '.join(self.problem.axes[n] for n in wrong) + '.')

    def coefficients(self, mesh):
        problem, n, faces = self.problem, mesh.cells, len(mesh.owner) - mesh.inner
        cells = self.environment(mesh.centres, mesh.regions)
        self._check_dependence(mesh, cells)
        outer = mesh.owner[mesh.inner:]
        walls = self.environment(mesh.face_centres[mesh.inner:], mesh.regions[outer])
        count, order = len(problem.balances), {b.field: i for i, b in enumerate(problem.balances)}
        diffusion, uneven = np.empty((count, n)), []
        for i, balance in enumerate(problem.balances):
            place = 'balances.' + balance.field + '.diffusion'
            k = self.value(balance.diffusion, cells, place, n)
            if np.any(k <= 0):
                self._nonpositive(mesh, balance.field, place, k)
            # The mean of 1/K is the resistance of the cell, whatever K does inside.
            (resistance,), spread = self.means([1 / balance.diffusion], cells, mesh.centres, mesh.cell_sizes, place, body=False)
            if np.any(resistance <= 0):
                self._nonpositive(mesh, balance.field, place, resistance)
            varies = np.any(spread)
            diffusion[i] = 1 / resistance if varies else k
            if np.max(spread[0] / resistance) > UNEVEN:
                uneven.append((balance.field, 'flux coefficient', None))
        # The terms of all the balances share the pieces of each cell, so what one balance gives another receives.
        terms = [(i, None, b.source) for i, b in enumerate(problem.balances)] + [(i, order[other], f) for i, b in enumerate(problem.balances) for other, f in b.reaction.items()]
        found, spread = self.means([e for *_, e in terms], cells, mesh.centres, mesh.cell_sizes, 'balances.source')
        source, reaction = found[:count], np.zeros((count, count, n))
        for (i, other, _), row, wide in zip(terms, found, spread):
            field = problem.balances[i].field
            if other is not None:
                reaction[i, other] = row
            if np.any(wide) and np.sum(wide * mesh.volumes) > UNEVEN * np.sum(np.hypot(row, wide) * mesh.volumes):
                uneven.append((field, 'source' if other is None else 'reaction rate', None))
        robin, face = np.empty((3, count, faces)), np.empty((count, faces))
        for condition in problem.conditions:
            rows, i = mesh.on(condition.side), order[condition.field]
            environment = {k: v[rows] if np.ndim(v) else v for k, v in walls.items()}
            sizes = mesh.face_sizes[rows] if mesh.face_sizes is not None else None
            found, spread = self.means([condition.alpha, condition.beta, condition.gamma, problem.balances[i].diffusion], environment, mesh.face_centres[mesh.inner:][rows], sizes, 'conditions.' + condition.side)
            robin[:, i, rows], face[i, rows] = found[:3], found[3]
            areas = mesh.areas[mesh.inner:][rows]
            if any(np.any(wide) and np.sum(wide * areas) > UNEVEN * np.sum(np.hypot(row, wide) * areas) for row, wide in zip(found, spread)):
                uneven.append((condition.field, 'condition', condition.side))
        return Coefficients(diffusion, source, reaction, *robin, face, tuple(dict.fromkeys(uneven)))

    def _nonpositive(self, mesh, field, place, values):
        worst = int(np.argmin(values))
        _fail('nonpositive_diffusion', place, 'The coefficient of the flux of ' + field + ' is ' + format(float(values[worst]), '.6g') + ' (SI) at '
              + ', '.join(axis + ' = ' + format(float(mesh.centres[worst, a]), '.4g') + ' m' for a, axis in enumerate(self.problem.axes)) + '; it must be positive.')

    def means(self, expressions, environment, centres, sizes, place, body=True):
        """Means over boxes, and how much each expression varies inside them. Data that do not depend on position are used as they are."""
        count = len(centres)
        names = {s.name for e in expressions for s in e.free_symbols}
        if not names & set(self.problem.axes):
            return np.stack([self.value(e, environment, place, count) for e in expressions]), np.zeros((len(expressions), count))
        if sizes is None:
            _fail('unknown_cell_shape', place, place + ' depends on position, and this mesh does not say the sizes of its cells.')
        axes = self.problem.axes
        found, spread = means(expressions, environment, {a: centres[:, n] - sizes[:, n] / 2 for n, a in enumerate(axes)}, {a: centres[:, n] + sizes[:, n] / 2 for n, a in enumerate(axes)}, place, body)
        if not np.all(np.isfinite(found)):
            _fail('not_finite', place, place + ': the data give a value that is not a finite number.')
        return found, spread

    def surroundings(self, condition, points, regions):
        """(K, exchange coefficient, value) of a condition at points of its side. An infinite exchange is a given value;
        with none there is no surrounding value."""
        balance = next(b for b in self.problem.balances if b.field == condition.field)
        environment = self.environment(points, regions)
        k, alpha, beta, gamma = (self.value(e, environment, 'conditions.' + condition.side, len(points)) for e in (balance.diffusion, condition.alpha, condition.beta, condition.gamma))
        with np.errstate(divide='ignore', invalid='ignore'):
            return (k, np.where(alpha == 0, 0.0, np.where(beta == 0, np.inf, k * alpha / np.where(beta == 0, 1.0, beta))),
                    np.where(alpha == 0, np.nan, gamma / np.where(alpha == 0, 1.0, alpha)))
