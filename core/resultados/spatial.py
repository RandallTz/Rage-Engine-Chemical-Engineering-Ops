"""Strict reader of `procedencia.spatial`: version 1, steady, and version 2, in time (docs/contracts/results-format.md)."""
import math

import numpy as np

from core import unidades as un

FIELDS = {'version', 'sourceSignature', 'recipe', 'fields', 'axes', 'cells', 'checkCells', 'regions', 'sides', 'errorEstimate', 'notices'}
LATER = {'linearSystems'}      # absent in the results saved before it was published
LINEAR = ('sparse_lu', 'multigrid_krylov')
KINDS = ('value', 'flux', 'closed', 'exchange')
NOTICES = ('corner_jump', 'corner_layer', 'side_jump', 'material_point', 'reaction_layer', 'uneven_data', 'negative_values', 'time_layer', 'start_jump', 'limit_layer')
# Largest value of each check of a solved result, all relative.
RESIDUAL, BALANCE, BEYOND = 1e-10, 1e-9, 1e-9
RICHARDSON = 1.5
ESTIMATES = ('cell_means_cut_in_three', 'cells_cut_in_three')     # of the mean of each cell; in results saved before, of its centre
TIME = {'axis', 'duration', 'tolerance', 'checkTolerance', 'steps', 'rejected', 'smallest', 'largest', 'checkSteps'}


def _number(value, least=None):
    if type(value) not in (int, float) or not math.isfinite(value) or least is not None and value < least:
        raise ValueError('Expected a finite number in its range.')
    return value


def _close(a, b, scale):
    return abs(a - b) <= 1e-9 * max(scale, 1e-300)


def _flat(values):
    return [v for row in values for v in _flat(row)] if isinstance(values, list) else [_number(values)]


def _shape(values):
    """Sizes of a complete nested list; a number has none."""
    if not isinstance(values, list):
        return ()
    inner = {_shape(row) for row in values}
    if len(inner) != 1:
        raise ValueError('A field has a row of another length.')
    return (len(values), *inner.pop())


def _axes(result, value, recipe):
    axes = [a for a in result['ejes'] if a['rol'] == 'coordenada']
    if [a['rol'] for a in result['ejes']] != ['tiempo'] * (value['version'] == 2) + ['coordenada'] * len(axes) or not 1 <= len(axes) <= 3 or [a['id'] for a in axes] != [row['id'] for row in value['axes']]:
        raise ValueError('The axes of the mesh are those of the result.')
    for axis, row in zip(axes, value['axes']):
        edges = [_number(e) for e in row['edges']]
        if len(edges) != len(axis['valores']) + 1 or row['cells'] != len(axis['valores']) or any(b <= a for a, b in zip(edges, edges[1:])):
            raise ValueError('Every cell centre lies between two increasing edges.')
        if any(not _close(c, (a + b) / 2, abs(edges[-1]) + abs(edges[0])) for a, b, c in zip(edges, edges[1:], axis['valores'])):
            raise ValueError('The published coordinates are the cell centres.')
        widths = [b - a for a, b in zip(edges, edges[1:])]
        if not _close(_number(row['smallest'], 0), min(widths), edges[-1] - edges[0]) or not _close(_number(row['largest'], 0), max(widths), edges[-1] - edges[0]):
            raise ValueError('The smallest and largest cells follow from the edges.')
        chosen = recipe['mesh'][row['id']]
        if row['cells'] != (len(chosen['edges']) - 1 if 'edges' in chosen else chosen['cells']):
            raise ValueError('The mesh is that of the recipe.')
    return axes


def _keys(value, *names):
    if not isinstance(value, dict) or set(value) != set(names):
        raise ValueError('The recipe has other fields than those of its version.')
    return value


def _texts(*values):
    if not all(isinstance(v, str) and len(v) <= 200 for v in values):
        raise ValueError('The recipe has something that is not a short text.')


