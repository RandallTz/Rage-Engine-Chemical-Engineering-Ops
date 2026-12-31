"""Strict reader of `procedencia.spatial` version 1 (docs/contracts/results-format.md)."""
import math

FIELDS = {'version', 'sourceSignature', 'recipe', 'unknown', 'axes', 'cells', 'checkCells', 'regions', 'heatUnit', 'sides', 'errorEstimate', 'notices'}
KINDS = ('temperature', 'flux', 'insulated', 'convection')
NOTICES = ('corner_jump', 'corner_layer', 'side_jump', 'material_point')
# Largest value of each check of a solved result, relative ones without unit.
TOLERANCES = {'linear_residual': 1e-10, 'energy_balance': 1e-9, 'cell_balance': 1e-9}


def _number(value, least=None):
    if type(value) not in (int, float) or not math.isfinite(value) or least is not None and value < least:
        raise ValueError('Expected a finite number in its range.')
    return value


def _close(a, b, scale):
    return abs(a - b) <= 1e-9 * max(scale, 1e-300)


def _flat(values):
    return [_number(v) for row in values for v in (row if isinstance(row, list) else [row])]


def read_spatial(result):
    value = result['procedencia']['spatial']
    if not isinstance(value, dict) or set(value) != FIELDS or type(value['version']) is not int or value['version'] != 1:
        raise ValueError('Expected spatial evidence version 1 with exactly its fields.')
    if result['procedencia']['motor'] != 'rage.spatial' or not isinstance(value['sourceSignature'], str) or not value['sourceSignature'] or not isinstance(value['unknown'], str):
        raise ValueError('The evidence has no engine, deduction or unknown.')
    recipe = value['recipe']
    if not isinstance(recipe, dict) or recipe.get('format') != 'rage.spatial-execution' or recipe.get('sourceSignature') != value['sourceSignature']:
        raise ValueError('The evidence and its recipe do not match.')
    axes = [a for a in result['ejes'] if a['rol'] == 'coordenada']
    if len(axes) != len(result['ejes']) or not 1 <= len(axes) <= 2 or [a['id'] for a in axes] != [row['id'] for row in value['axes']]:
        raise ValueError('The axes of the mesh are those of the result.')
    count = 1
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
        count *= row['cells']
    if value['cells'] != count or value['checkCells'] != count * 3 ** len(axes):
        raise ValueError('The cell counts disagree with the mesh.')
    regions = value['regions'] if len(axes) == 2 else [value['regions']]
    if len(regions) != (len(axes[0]['valores']) if len(axes) == 2 else 1) or any(len(row) != len(axes[-1]['valores']) for row in regions) \
            or any(type(v) is not int or not -1 <= v < len(recipe['regions']) for row in regions for v in row):
        raise ValueError('Every cell has the background or one region of the recipe.')
    if value['heatUnit'] != ('W/m' if len(axes) == 2 else 'W/m^2'):
        raise ValueError('The heat is per metre of depth in a rectangle and per square metre in a wall.')
    series = {s['id']: s for s in result['series']}
    field = series.get('temperature')
    if field is None or field['ejes'] != [a['id'] for a in axes] or field['unidadSI'] != 'K':
        raise ValueError('The temperature field is missing.')
    if min(_flat(field['valores'])) <= 0 or any(series.get('heat_flux_' + a['id'], {}).get('ejes') != [b['id'] for b in axes] for a in axes):
        raise ValueError('The temperatures are positive and every coordinate has its heat flux.')
    if len(value['sides']) != 2 * len(axes) or {(s['axis'], s['end']) for s in value['sides']} != {(a['id'], e) for a in axes for e in ('lower', 'upper')}:
        raise ValueError('Every side of the domain occurs once.')
    heats, exchanged = [], 0.0
    for side in value['sides']:
        if set(side) != {'id', 'axis', 'end', 'kind', 'meshDependent'} or side['kind'] not in KINDS or type(side['meshDependent']) is not bool:
            raise ValueError('Invalid side.')
        heat, flux = _number(series['heat:' + side['id']]['valores']), series['side_flux:' + side['id']]['valores']
        other = next((row for row in value['axes'] if row['id'] != side['axis']), None)
        faces = [_number(flux)] if other is None else [_number(q) * (b - a) for q, a, b in zip(flux, other['edges'], other['edges'][1:])]
        exchanged += sum(map(abs, faces))
        wall = series['side_temperature:' + side['id']]['valores']
        if min(_flat(wall if isinstance(wall, list) else [wall])) <= 0 or side['kind'] == 'insulated' and any(faces):
            raise ValueError('A side has a positive temperature, and no heat where it is insulated.')
        if not _close(heat, sum(faces), sum(map(abs, faces))):
            raise ValueError('The heat of a side is the integral of its flux.')
        heats.append(heat)
    generation = _number(series['generation']['valores'])
    if not set(TOLERANCES) <= {c['id'] for c in result['verificaciones']} or any(c['tolerancia'] > TOLERANCES.get(c['id'], 1e-6 * max(_flat(field['valores']))) for c in result['verificaciones']):
        raise ValueError('The checks of the solution are missing.')
    if result['estado'] == 'resuelto' and any(_number(c['valor'], 0) > c['tolerancia'] for c in result['verificaciones']):
        raise ValueError('A solved spatial result meets all its checks.')
    exchanged += abs(generation)
    if abs(sum(heats) - generation) > 1e-8 * exchanged:
        raise ValueError('The heat through the sides does not balance the generation.')
    estimate = value['errorEstimate']
    if set(estimate) != {'method', 'factor', 'maximum', 'rootMeanSquare', 'location', 'sides'} or set(estimate['sides']) != {s['id'] for s in value['sides']}:
        raise ValueError('Invalid error estimate.')
    for number in (estimate['factor'], estimate['maximum'], estimate['rootMeanSquare'], *estimate['sides'].values()):
        _number(number, 0)
    if estimate['method'] != 'cells_cut_in_three' or estimate['rootMeanSquare'] > estimate['maximum'] * (1 + 1e-9) or len(estimate['location']) != len(axes) \
            or any(not a['valores'][0] <= _number(x) <= a['valores'][-1] for a, x in zip(axes, estimate['location'])):
        raise ValueError('Invalid error estimate.')
    for notice in value['notices']:
        if set(notice) != {'code', 'sides', 'message'} or notice['code'] not in NOTICES or not set(notice['sides']) <= {s['id'] for s in value['sides']}:
            raise ValueError('Invalid notice.')
    return value
