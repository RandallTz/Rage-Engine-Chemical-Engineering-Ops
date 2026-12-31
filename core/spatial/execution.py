"""Transform preview and Solve of one steady spatial model.

The recipe holds the mesh, the regions and the data; the equations and the
conditions are read again from the deduction on every request.
"""
import numpy as np

from core import unidades as un
from core.cancellation import check
from core.resultados import conjunto, eje, leer_resultados, serie

from .errors import SpatialError
from .finite_volume import solve
from .notices import notices
from .problem import ABSOLUTE, read_problem
from .recipe import MAX_REGIONS, Data, read_data, read_mesh
from .structured import REFINEMENT, largest, to_mesh

PREVIEW = 'rage.spatial-discretization'
ENGINE = 'rage.spatial'
METHOD = 'finite_volume_sparse_lu'
RICHARDSON = 1.5    # 1/(1 - 3^-p) for p = 1; the factor of a second-order error is 1.125
RESIDUAL_TOLERANCE = 1e-10
BALANCE_TOLERANCE = 1e-9


def _fail(code, path, message):
    raise SpatialError(code, path, message)


def _open(request):
    if not isinstance(request, dict) or set(request) not in ({'draft', 'spatialExecution'}, {'modelo', 'spatialExecution'}):
        _fail('invalid_request', 'request', 'Expected a draft or a modelo, and spatialExecution.')
    model_id, problem = read_problem({k: v for k, v in request.items() if k != 'spatialExecution'})
    return model_id, problem, [(float(a), float(b)) for a, b in problem.bounds]


def _unit(*dimensions, length=0):
    total = {'L': length}
    for dimension in dimensions:
        for base, power in dimension.items():
            total[base] = total.get(base, 0) + un.servicio.Fraction(power['n'], power['d'])
    return un.unidad_SI(total)


def _axis_summary(axis, edges):
    widths = np.diff(edges)
    return {'id': axis, 'edges': [float(e) for e in edges], 'cells': len(widths), 'smallest': float(widths.min()), 'largest': float(widths.max())}


def _field_rows(problem):
    return [{'id': b.field, 'latex': b.latex['field'], 'family': b.family, 'unit': _unit(problem.symbols[b.field]['dimension']), 'fluxUnit': _unit(b.flux_dimension),
             'totalUnit': _unit(b.flux_dimension, length=len(problem.axes) - 1)} for b in problem.balances]


def _side_rows(problem, row):
    first = problem.balances[0].field
    return [{'id': c.side, 'axis': problem.axes[c.axis], 'end': c.end, 'conditions': [row(d) for d in problem.conditions if d.side == c.side]} for c in problem.conditions if c.field == first]


def _formulas(problem):
    """The scheme as the preview shows it, for one field u of the published balances."""
    u = problem.balances[0].latex['field'].split(r'{\left(')[0].split('(')[0] if len(problem.balances) == 1 else 'u'
    kinds, terms = {c.kind for c in problem.conditions}, []
    if any(b.source != 0 for b in problem.balances):
        terms.append('S_P V_P')
    if any(b.reaction for b in problem.balances):
        terms.append(r'V_P R_P\,%s_P' % u if len(problem.balances) == 1 else r'V_P\sum_j R_{j,P}\,u_{j,P}')
    rows = [('Balance of cell P', r'\sum_{f\in\partial P} Q_f = ' + ('+'.join(terms) or '0')),
            ('Flow through an inner face, from P to its neighbour N', r'Q_f=\frac{A_f\,(%s_P-%s_N)}{d_P/K_P+d_N/K_N}' % (u, u))]
    for kind, title, latex in (('value', 'Side with a given value', r'Q_b=\frac{K_P A_b}{d_P}\,(%s_P-%s_b)' % (u, u)),
                               ('exchange', 'Side with an exchange with the surroundings', r'Q_b=\frac{A_b\,(%s_P-%s_\infty)}{d_P/K_P+1/h}' % (u, u)),
                               ('flux', 'Side with a given flux', r'Q_b=q_b A_b'), ('closed', 'Closed side', r'Q_b=0')):
        if kind in kinds:
            rows.append((title, latex))
    return [{'title': title, 'latex': latex} for title, latex in rows]


