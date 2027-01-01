"""The recipe ``rage.spatial-execution``: mesh, regions and data chosen by the user, checked against the published problem.

Version 1 is a steady model. Version 2 is a model that depends on time and adds ``time``.
"""
import heapq
import math
import re
from bisect import bisect_left
from copy import copy
from dataclasses import dataclass, replace
from functools import partial

import numpy as np
from sympy import Mul, Rational

from core import unidades as un

from .changes import Turns, Watch
from .errors import SpatialError
from .digits import LOST, beside, kept, refuse
from .expressions import evaluate, fixed, gathered, groups_of, proportion, separated, steps, symbol
from .finite_volume import Coefficients
from .means import AT_ONCE, bounds, means, nested
from .structured import MAX_CELLS, MAX_RATIO, build

FORMAT = 'rage.spatial-execution'
MAX_REGIONS = 32
MAX_INTERVALS = 500
NOTHING = 1e-200
TOLERANCES = (1e-8, 1e-2)       # of the range of each field, for the error of one step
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


@dataclass(frozen=True)
class Times:
    """When the results are given, in seconds, and how exact each step is."""
    begins: float
    duration: float
    intervals: int
    tolerance: float

    @property
    def instants(self):
        return self.begins + self.duration * np.arange(self.intervals + 1) / self.intervals


def read_times(value, problem):
    row = _fields(value['time'], 'time', ('duration', 'unit', 'intervals', 'tolerance'))
    unit = _unit(row['unit'], {'T': {'n': 1, 'd': 1}}, 'time.unit', 'the duration')
    duration, tolerance = un.a_SI(_number(row['duration'], 'time.duration'), unit), _number(row['tolerance'], 'time.tolerance')
    if not (math.isfinite(duration) and duration > 0):
        _fail('invalid_time', 'time.duration', 'The duration must be positive.')
    if type(row['intervals']) is not int or not 1 <= row['intervals'] <= MAX_INTERVALS:
        _fail('invalid_time', 'time.intervals', 'The number of intervals must be between 1 and ' + str(MAX_INTERVALS) + '.')
    if not TOLERANCES[0] <= tolerance <= TOLERANCES[1]:
        _fail('invalid_time', 'time.tolerance', 'The tolerance must be between ' + format(TOLERANCES[0], 'g') + ' and ' + format(TOLERANCES[1], 'g') + '.')
    times = Times(float(problem.begins), duration, row['intervals'], tolerance)
    if np.any(np.diff(times.instants) < 1e-9 * duration / row['intervals'] + 1e-12 * abs(times.begins)):
        _fail('invalid_time', 'time.duration', 'The duration is too short next to the instant at which the model starts.')
    return times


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
    if not isinstance(value, dict) or value.get('format') != FORMAT or type(value.get('version')) is not int or value['version'] not in (1, 2):
        _fail('invalid_recipe', 'spatialExecution', 'Expected ' + FORMAT + ' version 1 or 2.')
    _fields(value, 'spatialExecution', ('format', 'version', 'sourceSignature', 'mesh', 'regions', 'values', 'fields', *(('time',) if value['version'] == 2 else ())))
    if value['sourceSignature'] != problem.signature:
        _fail('outdated_recipe', 'spatialExecution.sourceSignature', 'The deduction changed after this discretization was chosen. Review it in Transform.')
    if (value['version'] == 2) != (problem.time is not None):
        _fail('invalid_recipe', 'spatialExecution.version', 'Version 2 is for a model that depends on time, and version 1 for a steady one.')
    recipes, boxes = _mesh_recipe(value['mesh'], problem.axes), _regions(value['regions'], problem.axes, bounds)
    return build(problem.axes, bounds, recipes, boxes, len(problem.fields), problem.time is not None)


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


SMOOTH = 1e-4       # relative change of the coefficient of the flux inside a cell, squared, that needs no second look
SEEN = 3e-3         # how well the inner means must repeat the mean of the whole cell
PLAIN = 1e140       # a factor between 1/PLAIN and PLAIN keeps its digits beside any other, and in its square
GIVEN = 1000        # largest exponent written as a number: a whole power has bounds of its own, whatever the sign of its base
NEAR = 10.0         # times the largest value found: how much larger one that was not found may be
KEPT = 64           # intervals between turns whose means are kept
LOOKS, SOME = 200, 64       # intervals of time, and places of each region, where the largest value is looked for
EXAMINED, MOMENTS = 1000, 9     # places, and instants of each interval between turns, where the digits of the data are looked at first
NARROWEST = 1e3     # times its mean in a cell: the most that a change inside it is taken to be, where the mean may be only what is left of opposite parts
POINTS = {1: 64, 2: 16, 3: 8}       # along each coordinate of a cell, where the ends of a term are looked for
ALIKE = 0.1         # how well the spread of those points must repeat the one of the cell
UNEVEN = 0.5        # standard deviation of a term inside its cells, over its size, from which the result says that the mesh does not follow it


def digits_lost(factors, body):
    """Whether a factor may be too small to keep its digits, or its square too large, where the others make it an amount that counts:
    of (x/(1000 w))^40 (y/(1000 w))^40 the numbers alone are 1e-324, and what depends on x or on y is 1e160."""
    with np.errstate(all='ignore'):
        total = np.abs(math.prod(factors))
        reference = np.max(total) if body else total
        others = [math.prod([1.0] + [np.abs(f) for m, f in enumerate(factors) if m != n]) for n in range(len(factors))]
        return not all(np.all(other / PLAIN <= 1e-12 * reference) for other in others)


def _changes_much(row, wide, sizes):
    """Whether what is given changes much inside the cells: ``row`` is its mean in each one, and ``wide`` its standard deviation."""
    return bool(np.any(wide) and np.sum(wide * sizes) > UNEVEN * np.sum(np.hypot(row, wide) * sizes))