def _recipe(value, in_time):
    """The shape of the recipe, as the client reads it. Its numbers were checked when it was solved."""
    _keys(value, 'format', 'version', 'sourceSignature', 'mesh', 'regions', 'values', 'fields', *(['time'] if in_time else []))
    if type(value['version']) is not int or not isinstance(value['regions'], list) or not all(isinstance(value[k], dict) for k in ('mesh', 'values', 'fields')):
        raise ValueError('The recipe has other fields than those of its version.')
    for row in value['mesh'].values():
        if isinstance(row, dict) and 'edges' in row:
            _keys(row, 'edges', 'unit')
            _texts(row['unit'], *row['edges'])
        elif type(_keys(row, 'cells', 'ratio')['cells']) is not int:
            raise ValueError('The number of cells is a whole number.')
        else:
            _texts(row['ratio'])
    for row in value['regions']:
        _texts(*(_keys(row, 'id', 'name', 'unit', 'box')[k] for k in ('id', 'name', 'unit')))
        for pair in row['box'].values():
            if not isinstance(pair, list) or len(pair) != 2:
                raise ValueError('A region has two limits along each coordinate.')
            _texts(*pair)
    for row in value['values'].values():
        _texts(*_keys(row, 'text', 'unit').values())
    for row in value['fields'].values():
        _texts(*(_keys(row, 'unit', 'background', 'regions')[k] for k in ('unit', 'background')), *row['regions'].values())
    if in_time:
        row = _keys(value['time'], 'duration', 'unit', 'intervals', 'tolerance')
        _texts(*(row[k] for k in ('duration', 'unit', 'tolerance')))
        if type(row['intervals']) is not int:
            raise ValueError('The number of intervals is a whole number.')


def read_spatial(result):
    try:
        return _read(result)
    except (un.ErrorUnidad, AttributeError) as error:
        raise ValueError('The evidence has an unknown unit or something of another kind: ' + str(error)) from error


def _read(result):
    value = result['procedencia']['spatial']
    if not isinstance(value, dict) or type(value.get('version')) is not int or value['version'] not in (1, 2) or set(value) - LATER != FIELDS | ({'time'} if value['version'] == 2 else set()):
        raise ValueError('Expected spatial evidence version 1 or 2 with exactly its fields.')
    in_time = value['version'] == 2
    if result['procedencia']['motor'] != 'rage.spatial' or not isinstance(value['sourceSignature'], str) or not value['sourceSignature']:
        raise ValueError('The evidence has no engine or deduction.')
    if 'linearSystems' in value:
        _linear_systems(value['linearSystems'], result['procedencia'].get('metodo'), in_time)
    recipe = value['recipe']
    if not isinstance(recipe, dict) or recipe.get('format') != 'rage.spatial-execution' or recipe.get('version') != value['version'] or recipe.get('sourceSignature') != value['sourceSignature']:
        raise ValueError('The evidence and its recipe do not match.')
    _recipe(recipe, in_time)
    axes = _axes(result, value, recipe)
    shape = tuple(len(a['valores']) for a in axes)
    if value['cells'] != math.prod(shape) or value['checkCells'] != value['cells'] * 3 ** len(axes):
        raise ValueError('The cell counts disagree with the mesh.')
    if _shape(value['regions']) != shape or any(type(v) is not int or not -1 <= v < len(recipe['regions']) for v in _flat(value['regions'])):
        raise ValueError('Every cell has the background or one region of the recipe.')
    _regions(value, axes, recipe, shape)
    fields, sides = [row['id'] for row in value['fields']], value['sides']
    if not fields or len(set(fields)) != len(fields) or any(set(row) != {'id', 'latex', 'family', 'unit', 'fluxUnit', 'totalUnit', *(['amountUnit'] if in_time else [])} for row in value['fields']):
        raise ValueError('Every field occurs once with its units.')
    if len(sides) != 2 * len(axes) or {(s['axis'], s['end']) for s in sides} != {(a['id'], e) for a in axes for e in ('lower', 'upper')} or len({s['id'] for s in sides}) != len(sides):
        raise ValueError('Every side of the domain occurs once.')
    for side in sides:
        if set(side) != {'id', 'axis', 'end', 'conditions'} or [c['field'] for c in side['conditions']] != fields \
                or any(set(c) != {'field', 'kind', 'meshDependent', *(['unresolved'] if in_time else [])} or c['kind'] not in KINDS or type(c['meshDependent']) is not bool for c in side['conditions']):
            raise ValueError('Every side has one condition for each field.')
    estimate = value['errorEstimate']
    if set(estimate) != {'method', 'factor', 'fields'} or estimate['method'] not in ESTIMATES or set(estimate['fields']) != set(fields):
        raise ValueError('Invalid error estimate.')
    if estimate['factor'] != RICHARDSON or len({c['id'] for c in result['verificaciones']}) != len(result['verificaciones']):
        raise ValueError('Every check occurs once, and the estimate states its factor.')
    series, checks = {s['id']: s for s in result['series']}, {c['id']: c for c in result['verificaciones']}
    if result['estado'] == 'resuelto' and any(_number(c['valor'], 0) > c['tolerancia'] for c in checks.values()):
        raise ValueError('A solved spatial result meets all its checks.')
    if checks.get('linear_residual', {'tolerancia': 1})['tolerancia'] > RESIDUAL:
        raise ValueError('The checks of the solution are missing.')
    if in_time:
        _in_time(result, value, axes, shape, series, checks)
    for number, row in enumerate(value['fields']):
        if in_time:
            _history(result['ejes'][0]['valores'], row, number, value, axes, shape, series, checks, estimate['fields'][row['id']])
        else:
            _field(row, number, value, axes, shape, series, checks, estimate['fields'][row['id']])
            _negative(row, value, _flat(series['field:' + row['id']]['valores']))
    for notice in value['notices']:
        if set(notice) != {'code', 'field', 'sides', 'message'} or notice['code'] not in NOTICES or notice['field'] not in fields or not set(notice['sides']) <= {s['id'] for s in sides}:
            raise ValueError('Invalid notice.')
    if len({(n['code'], n['field'], tuple(sorted(n['sides']))) for n in value['notices']}) != len(value['notices']) or any(len(set(n['sides'])) != len(n['sides']) for n in value['notices']):
        raise ValueError('Every notice occurs once.')
    if {(n['field'], s) for n in value['notices'] if n['code'] != 'time_layer' for s in n['sides']} != {(c['field'], s['id']) for s in sides for c in s['conditions'] if c['meshDependent']}:
        raise ValueError('A total depends on the mesh exactly where a notice says so.')
    if {(n['field'], s) for n in value['notices'] if n['code'] == 'time_layer' for s in n['sides']} != {(c['field'], s['id']) for s in sides for c in s['conditions'] if c.get('unresolved')}:
        raise ValueError('A side has instants without a reliable flow exactly where a notice says so.')
    return value