def prepare(request):
    """What Transform shows: the published problem, the data it needs and, with a recipe, its mesh."""
    model_id, problem, bounds = _open(request)
    recipe, mesh = request['spatialExecution'], None
    if recipe is not None:
        grid = read_mesh(recipe, problem, bounds)
        mesh = {'axes': [_axis_summary(axis, edges) for axis, edges in zip(problem.axes, grid.edges)], 'cells': grid.cells,
                'checkCells': grid.cells * REFINEMENT ** len(problem.axes), 'regions': grid.regions.tolist()}
    fields = [{**row, 'equation': {'id': b.equation_id, 'latex': b.latex['equation']}, 'fluxLaw': {'id': b.law_id, 'latex': b.latex['law']}} for row, b in zip(_field_rows(problem), problem.balances)]
    return {'format': PREVIEW, 'version': 1, 'modelId': model_id, 'sourceSignature': problem.signature, 'fields': fields,
            'axes': [{'id': axis, 'lower': low, 'upper': high, 'unit': 'm'} for axis, (low, high) in zip(problem.axes, bounds)],
            'sides': _side_rows(problem, lambda c: {'field': c.field, 'kind': c.kind, 'equationId': c.equation_id, 'latex': c.latex}),
            'data': [{'id': name, 'latex': problem.symbols[name]['latex'], 'unit': problem.symbols[name]['unit'], 'varies': bool(problem.symbols[name]['dependsOn']),
                      'positive': problem.symbols[name]['positive'], 'absolute': name in problem.absolute} for name in problem.data],
            'scheme': _formulas(problem), 'limits': {'cells': largest(problem.axes, len(problem.fields)), 'regions': MAX_REGIONS}, 'mesh': mesh}


LARGEST = 1e150     # above it a square can no longer be written


def _checks(problem, solution):
    checks = [{'id': 'linear_residual', 'valor': solution.residual, 'tolerancia': RESIDUAL_TOLERANCE, 'descripcion': 'Linear system: largest componentwise backward error'}]
    for n, field in enumerate(problem.fields):
        checks += [{'id': 'balance:' + field, 'valor': float(solution.balance[n]), 'tolerancia': BALANCE_TOLERANCE,
                    'descripcion': 'Balance of ' + field + ': flow through the sides minus production, relative to all that is exchanged'},
                   {'id': 'cell_balance:' + field, 'valor': float(solution.cell_balance[n]), 'tolerancia': BALANCE_TOLERANCE,
                    'descripcion': 'Balance of ' + field + ' in its worst cell, relative to all that is exchanged'}]
        if solution.limits[n] is not None:
            (low, high), values = solution.limits[n], solution.values[n]
            checks.append({'id': 'maximum_principle:' + field, 'valor': max(0.0, low - float(values.min()), float(values.max()) - high), 'tolerancia': 1e-9 * float(np.max(np.abs(values))),
                           'descripcion': 'Without production, no value of ' + field + ' is outside those of the surroundings'})
    return checks