def times(ends, size):
    """The ``_ends`` of a term when it is multiplied by a number in each cell."""
    return np.stack([*np.sort(ends[:2] * size, axis=0), ends[2] * np.abs(size)])


def _without_tails(found, spread):
    """The means without the tail of a function such as exp(-t^2). Where the tail is all that there is, nothing is uneven either."""
    return np.where(np.abs(found) < NOTHING, 0.0, found), np.where(np.hypot(found, spread) < NOTHING, 0.0, spread)


class Data:
    """Values of the coefficients of a problem at the points of any mesh; ``at`` fixes the instant of a model that depends on time."""

    def __init__(self, problem, constants, fields):
        self.problem, self.constants, self.fields, self.stops, self.inside, self.kept, self.doubts = problem, constants, fields, (), None, {}, ()
        self.turns = Turns(problem.time)
        plain = self._exponents
        self.problem = problem = replace(problem, balances=tuple(replace(b, diffusion=plain(b.diffusion), source=plain(b.source), reaction={j: plain(e) for j, e in b.reaction.items()}, capacity=plain(b.capacity)) for b in problem.balances),
                                         conditions=tuple(replace(c, alpha=plain(c.alpha), beta=plain(c.beta), gamma=plain(c.gamma)) for c in problem.conditions), starts=tuple(replace(s, value=plain(s.value)) for s in problem.starts))
        if problem.driven_in_time:
            self.problem = replace(problem, balances=tuple(replace(b, source=self.turns.without(b.source)) for b in problem.balances),
                                   conditions=tuple(replace(c, gamma=self.turns.without(c.gamma)) for c in problem.conditions))
            for argument in self.turns.arguments.values():
                moves = {str(s) for s in argument.free_symbols} & set(problem.axes)
                if moves:
                    _fail('moving_change', 'spatial', 'A source or a condition has the absolute value of an expression that contains ' + problem.time + ' and ' + ', '.join(sorted(moves))
                          + ': the place where it turns moves through the body, and the steps cannot end there. Use an expression without abs that joins the time and the place.')

    def _exponents(self, expression):
        """The expression with its exponents as numbers when they are data without a place: a square is not a power of any exponent."""
        known = {symbol(n): Rational(repr(float(v))) for n, v in self.constants.items() if abs(v) <= GIVEN}
        return expression.replace(lambda e: e.is_Pow and bool(e.exp.free_symbols & known.keys()), lambda e: e.base ** e.exp.xreplace(known))

    def during(self, begins, ends):
        """The same data, once the instants at which they turn between ``begins`` and ``ends`` are known."""
        self.kept = {}
        found, regions = copy(self), max([len(v) for v in self.fields.values()], default=1)
        rows = [{**self.constants, **{name: float(values[n]) for name, values in self.fields.items()}} for n in range(regions)]
        with np.errstate(all='ignore'):
            found.stops = (begins, *self.turns.instants([row for row in rows if not any(map(math.isnan, row.values()))], begins, ends), ends) if self.turns.arguments else (begins, ends)
        return found

    def exact(self, mesh):
        """The same data, with the terms that would lose their digits written in a form that keeps them. One that has none is refused."""
        problem, found = self.problem, copy(self)
        found.doubts, order = [], {field: i for i, field in enumerate(problem.fields)}
        cells = np.unique(np.linspace(0, mesh.cells - 1, EXAMINED).astype(int))
        looks = [self]
        if self.stops:
            looks = [self.at(t, (a + b) / 2) for a, b in zip(self.stops, self.stops[1:]) for t in np.linspace(a, b, max(3, MOMENTS if len(self.stops) < 20 else 3))]

        still = {name: float(v) for name, v in self.constants.items() if name != problem.time}
        ranges = {**still, **{name: (float(np.nanmin(v)), float(np.nanmax(v))) for name, v in self.fields.items()},
                  **{axis: (float(mesh.face_centres[:, n].min()), float(mesh.face_centres[:, n].max())) for n, axis in enumerate(problem.axes)}}
        if self.stops:
            ranges[problem.time] = (self.stops[0], self.stops[-1])
        for name, argument in self.turns.arguments.items():     # a sign that never changes in this duration is a number
            with np.errstate(all='ignore'):
                low, high = (float(v) for v in bounds(argument, ranges))
            ranges[name] = (-1.0 if not low > 0 else 1.0, 1.0 if not high < 0 else -1.0)

        def written(expression, path, points, regions, sizes=None, row=None):
            moves = self.turns.move(expression)
            form, part, error = kept(expression, [d.environment(points, regions) for d in (looks if moves else looks[:1])], still, ranges, sizes is None, self.turns.arguments)
            if part > LOST:
                if sizes is None:
                    refuse(path, part)
                # Perhaps what counts is between those places and instants. The steps look at every instant, and the means at every place.
                if moves:
                    found.doubts.append((path, *row, error))
                else:
                    try:
                        largest = float(np.max(np.abs(self.means([form], self.environment(points, regions), points, sizes, path)[0])))
                    except SpatialError:        # what is left is only rounding, and has no mean
                        refuse(path, part)
                    beside(error, largest, path)
            return form
        body, boxes = (mesh.centres[cells], mesh.regions[cells]), mesh.cell_sizes[cells]

        def on(c):
            faces = mesh.inner + mesh.on(c.side)
            faces = faces[np.unique(np.linspace(0, len(faces) - 1, EXAMINED).astype(int))]
            return mesh.face_centres[faces], mesh.regions[mesh.owner[faces]], np.zeros((len(faces), len(problem.axes))) if mesh.face_sizes is None else mesh.face_sizes[faces - mesh.inner], (order[c.field], mesh.cells + mesh.on(c.side))
        balances = tuple(replace(b, diffusion=written(b.diffusion, 'balances.' + b.field + '.diffusion', *body), source=written(b.source, 'balances.' + b.field + '.source', *body, boxes, (order[b.field], slice(mesh.cells))),
                                 reaction={j: written(e, 'balances.' + b.field + '.source', *body, boxes) for j, e in b.reaction.items()},
                                 capacity=written(b.capacity, 'balances.' + b.field + '.capacity', *body)) for b in problem.balances)
        conditions = tuple(replace(c, **{part: written(getattr(c, part), 'conditions.' + c.side, *on(c)) for part in ('alpha', 'beta', 'gamma')}) for c in problem.conditions)
        found.problem = replace(problem, balances=balances, conditions=conditions, starts=tuple(replace(s, value=written(s.value, 'starts.' + s.field, *body, boxes)) for s in problem.starts))
        found.kept = {}
        return found

    def confirm(self, largest):
        """Refuse what had lost its digits where ``exact`` looked, and was not much larger at any step. ``largest``: (fields, cells and faces of the sides)."""
        for path, i, at, error in self.doubts:
            beside(error, float(np.max(largest[i, at])), path)

    def at(self, instant, inside=None):
        """The data at one instant, as they are in the interval between turns that contains ``inside``; by default, the one that ends at the instant."""
        found = copy(self)
        if inside is None:
            number = min(max(bisect_left(self.stops, instant), 1), len(self.stops) - 1)
            inside = (self.stops[number - 1] + self.stops[number]) / 2
        found.constants, found.inside = {**self.constants, self.problem.time: float(instant)}, inside
        return found

    def environment(self, points, regions):
        """``points``: (n, axes); ``regions``: (n,), -1 for the background."""
        found = {**self.constants, **{axis: points[:, n] for n, axis in enumerate(self.problem.axes)}}
        for name, values in self.fields.items():
            found[name] = values[regions]         # -1 selects the background, stored last
            if np.any(np.isnan(found[name])):
                _fail('uncovered_cell', 'fields.' + name, name + ' has no background value and some cells are outside every region.')
        return found if self.inside is None else self.turns.signs(found, self.inside)

    def value(self, expression, environment, path, count, tails=True):
        with np.errstate(all='ignore'):
            value = np.asarray(evaluate(expression, environment), dtype=float)
        if not np.all(np.isfinite(value)):
            _fail('not_finite', path, path + ': the data give a value that is not a finite number.')
        if not tails:
            return np.broadcast_to(value, (count,))
        # The tail of a function such as exp(-t^2) ends in numbers that are written with only a few digits, and no balance closes with them.
        return np.broadcast_to(np.where(np.abs(value) < NOTHING, 0.0, value), (count,))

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
        cells, walls = self._places(mesh)
        self._check_dependence(mesh, cells)
        count, order = len(problem.balances), {b.field: i for i, b in enumerate(problem.balances)}
        diffusion, lines, apart, uneven, inside = np.empty((count, n)), [None] * count, [0.0] * count, [], []
        for i, balance in enumerate(problem.balances):
            place = 'balances.' + balance.field + '.diffusion'
            k = self.value(balance.diffusion, cells, place, n, tails=False)
            lines[i] = k
            if np.any(k <= 0):
                self._nonpositive(mesh, balance.field, place, k)
            (resistance, mean), changes = self._whole(balance.diffusion, cells, mesh, place)
            for found in (resistance, mean):
                if np.any(found <= 0):
                    self._nonpositive(mesh, balance.field, place, found)
            diffusion[i] = k
            if changes:
                lines[i], apart[i] = self._through(mesh, balance.diffusion, cells, 1 / resistance, np.maximum(mean, 1 / resistance), place)
                diffusion[i] = np.exp(np.mean(np.log(lines[i]), axis=1))
                if np.max(mean * resistance) > 1 + UNEVEN ** 2:
                    uneven.append((balance.field, 'flux coefficient', None))
        # The terms of all the balances share the pieces of each cell, so what one balance gives another receives.
        terms = [(i, None, b.source) for i, b in enumerate(problem.balances)] + [(i, order[other], f) for i, b in enumerate(problem.balances) for other, f in b.reaction.items()]
        moves = lambda e: self.inside is not None and self.turns.move(e)      # ``spreads`` tells of these, at every step
        found, spread = self.means([e for *_, e in terms], cells, mesh.centres, mesh.cell_sizes, 'balances.source')
        source, reaction = found[:count], np.zeros((count, count, n))
        for (i, other, term), row, wide in zip(terms, found, spread):
            field = problem.balances[i].field
            if other is not None:
                reaction[i, other] = row
            if not moves(term) and np.any(wide):
                inside.append((i, 'source' if other is None else 'reaction rate', other, row, wide, self._ends(mesh, term, row, wide)))
            if not moves(term) and _changes_much(row, wide, mesh.volumes):
                uneven.append((field, 'source' if other is None else 'reaction rate', None))
        capacity = np.zeros((count, n))
        if problem.time is not None:
            found, spread = self.means([b.capacity for b in problem.balances], cells, mesh.centres, mesh.cell_sizes, 'balances.capacity')
            started, wide = self._started(mesh, cells)
            for i, balance in enumerate(problem.balances):
                capacity[i] = found[i]
                if np.any(capacity[i] <= 0):
                    _fail('nonpositive_capacity', 'balances.' + balance.field + '.capacity', 'The coefficient of the rate of ' + balance.field + ' is ' + format(float(capacity[i].min()), '.6g')
                          + ' (SI) with these data; it must be positive, or the field would change against what enters.')
                if np.max(spread[i] / found[i]) > UNEVEN:
                    uneven.append((balance.field, 'coefficient of the rate', None))
                if np.any(wide[i]):
                    start = next(s.value for s in problem.starts if s.field == balance.field)
                    inside.append((i, 'value at the start', None, started[i], wide[i], self._ends(mesh, start, started[i], wide[i])))
                change = np.sum(np.abs(started[i] - np.average(started[i], weights=mesh.volumes)) * mesh.volumes)
                if np.any(wide[i]) and np.sum(wide[i] * mesh.volumes) > UNEVEN * change:
                    uneven.append((balance.field, 'value at the start', None))
        robin, face = np.empty((3, count, faces)), np.empty((count, faces))
        for condition in problem.conditions:
            rows, i = mesh.on(condition.side), order[condition.field]
            environment = {k: v[rows] if np.ndim(v) else v for k, v in walls.items()}
            sizes = mesh.face_sizes[rows] if mesh.face_sizes is not None else None
            diffusion_of = problem.balances[i].diffusion
            found, spread = self.means([condition.alpha, condition.beta, condition.gamma, diffusion_of], environment, mesh.face_centres[mesh.inner:][rows], sizes, 'conditions.' + condition.side)
            robin[:, i, rows], face[i, rows] = found[:3], found[3]
            areas = mesh.areas[mesh.inner:][rows]
            apart[i] = max(apart[i], self._beside(mesh, condition, problem.balances[i].diffusion, environment, rows, sizes))
            if any(_changes_much(row, wide, areas) for e, row, wide in zip((condition.alpha, condition.beta, condition.gamma, diffusion_of), found, spread) if not moves(e)):
                uneven.append((condition.field, 'condition', condition.side))
        along = None
        if any(np.ndim(row) == 2 for row in lines):
            along = np.stack([row if np.ndim(row) == 2 else np.repeat(row[:, None], len(problem.axes), axis=1) for row in lines])
        return Coefficients(diffusion, source, reaction, *robin, face, capacity, tuple(dict.fromkeys(uneven)), along, tuple(apart), tuple(inside))

    def _ends(self, mesh, expression, mean, spread):
        """(3, cells): the least and the largest value of a term in each cell, and how far it goes and comes back along a line there. Not a number where points at equal distances do not show all that it does."""
        axes, found = len(self.problem.axes), np.full((3, mesh.cells), np.nan)
        if mesh.cell_sizes is None:
            return found
        places = (np.arange(POINTS[axes]) + 0.5) / POINTS[axes] - 0.5
        offsets = np.stack([g.ravel() for g in np.meshgrid(*[places] * axes, indexing='ij')], axis=1)
        written, some = steps(expression), np.flatnonzero(spread > 0)
        for rows in np.array_split(some, max(1, math.ceil(len(some) * len(offsets) / AT_ONCE))) if len(some) else ():
            points = (mesh.centres[rows][:, None] + mesh.cell_sizes[rows][:, None] * offsets).reshape(-1, axes)
            with np.errstate(all='ignore'):
                values = np.broadcast_to(evaluate(written, self.environment(points, np.repeat(mesh.regions[rows], len(offsets)))), (len(points),)).reshape(len(rows), -1)
                seen = np.abs(np.std(values, axis=1) / spread[rows] - 1) < ALIKE
                seen &= np.abs(np.mean(values, axis=1) - mean[rows]) < ALIKE * spread[rows]
            back, lines = np.zeros(len(rows)), values.reshape(len(rows), *[len(places)] * axes)
            for axis in range(axes):
                for line in (np.moveaxis(lines, axis + 1, -1), -np.moveaxis(lines, axis + 1, -1)):
                    before, after = np.minimum.accumulate(line, axis=-1), np.minimum.accumulate(line[..., ::-1], axis=-1)[..., ::-1]
                    back = np.maximum(back, np.max((line - np.maximum(before, after)).reshape(len(rows), -1), axis=1))
            found[:, rows] = np.where(seen, (np.min(values, axis=1), np.max(values, axis=1), back), np.nan)
        return found

    def _through(self, mesh, k, cells, lowest, highest, place):
        """((cells, axes), how far apart): the coefficient that gives what passes through each cell along each axis.

        Lines along the flow that exchange nothing between them pass the least, and planes across it that are uniform pass the
        most. Both agree when K changes only along the flow (its resistances add) or only across it (its conductances add).
        Otherwise the middle of the two is used, and how far apart they are is told. Both lie between 1/mean(1/K) and mean(K).
        """
        axes, found, apart = self.problem.axes, [], 0.0
        for a, axis in enumerate(axes):
            across = [x for x in axes if x != axis]
            still, moving = k.as_independent(symbol(axis), as_Add=False)
            if not {s.name for s in moving.free_symbols} & set(across):
                (first,), _ = self.means([still], cells, mesh.centres, mesh.cell_sizes, place, body=False)
                (second,), _ = self.means([1 / moving], cells, mesh.centres, mesh.cell_sizes, place, body=False)
                found.append(first / second)
                continue
            low, high = lowest.copy(), highest.copy()
            rows = np.flatnonzero(highest > lowest * (1 + SMOOTH))
            if len(rows):
                part = {name: v[rows] if np.ndim(v) else v for name, v in cells.items()}
                least = self._nested(k, [axis], part, mesh, rows, lowest, highest)
                most = self._nested(k, across, part, mesh, rows, lowest, highest)
                # A mean over a few points that did not see everything is not used.
                low[rows], high[rows] = np.fmax(least[0], low[rows]), np.fmin(most[1], high[rows])
            low, high = np.minimum(low, high), np.maximum(low, high)
            apart = max(apart, float(np.max(high / low - 1)))
            found.append(np.sqrt(low) * np.sqrt(high))
        return np.stack(found, axis=1), apart

    def _whole(self, k, cells, mesh, place):
        """((mean of 1/K, mean of K), whether K changes inside a cell). Factors that depend on different axes have means of their own."""
        groups = groups_of(k, self.problem.axes)
        still, moving = Mul(*(f for axes, f in groups if not axes)), [f for axes, f in groups if axes]
        if not moving:
            found = self.value(still, cells, place, mesh.cells, tails=False)
            return (1 / found, found), False
        total, changes = np.ones((2, mesh.cells)), False
        for factor in (still * moving[0], *moving[1:]):
            found, spread = self.means([1 / factor, factor], cells, mesh.centres, mesh.cell_sizes, place, body=False)
            total, changes = total * found, changes or bool(np.any(spread))
        return total, changes

    def _nested(self, k, inside, environment, mesh, rows, lowest, highest):
        """(mean of 1/mean(1/K), 1/mean of 1/mean(K)) with the inner means over the axes ``inside``, taken at a few points; not a number where they miss something."""
        ends = {a: (mesh.centres[rows, n] - mesh.cell_sizes[rows, n] / 2, mesh.centres[rows, n] + mesh.cell_sizes[rows, n] / 2) for n, a in enumerate(self.problem.axes)}
        mean, resistance, lines, planes = nested(k, environment, ends, inside)
        seen = (np.abs(mean / highest[rows] - 1) < SEEN) & (np.abs(resistance * lowest[rows] - 1) < SEEN)
        return np.where(seen, lines, np.nan), np.where(seen, 1 / planes, np.nan)

    def _beside(self, mesh, condition, k, environment, rows, sizes):
        """How far apart what an exchange passes is, with the paths of a face apart or together: one that conducts more is held back by the exchange alone."""
        axes = {symbol(a) for a in self.problem.axes}
        if condition.alpha == 0 or condition.beta == 0:
            return 0.0
        # Usually beta is K itself, written in another way: the exchange coefficient is simpler than its parts, and it does not overflow with them.
        exchange = proportion(k * condition.alpha, condition.beta)
        if not (exchange.free_symbols | k.free_symbols) & axes:
            return 0.0
        reach, place = symbol('reach of the cell'), 'conditions.' + condition.side
        environment = {**environment, reach.name: mesh.owner_distance[mesh.inner:][rows]}
        passing = exchange / (1 + reach * exchange * (1 / k))
        (alone, conducting, outside), _ = self.means([passing, k, exchange], environment, mesh.face_centres[mesh.inner:][rows], sizes, place)
        together = outside / (1 + environment[reach.name] * outside / conducting)
        return float(np.max(np.where(together != 0, np.abs(alone / np.where(together != 0, together, 1.0) - 1), 0.0)))

    def _nonpositive(self, mesh, field, place, values):
        worst = int(np.argmin(values))
        _fail('nonpositive_diffusion', place, 'The coefficient of the flux of ' + field + ' is ' + format(float(values[worst]), '.6g') + ' (SI) at '
              + ', '.join(axis + ' = ' + format(float(mesh.centres[worst, a]), '.4g') + ' m' for a, axis in enumerate(self.problem.axes)) + '; it must be positive.')

    def means(self, expressions, environment, centres, sizes, place, body=True, tails=True):
        """Means over boxes, and how much each expression varies inside them. Data that do not depend on position are used as they are."""
        count = len(centres)
        names = {s.name for e in expressions for s in e.free_symbols}
        if not names & set(self.problem.axes):
            return np.stack([self.value(e, environment, place, count, tails) for e in expressions]), np.zeros((len(expressions), count))
        if sizes is None:
            _fail('unknown_cell_shape', place, place + ' depends on position, and this mesh does not say the sizes of its cells.')
        axes = self.problem.axes
        changing = [n for n, e in enumerate(expressions) if any(symbol(a) in e.free_symbols for a in axes)]
        groups = groups_of(expressions[changing[0]], axes) if len(changing) == 1 else []
        if sum(bool(inside) for inside, _ in groups) > 1:
            # The parts of a product along different axes have means of their own. Several expressions that change stay together, to share their pieces.
            try:
                rows = [self.means([e], environment, centres, sizes, place, body, tails=False) for _, e in groups]
            except SpatialError as error:
                if error.code not in ('not_integrated', 'not_finite'):
                    raise
                rows = None
            if rows and not digits_lost([m[0] for m, _ in rows], body):
                found, spread = np.empty((2, len(expressions), count))
                for n, e in enumerate(expressions):
                    if n not in changing:
                        found[n], spread[n] = self.value(e, environment, place, count, tails), 0.0
                mean = math.prod(m[0] for m, _ in rows)
                found[changing[0]] = mean
                # The root of the product of the mean squares, less the square of the mean, with no square of a large number.
                whole = [np.hypot(m[0], s[0]) for m, s in rows]
                part = math.prod(np.abs(m[0]) / np.where(w > 0, w, 1.0) for (m, _), w in zip(rows, whole))
                spread[changing[0]] = math.prod(whole) * np.sqrt(np.maximum(1.0 - part ** 2, 0.0))
                return _without_tails(found, spread) if body and tails else (found, spread)
        # Places that are the same for these expressions, as the cells of one column for a function of x, are averaged once.
        used = [n for n, a in enumerate(axes) if a in names]
        data = {n: v for n, v in environment.items() if n in names and n not in axes}
        varying = [n for n, v in data.items() if np.ndim(v)]
        _, first, back = np.unique(np.column_stack([centres[:, used], sizes[:, used], *(np.broadcast_to(data[n], (count,)) for n in varying)]), axis=0, return_index=True, return_inverse=True)
        data = {n: v[first] if n in varying else v for n, v in data.items()}
        low, high = ({axes[n]: centres[first, n] + side * sizes[first, n] / 2 for n in used} for side in (-1, 1))
        found, spread = (rows[:, back.ravel()] for rows in means(expressions, data, low, high, place, body))
        if not np.all(np.isfinite(found)):
            _fail('not_finite', place, place + ': the data give a value that is not a finite number.')
        return _without_tails(found, spread) if body and tails else (found, spread)

    def _places(self, mesh):
        return self.environment(mesh.centres, mesh.regions), self.environment(mesh.face_centres[mesh.inner:], mesh.regions[mesh.owner[mesh.inner:]])

    def _once(self, name, mesh, build):
        """``build()``, kept while the mesh and the interval between turns are the same."""
        key, kept = bisect_left(self.stops, self.inside), self.kept.get(name)
        if kept is None or kept[0] is not mesh:
            kept = self.kept[name] = (mesh, {})
        if key not in kept[1]:
            while len(kept[1]) >= KEPT:
                del kept[1][next(iter(kept[1]))]
            kept[1][key] = build()
        return kept[1][key]

    def _apart(self, expression, data, centres, sizes, path):
        """([(factor of time, factor of place)], (means, spreads) of the factors of place), or (None, None) where place and time are mixed or a factor alone keeps no digits."""
        time, axes, before = self.problem.time, self.problem.axes, None
        # a^n beside (a + x)^-n: where a factor of place is too large or too small, the numbers beside it may bring it back.
        for joined in (False, True):
            parts = separated(expression, time, axes, joined)
            if parts is None or parts == before:
                break
            try:
                places, wide = self.means([p for _, p in parts], data, centres, sizes, path, tails=False)
            except SpatialError as error:
                if error.code not in ('not_integrated', 'not_finite'):
                    raise
            else:
                with np.errstate(divide='ignore'):
                    if np.all(np.abs(np.log(np.max(np.abs(places), axis=1))) < math.log(PLAIN)):
                        return parts, (places, wide)
            before = parts
        return None, None

    def _supplies(self, mesh):
        """The means that stay, and [(0 or 1, field, places, function of the instant, [(factor of time, its data, means of its factor of place)] or None, the same function with the spreads or None where nothing changes inside the cells,
        the ends of the only factor of place in each cell or None)], and [(0 or 1, field, places, (means, spreads), ends)] of those that stay only until the next turn."""
        problem, time, axes = self.problem, symbol(self.problem.time), {symbol(a) for a in self.problem.axes}
        order = {field: i for i, field in enumerate(problem.fields)}

        def build():
            cells, walls = self._places(mesh)
            rows = [(0, order[b.field], slice(None), 'balances.' + b.field + '.source', b.source, cells, mesh.centres, mesh.cell_sizes) for b in problem.balances]
            for c in problem.conditions:
                at = mesh.on(c.side)
                rows.append((1, order[c.field], at, 'conditions.' + c.side, c.gamma, {k: v[at] if np.ndim(v) else v for k, v in walls.items()}, mesh.face_centres[mesh.inner:][at],
                             None if mesh.face_sizes is None else mesh.face_sizes[at]))
            still, moving = (np.empty((len(order), mesh.cells)), np.empty((len(order), len(mesh.owner) - mesh.inner))), []
            switched = []
            for which, i, at, path, expression, data, centres, sizes in rows:
                if time not in expression.free_symbols:
                    mean, spread = self.means([expression], data, centres, sizes, path)
                    still[which][i, at] = mean[0]
                    if self.turns.move(expression) and np.any(spread):
                        switched.append((which, i, at, (mean[0], spread[0]), self._ends(mesh, expression, mean[0], spread[0]) if which == 0 else None))
                    continue
                mixed = partial(self._at_all, (which, i, path), expression, data, centres, sizes, path)
                parts, places = self._apart(expression, data, centres, sizes, path) if expression.free_symbols & axes else ([(expression, None)], ([1.0], None))
                if parts is None:
                    moving.append((which, i, at, lambda now, mixed=mixed: mixed(now)[0], None, mixed, None))
                    continue
                with np.errstate(all='ignore'):
                    apart = [(*fixed(factor, data, time), place) for (factor, _), place in zip(parts, places[0])]
                    wide = None if places[1] is None or not np.any(places[1]) else partial(self._wide_now, apart, places[1], [p for _, p in parts], (data, centres, sizes, path), {}, mixed,
                                                                                           (mesh.volumes if which == 0 else mesh.areas[mesh.inner:][at]))
                    moving.append((which, i, at, partial(self._at_now, apart, path, len(centres), lambda now, mixed=mixed: mixed(now)[0]), apart, wide,
                                   (lambda now, one=apart[0], ends=self._ends(mesh, parts[0][1], places[0][0], places[1][0]): times(ends, evaluate(one[0], {**one[1], **now}))) if wide is not None and which == 0 and len(parts) == 1 else None))
            return still, moving, switched
        if self.kept.get('ahead', {'mesh': mesh})['mesh'] is not mesh:     # the means prepared for the other mesh
            del self.kept['ahead']
        return self._once('supplies', mesh, build)

    def supplies(self, mesh):
        """(source, gamma) alone: what may change with time by itself."""
        still, moving, _ = self._supplies(mesh)
        found = [part.copy() if any(row[0] == which for row in moving) else part for which, part in enumerate(still)]       # the same array says that nothing changed
        now = {self.problem.time: self.constants[self.problem.time]}
        for which, i, at, value, *_ in moving:
            found[which][i, at] = value(now)
        # The tail of a function such as exp(-t^2) ends in numbers with only a few digits, and no balance closes with them.
        for which in {row[0] for row in moving}:
            found[which][np.abs(found[which]) < NOTHING] = 0.0
        return tuple(found)

    def peaks(self, mesh):
        """The instants at which each source and given amount is about its largest, from bounds over intervals of time that are halved where it may be larger."""
        time, found = self.problem.time, set()
        for row in range(len(self._supplies(mesh)[1])):
            best, when, left = 0.0, None, []

            def look(begins, ends):
                nonlocal best, when
                middle = (begins + ends) / 2
                largest, most = self.at(middle, middle)._largest(mesh, row, begins, ends)
                if largest > best:
                    best, when = largest, middle
                heapq.heappush(left, (-most, begins - ends, begins, ends))
            with np.errstate(all='ignore'):
                for pair in zip(self.stops, self.stops[1:]):
                    look(*pair)
                for _ in range(LOOKS):
                    if -left[0][0] <= NEAR * best:
                        break
                    _, _, begins, ends = heapq.heappop(left)
                    look(begins, (begins + ends) / 2)
                    look((begins + ends) / 2, ends)
            if when is not None:
                found.add(when)
            if -left[0][0] > NEAR * best:       # it may lie between the places where it was looked for: its means at this instant say how large it is
                found.add((left[0][2] + left[0][3]) / 2)
        return tuple(sorted(found))

    def _largest(self, mesh, row, begins, ends):
        """(a value that one source or given amount has at this instant, the most that it may be between two instants)."""
        problem, time = self.problem, self.problem.time
        which, i, at, value, apart, *_ = self._supplies(mesh)[1][row]
        if apart is not None:
            most, now = 0.0, 0.0
            for factor, data, place in apart:
                # The means of the cells, so that a source thinner than one of them is seen.
                place = np.abs(place) if any(np.ndim(v) for v in data.values()) else np.max(np.abs(place))
                low, high = bounds(factor, {**data, time: (begins, ends)})
                most = most + np.maximum(np.abs(low), np.abs(high)) * place
            now = np.abs(sum(np.nan_to_num(evaluate(factor, {**data, time: self.constants[time]})) * place for factor, data, place in apart))
            return float(np.max(np.where(np.isfinite(now), now, 0.0))), float(np.max(np.nan_to_num(most, nan=np.inf)))
        expression = problem.balances[i].source if which == 0 else next(c.gamma for c in problem.conditions if problem.fields[i] == c.field and np.array_equal(mesh.on(c.side), at))
        outer = slice(mesh.inner, None)
        points, regions, sizes = (mesh.centres, mesh.regions, mesh.cell_sizes) if which == 0 else (mesh.face_centres[outer][at], mesh.regions[mesh.owner[outer]][at], None if mesh.face_sizes is None else mesh.face_sizes[at])
        joined, most = gathered(steps(expression)), 0.0
        some = np.concatenate([np.flatnonzero(regions == r)[np.unique(np.linspace(0, np.sum(regions == r) - 1, SOME).astype(int))] for r in np.unique(regions)])
        now = np.abs(evaluate(joined, self.environment(points[some], regions[some])))
        for r in np.unique(regions):
            inside = np.flatnonzero(regions == r)
            half = 0.0 if sizes is None else sizes[inside] / 2
            spans = {a: (low, high) for a, low, high in zip(problem.axes, np.min(points[inside] - half, axis=0), np.max(points[inside] + half, axis=0))}
            low, high = bounds(joined, {**self.environment(points[inside[:1]], regions[inside[:1]]), **spans, time: (begins, ends)})
            most = max(most, float(np.max(np.nan_to_num(np.maximum(np.abs(low), np.abs(high)), nan=np.inf))))
        return float(np.max(np.where(np.isfinite(now), now, 0.0))), most

    def ahead(self, mesh, instants):
        """Prepare several instants of one step, all in the interval of this one: the means of what mixes place and time are found together."""
        self.kept['ahead'] = {'instants': np.array(instants), 'mesh': mesh}
        self.supplies(mesh)

    def _at_all(self, name, expression, data, centres, sizes, path, now):
        """(means, spreads) at one instant of what mixes place and time."""
        (time, instant), count = *now.items(), len(centres)
        ahead = self.kept.get('ahead', {'instants': ()})
        times = ahead['instants'] if instant in ahead['instants'] else np.array([instant])
        if len(times) == 1 or name not in ahead:
            many = {n: np.tile(v, len(times)) if np.ndim(v) else v for n, v in data.items()}
            many[time], places, reach = np.repeat(times, count), np.tile(centres, (len(times), 1)), np.tile(sizes, (len(times), 1))
            mean, wide = self.means([expression], many, places, reach, path, tails=False)
            found = dict(zip(times.tolist(), zip(mean[0].reshape(len(times), count), wide[0].reshape(len(times), count))))
            if len(times) == 1:
                return found[instant]
            ahead[name] = found
        return ahead[name][instant]

    def _at_now(self, parts, path, count, mixed, now):
        """The sum of the products of time and place. Where a factor alone is too large to be written, the whole is averaged."""
        try:
            return sum(self.value(factor, {**data, **now}, path, count, tails=False) * place for factor, data, place in parts)
        except SpatialError as error:
            if error.code != 'not_finite':
                raise
            return mixed(now)

    def _wide_now(self, parts, spreads, factors, box, together, mixed, weights, now):
        """(means, spreads) of a sum of products of time and place."""
        count = len(weights)
        try:
            sizes = [self.value(factor, {**data, **now}, box[3], count, tails=False) for factor, data, _ in parts]
        except SpatialError as error:
            if error.code != 'not_finite':
                raise
            return mixed(now)
        mean = sum(size * place for size, (*_, place) in zip(sizes, parts))
        wide = sum(np.abs(size) * spread for size, spread in zip(sizes, spreads))       # exact for one factor of place
        some = [n for n, spread in enumerate(spreads) if np.any(spread)]
        if len(some) < 2:
            return mean, wide
        # Factors that change against each other: how they do it does not depend on time, and is found once.
        if not together:
            data, centres, reach, path = box
            pairs = [(a, b) for k, a in enumerate(some) for b in some[k + 1:]]
            most = [float(np.max(spread)) or 1.0 for spread in spreads]
            whole = lambda n: factors[n] / Rational(repr(most[n]))
            try:
                sums = self.means([whole(a) + whole(b) for a, b in pairs], data, centres, reach, path, tails=False)[1]
            except SpatialError as error:
                if error.code not in ('not_integrated', 'not_finite'):
                    raise
                sums = [spreads[a] / most[a] + spreads[b] / most[b] for a, b in pairs]
            for (a, b), both in zip(pairs, sums):
                one, other = spreads[a] / most[a], spreads[b] / most[b]
                together[a, b] = np.clip((both ** 2 - one ** 2 - other ** 2) / 2, -one * other, one * other) * most[a] * most[b]
        square = sum((sizes[n] * spreads[n]) ** 2 for n in some) + 2 * sum(sizes[a] * sizes[b] * shared for (a, b), shared in together.items())
        square = np.where(square > 1e-12 * wide ** 2, square, 0.0)      # what is left of opposite changes is rounding
        return mean, np.sqrt(np.maximum(square, 0.0))

    def spreads(self, mesh):
        """(7, fields, cells and faces of the sides): the size of what changes with time by itself; about how large it is inside the cells while
        it changes much there (no smaller: the mean of a square over a mean is not above the largest value); its mean; its spread; and its ``_ends`` inside each cell."""
        (_, moving, switched), inner = self._supplies(mesh), mesh.cells
        found, now = np.zeros((7, len(self.problem.fields), inner + len(mesh.owner) - mesh.inner)), {self.problem.time: self.constants[self.problem.time]}
        for which, i, at, wide, ends in [(*row[:3], *row[5:]) for row in moving if row[5] is not None] + switched:
            with np.errstate(all='ignore'):
                mean, spread = wide if isinstance(wide, tuple) else wide(now)
                row = found[:, i, :inner] if which == 0 else found[:, i, inner:]
                row[0, at], row[2, at], row[3, at], row[4:, at] = np.abs(mean), mean, spread, np.nan
                if ends is not None:
                    row[4:, at] = ends(now) if callable(ends) else ends
                if _changes_much(mean, spread, mesh.volumes if which == 0 else mesh.areas[mesh.inner:][at]):
                    size = np.hypot(mean, spread)
                    row[1, at] = size * np.clip(np.nan_to_num(size / np.abs(mean), nan=1.0), 1.0, NARROWEST)
        return found

    def _started(self, mesh, cells):
        return self.means([next(s.value for s in self.problem.starts if s.field == b.field) for b in self.problem.balances], cells, mesh.centres, mesh.cell_sizes, 'starts')

    def starts(self, mesh):
        """(m, n): the mean of each field in each cell when the time begins."""
        return self._started(mesh, self._places(mesh)[0])[0]

    def start_of(self, field, points, regions):
        """The value of one field when the time begins, at points of the given regions."""
        start = next(s for s in self.problem.starts if s.field == field)
        return self.value(start.value, self.environment(points, regions), 'starts.' + field, len(points))

    def allows(self, mesh):
        """A function (begins, ends) that says whether a step may go from one instant to the other without passing over a change."""
        problem, time = self.problem, self.problem.time
        watches = [[], []]        # of the cells, and of the sides
        for which, expressions in enumerate(([b.source for b in problem.balances], [c.gamma for c in problem.conditions])):
            for expression in dict.fromkeys(e for e in expressions if symbol(time) in e.free_symbols):
                parts = separated(expression, time, problem.axes)
                # A pulse at one place is a pulse of time wherever its place is.
                watches[which] += [Watch(e, time, problem.axes) 
                                   for e in ([p for p, _ in parts] if parts else [f for _, f in groups_of(expression, problem.axes)]) if symbol(time) in e.free_symbols]

        def build(now):
            rows = []
            outer = slice(mesh.inner, None)
            for place, kinds, centres, sizes in zip(now._places(mesh), watches, (mesh.centres, mesh.face_centres[outer]), (mesh.cell_sizes, mesh.face_sizes)):
                spans = {} if sizes is None else {a: (centres[:, n] - sizes[:, n] / 2, centres[:, n] + sizes[:, n] / 2) for n, a in enumerate(problem.axes)}
                rows += [(watch, watch.prepare(place, spans, now.stops[0], now.stops[-1])) for watch in kinds]
            return rows

        def allowed(begins, ends):
            middle = (begins + ends) / 2
            now = self.at(middle, middle)
            return all(watch.allows(rows, begins, ends) for watch, rows in now._once('allows', mesh, lambda: build(now)))
        return allowed

    def surroundings(self, condition, points, regions):
        """(K, exchange coefficient, value) of a condition at points of its side. An infinite exchange is a given value;
        with none there is no surrounding value."""
        balance = next(b for b in self.problem.balances if b.field == condition.field)
        # The one of these data: at the very instant of a turn, an ideal step has a value there and is 0/0 in the published one.
        condition = next(c for c in self.problem.conditions if (c.field, c.side) == (condition.field, condition.side))
        environment = self.environment(points, regions)
        k, alpha, beta, gamma = (self.value(e, environment, 'conditions.' + condition.side, len(points)) for e in (balance.diffusion, condition.alpha, condition.beta, condition.gamma))
        with np.errstate(divide='ignore', invalid='ignore'):
            return (k, np.where(alpha == 0, 0.0, np.where(beta == 0, np.inf, k * alpha / np.where(beta == 0, 1.0, beta))),
                    np.where(alpha == 0, np.nan, gamma / np.where(alpha == 0, 1.0, alpha)))