def _linear_systems(value, method, in_time):
    """How the linear systems of each mesh were solved. The method of the result is that of the chosen mesh."""
    for rows in _keys(value, 'chosen', 'check').values():
        names = [_keys(row, 'method', 'matrices', 'solutions', 'iterations', 'reasons')['method'] for row in rows]
        if not names or names != [name for name in LINEAR if name in names]:
            raise ValueError('Every linear method occurs once, in its order.')
        for row in rows:
            if any(type(row[key]) is not int or row[key] < 0 for key in ('matrices', 'solutions', 'iterations')) or not isinstance(row['reasons'], list) or not all(isinstance(text, str) and text for text in row['reasons']):
                raise ValueError('Invalid count of the linear systems.')
            if row['method'] == 'sparse_lu' and row['iterations'] or row['method'] != 'sparse_lu' and row['reasons']:
                raise ValueError('Only the iteration iterates, and only the direct solution replaces it for a reason.')
    if method != 'finite_volume_' + 'sdirk4_' * in_time + '_and_'.join(row['method'] for row in value['chosen']):
        raise ValueError('The method of the result is that of the chosen mesh.')


def _in_time(result, value, axes, shape, series, checks):
    """The instants, the steps between them, and nothing in the result without the axis of time."""
    axis, row, chosen = result['ejes'][0], value['time'], value['recipe']['time']
    instants = axis['valores']
    if set(row) != TIME or row['axis'] != axis['id'] or axis['unidadSI'] != 's' or len(instants) != chosen['intervals'] + 1:
        raise ValueError('The instants are not those of the recipe.')
    duration, last = un.a_SI(float(chosen['duration']), chosen['unit']), len(instants) - 1
    for key in ('duration', 'tolerance', 'checkTolerance', 'smallest', 'largest'):
        _number(row[key], 0)
    if not _close(row['duration'], duration, duration) or any(not _close(t, instants[0] + duration * n / last, abs(instants[0]) + duration) for n, t in enumerate(instants)):
        raise ValueError('The instants divide the duration in equal parts.')
    if row['tolerance'] != float(chosen['tolerance']) or not 0 < row['checkTolerance'] < row['tolerance']:
        raise ValueError('The check mesh uses a smaller tolerance than the one chosen.')
    if any(type(row[k]) is not int or row[k] < least for k, least in (('steps', last), ('checkSteps', last), ('rejected', 0))) or not 0 < row['smallest'] <= row['largest'] <= duration / last * (1 + 1e-9):
        raise ValueError('Every interval has at least one step.')
    if any(s['ejes'][:1] != [axis['id']] or len(s['valores']) != len(instants) for s in series.values()):
        raise ValueError('Every series of a result in time has one value for each instant.')
    for side in value['sides']:
        for c in side['conditions']:
            if c['unresolved'] != sorted(set(c['unresolved'])) or any(type(n) is not int or not 0 <= n <= last for n in c['unresolved']):
                raise ValueError('Invalid instants without a reliable flow.')