def _estimate(problem, grid, mesh, coarse, fine, fine_mesh):
    centre = (slice(None), *(slice(REFINEMENT // 2, None, REFINEMENT) for _ in problem.axes))
    same = fine.values.reshape(-1, *(REFINEMENT * n for n in grid.shape))[centre].reshape(len(problem.fields), -1)
    fields = {}
    for n, field in enumerate(problem.fields):
        difference = RICHARDSON * np.abs(coarse.values[n] - same[n])
        fields[field] = {'maximum': float(difference.max()), 'rootMeanSquare': float(np.sqrt(np.sum(difference ** 2 * mesh.volumes) / np.sum(mesh.volumes))),
                         'location': [float(x) for x in mesh.centres[int(np.argmax(difference))]],
                         'sides': {side: RICHARDSON * abs(_total(mesh, coarse, n, side) - _total(fine_mesh, fine, n, side)) for side in mesh.parts}}
    return {'method': 'cells_cut_in_three', 'factor': RICHARDSON, 'fields': fields}


def _total(mesh, solution, field, side):
    return float(np.sum(solution.flows[field, mesh.inner + mesh.on(side)]))


def _admissible(problem, solution):
    for n, field in enumerate(problem.fields):
        row, lowest = problem.symbols[field], min(float(solution.values[n].min()), float(solution.boundary_values[n].min()))
        if lowest <= 0 and row['dimension'] == ABSOLUTE:
            _fail('below_absolute_zero', 'spatial', 'With these data ' + field + ' falls to ' + format(lowest, '.6g') + ' K. The given flow leaves faster than a real body allows; review the data.')
        if lowest <= 0 and row['positive']:
            _fail('premise_not_met', field, field + ' must be positive: the deduction recorded this condition. With these data it falls to ' + format(lowest, '.6g') + ' (SI).')


def resolve(request):
    """Solve the published problem with the recipe and return a common result set."""
    model_id, problem, bounds = _open(request)
    recipe = request['spatialExecution']
    if recipe is None:
        _fail('missing_recipe', 'spatialExecution', 'Choose the mesh in Transform first.')
    grid = read_mesh(recipe, problem, bounds)
    data = Data(problem, *read_data(recipe, problem))
    first = problem.balances[0].field
    sides, found = [(c.side, c.axis, c.end) for c in problem.conditions if c.field == first], []
    for number, which in enumerate((grid, grid.refined(REFINEMENT))):
        check()
        mesh = to_mesh(which, sides)
        coefficients = data.coefficients(mesh)
        with np.errstate(all='ignore'):
            solution = solve(mesh, coefficients, problem.fields)
        if not all(np.all(np.abs(v) < LARGEST) for v in (solution.values, solution.flows, solution.boundary_values, solution.production)):
            _fail('not_finite', 'spatial', 'With these data the solution has numbers too large to be written. Review the values and their units.')
        if number == 0:
            _admissible(problem, solution)
        found.append((mesh, coefficients, solution))
        failed = [row for row in _checks(problem, solution) if not row['valor'] <= row['tolerancia']]
        if failed:
            _fail('not_accurate', 'spatial', 'The solution on the ' + ('chosen', 'check')[number] + ' mesh is not accurate enough: ' + '; '.join(row['descripcion'] + ' is ' + format(row['valor'], '.2e') for row in failed)
                  + '. The numbers of this problem (cell sizes, flux coefficients, exchange with the surroundings) differ too much for this calculation.')
    check()
    return _publish(model_id, problem, recipe, grid, data, *found)


def _publish(model_id, problem, recipe, grid, data, chosen, finer):
    mesh, coefficients, solution = chosen
    axes, rows = problem.axes, _field_rows(problem)
    found, marked = notices(problem, data, grid, mesh, coefficients, solution)
    series = []
    for n, row in enumerate(rows):
        field, flux = row['id'], solution.flux_vectors(mesh, n)
        values = solution.values[n]
        if problem.symbols[field]['dimension'] != ABSOLUTE and values.min() < -1e-12 * np.max(np.abs(values)):
            found.append({'code': 'negative_values', 'field': field, 'sides': [], 'message': field + ' has negative values, down to ' + format(float(values.min()), '.4g') + ' ' + row['unit']
                          + '. If this quantity cannot be negative (for example a density or a concentration), the source or the conditions of this model take out more than there is, and this result has no physical meaning.'})
        series.append(serie('field:' + field, field, row['unit'], axes, values.reshape(grid.shape).tolist()))
        series += [serie('flux:' + field + ':' + axis, 'Flux of the balance of ' + field + ' along ' + axis, row['fluxUnit'], axes, flux[:, a].reshape(grid.shape).tolist()) for a, axis in enumerate(axes)]
        for number, side in enumerate(mesh.parts):
            normal = next(c.axis for c in problem.conditions if c.side == side)
            faces, along = mesh.on(side), [a for a in range(len(axes)) if a != normal]
            shape = tuple(grid.shape[a] for a in along)
            density = solution.flows[n, mesh.inner + faces] / mesh.areas[mesh.inner + faces]
            series += [serie('total:' + field + ':' + side, 'Flow of the balance of ' + field + ' leaving through ' + side, row['totalUnit'], [], _total(mesh, solution, n, side)),
                       serie('side_flux:' + field + ':' + side, 'Outward flux of the balance of ' + field + ' on ' + side, row['fluxUnit'], [axes[a] for a in along], density.reshape(shape).tolist()),
                       serie('side_value:' + field + ':' + side, field + ' on ' + side, row['unit'], [axes[a] for a in along], solution.boundary_values[n, faces].reshape(shape).tolist())]
        series.append(serie('production:' + field, 'Production inside, in the balance of ' + field, row['totalUnit'], [], float(np.sum(solution.production[n]))))
    report = {'version': 1, 'sourceSignature': problem.signature, 'recipe': recipe, 'fields': rows,
              'axes': [_axis_summary(axis, edges) for axis, edges in zip(axes, grid.edges)], 'cells': grid.cells, 'checkCells': grid.cells * REFINEMENT ** len(axes),
              'regions': grid.regions.tolist(), 'sides': _side_rows(problem, lambda c: {'field': c.field, 'kind': c.kind, 'meshDependent': (c.field, c.side) in marked}),
              'errorEstimate': _estimate(problem, grid, mesh, solution, finer[2], finer[0]), 'notices': found}
    result = conjunto(str(model_id) + '.spatial', 'Steady fields', 'resuelto', {'motor': ENGINE, 'metodo': METHOD, 'firma': None, 'spatial': report},
                      [eje(axis, axis, 'coordenada', 'm', grid.centres[n]) for n, axis in enumerate(axes)], series, verificaciones=_checks(problem, solution), modeloId=model_id)
    return leer_resultados(result)