def _history(instants, row, number, value, axes, shape, series, checks, estimate):
    """Every instant is a complete result, and the amounts since the start agree with one another."""
    name, sides = row['id'], [s['id'] for s in value['sides']]
    if set(estimate) != {'maximum', 'rootMeanSquare', 'location', 'sides', 'left'} or set(estimate['left']) != set(sides) or set(estimate['sides']) != set(sides) \
            or any(len(v) != len(instants) for v in (estimate['maximum'], estimate['rootMeanSquare'], estimate['location'], *estimate['sides'].values(), *estimate['left'].values())):
        raise ValueError('The error is estimated at every instant.')
    own = {key: s for key, s in series.items() if name in key.split(':')}
    for n in range(len(instants)):
        now = {key: {**s, 'ejes': s['ejes'][1:], 'valores': s['valores'][n]} for key, s in own.items()}
        _field(row, number, value, axes, shape, now, checks, {**{k: estimate[k][n] for k in ('maximum', 'rootMeanSquare', 'location')}, 'sides': {s: v[n] for s, v in estimate['sides'].items()}})
    _negative(row, value, _flat(own['field:' + name]['valores']))
    total, amount = (un.interpretar(row[k])['dimension'] for k in ('totalUnit', 'amountUnit'))
    if {k: v for k, v in amount.items() if k != 'T' and v} != {k: v for k, v in total.items() if k != 'T' and v} or amount.get('T', 0) - total.get('T', 0) != 1:
        raise ValueError('An amount is a flow times a time.')
    amounts = [own.get(key) for key in ('stored:' + name, 'made:' + name, *('left:' + name + ':' + s for s in sides))]
    if any(s is None or s['unidadSI'] != row['amountUnit'] or len(s['ejes']) != 1 for s in amounts):
        raise ValueError('The amounts since the start are missing.')
    turned = 0.0
    for n, (stored, made, *left) in enumerate(zip(*(s['valores'] for s in amounts))):
        turned = max(turned, sum(abs(_number(v)) for v in (stored, made, *left)))
        if n == 0 and turned or abs(stored + math.fsum(left) - made) > 1e-8 * turned:
            raise ValueError('What is stored and what left do not add up to what was produced.')
    for v in _flat([list(e) for e in estimate['left'].values()]):
        _number(v, 0)
    if checks.get('accumulated_balance:' + name, {'tolerancia': 1})['tolerancia'] > BALANCE:
        raise ValueError('The checks of the solution are missing.')


def _negative(row, value, values):
    negative = row['unit'] != 'K' and min(values) < -1e-12 * max(map(abs, values))
    told = any(n.get('code') == 'negative_values' and n.get('field') == row['id'] for n in value['notices'])
    if negative and not told or told and not negative and value['version'] == 1:      # in time it may happen between two results
        raise ValueError('Negative values are reported exactly where they occur.')


def _regions(value, axes, recipe, shape):
    """Every cell belongs to the box of the recipe that holds its centre."""
    expected = np.full(shape, -1)
    for index, region in enumerate(recipe['regions']):
        inside = np.ones(shape, dtype=bool)
        for number, axis in enumerate(axes):
            low, high = (un.a_SI(float(limit), region['unit']) for limit in region['box'][axis['id']])
            centres = np.array(axis['valores'])
            inside &= ((centres > low) & (centres < high)).reshape([-1 if n == number else 1 for n in range(len(shape))])
        expected[inside] = index
    if not np.array_equal(expected, np.array(value['regions'])):
        raise ValueError('The regions are not those of the recipe.')


def _flux_agrees(flux, lower, upper, axis):
    """The flux of a cell is the mean of its two faces, so from the lower side it leads to the flux of the upper one."""
    lines = np.moveaxis(np.array(flux), axis, 0)
    signs = (-1.0) ** np.arange(len(lines))[::-1]
    reached = 2 * np.tensordot(signs, lines, 1) - (-1.0) ** len(lines) * np.array(lower)
    size = 2 * np.sum(np.abs(lines), axis=0) + np.abs(lower) + np.abs(upper)
    return bool(np.all(np.abs(reached - np.array(upper)) <= 1e-6 * size))


def _field(row, number, value, axes, shape, series, checks, estimate):
    name, names = row['id'], [a['id'] for a in axes]

    def read(key, along, unit):
        found = series.get(key)
        if found is None or found['ejes'] != along or found['unidadSI'] != unit or _shape(found['valores']) != tuple(shape[names.index(a)] for a in along):
            raise ValueError('The series ' + key + ' is missing or has other axes or units.')
        return _flat(found['valores'])
    values = read('field:' + name, names, row['unit'])
    for axis in names:
        read('flux:' + name + ':' + axis, names, row['fluxUnit'])
    flux, total = (un.interpretar(row[k])['dimension'] for k in ('fluxUnit', 'totalUnit'))
    if {k: v for k, v in flux.items() if k != 'L' and v} != {k: v for k, v in total.items() if k != 'L' and v} or total.get('L', 0) - flux.get('L', 0) != len(axes) - 1:
        raise ValueError('A total is a flux times the size of the side.')
    absolute = row['unit'] == 'K'
    if absolute and min(values) <= 0:
        raise ValueError('An absolute temperature is positive.')
    for number_of, axis in enumerate(names):
        ends = {s['end']: series.get('side_flux:' + name + ':' + s['id'], {}).get('valores') for s in value['sides'] if s['axis'] == axis}
        if any(v is None or _shape(v) != tuple(n for a, n in enumerate(shape) if a != number_of) for v in ends.values()) \
                or not _flux_agrees(series['flux:' + name + ':' + axis]['valores'], ends['lower'], ends['upper'], number_of):
            raise ValueError('The flux inside the body does not lead to the flux of its sides.')
    totals, exchanged = [], 0.0
    widths = {r['id']: [b - a for a, b in zip(r['edges'], r['edges'][1:])] for r in value['axes']}
    for side in value['sides']:
        along, kind, place = [a for a in names if a != side['axis']], side['conditions'][number]['kind'], name + ':' + side['id']
        areas = [1.0]
        for axis in along:
            areas = [a * w for a in areas for w in widths[axis]]
        outward = read('side_flux:' + place, along, row['fluxUnit'])
        faces = [q * a for q, a in zip(outward, areas)]
        walls, leaving = read('side_value:' + place, along, row['unit']), read('total:' + place, [], row['totalUnit'])[0]
        if absolute and min(walls) <= 0 or kind == 'closed' and any(faces):
            raise ValueError('A closed side has no flow, and an absolute temperature is positive.')
        beside = np.take(np.array(values).reshape(shape), 0 if side['end'] == 'lower' else -1, names.index(side['axis'])).ravel()
        if any(q * (u - w) < 0 and abs(u - w) > 1e-9 * max(abs(u), abs(w)) for q, u, w in zip(outward, beside, walls)):
            raise ValueError('The flow through a side goes from the higher value to the lower one.')
        if not _close(leaving, sum(faces), sum(map(abs, faces))):
            raise ValueError('The total of a side is the integral of its flux.')
        totals.append(leaving)
        exchanged += sum(map(abs, faces))
    production = read('production:' + name, [], row['totalUnit'])[0]
    storing = read('storing:' + name, [], row['totalUnit'])[0] if value['version'] == 2 else 0.0
    if abs(sum(totals) + storing - production) > 1e-8 * (exchanged + abs(production) + abs(storing)):
        raise ValueError('The flow through the sides does not balance the production.')
    for key, most in (('balance:', BALANCE), ('cell_balance:', BALANCE)):
        if checks.get(key + name, {'tolerancia': 1})['tolerancia'] > most:
            raise ValueError('The checks of the solution are missing.')
    if value['version'] == 1 and 'maximum_principle:' + name in checks and checks['maximum_principle:' + name]['tolerancia'] > 2 * BEYOND * max(map(abs, values)):
        raise ValueError('The check of the extreme values is too loose.')
    if set(estimate) != {'maximum', 'rootMeanSquare', 'location', 'sides'} or set(estimate['sides']) != {s['id'] for s in value['sides']}:
        raise ValueError('Invalid error estimate.')
    for amount in (estimate['maximum'], estimate['rootMeanSquare'], *estimate['sides'].values()):
        _number(amount, 0)
    if estimate['rootMeanSquare'] > estimate['maximum'] * (1 + 1e-9) or len(estimate['location']) != len(axes) \
            or any(not a['valores'][0] <= _number(x) <= a['valores'][-1] for a, x in zip(axes, estimate['location'])):
        raise ValueError('Invalid error estimate.')
