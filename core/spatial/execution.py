"""Transform preview and Solve of one spatial model, steady or in time.

The recipe holds the mesh, the regions and the data; the equations and the
conditions are read again from the deduction on every request.
"""
from dataclasses import dataclass, replace

import numpy as np

from core import unidades as un
from core.cancellation import check
from core.resultados import conjunto, eje, leer_resultados, serie

from . import linear
from .errors import SpatialError
from .finite_volume import solve
from .notices import RELEVANT, notices, time_layers
from .problem import ABSOLUTE, read_problem
from .recipe import MAX_REGIONS, Data, read_data, read_mesh, read_times, times as multiplied
from .structured import REFINEMENT, largest, to_mesh
from .transient import Forcing, Frame, Within, march

PREVIEW = 'rage.spatial-discretization'
ENGINE = 'rage.spatial'
METHOD, METHOD_IN_TIME = 'finite_volume_', 'finite_volume_sdirk4_'      # and the linear methods used on the chosen mesh
RICHARDSON = 1.5    # 1/(1 - 3^-p) for p = 1; the factor of a second-order error is 1.125
RESIDUAL_TOLERANCE = 1e-10
BALANCE_TOLERANCE = 1e-9
BEYOND = 10.0       # errors of one step by which a value may pass the limits of its surroundings
COVERED, NOTICED = 2.0, 1e-3    # times the estimated error, and of the range of a field: a difference inside a cell that is told
SUPPLIED = 0.05         # of what the sources or the given fluxes supply: the most that two counts of it may differ
LOOKS = 40              # instants between results at which the sides are compared with each other
CHECK_TOLERANCE = 0.1   # tolerance of the steps on the check mesh, over the chosen one
MAX_PUBLISHED = 1_000_000   # numbers in the maps of a result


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


def _amount(flow):
    """The unit of a flow times a second. J/m is the name a reader expects, not N."""
    if flow.startswith('W'):
        return 'J' + flow[1:]
    dimension = dict(un.interpretar(flow)['dimension'])
    dimension['T'] = dimension.get('T', 0) + 1
    return un.unidad_SI(dimension)


def _axis_summary(axis, edges):
    widths = np.diff(edges)
    return {'id': axis, 'edges': [float(e) for e in edges], 'cells': len(widths), 'smallest': float(widths.min()), 'largest': float(widths.max())}


def _field_rows(problem):
    return [{'id': b.field, 'latex': b.latex['field'], 'family': b.family, 'unit': _unit(problem.symbols[b.field]['dimension']), 'fluxUnit': _unit(b.flux_dimension),
             'totalUnit': _unit(b.flux_dimension, length=len(problem.axes) - 1), **({'amountUnit': _amount(_unit(b.flux_dimension, length=len(problem.axes) - 1))} if problem.time else {})} for b in problem.balances]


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
    if problem.time:
        balance = r'C_P V_P\,\frac{d%s_P}{dt} = -\sum_{f\in\partial P} Q_f' % u + ''.join('+' + t for t in terms)
    else:
        balance = r'\sum_{f\in\partial P} Q_f = ' + ('+'.join(terms) or '0')
    rows = [('Balance of cell P', balance),
            ('Flow through an inner face, from P to its neighbour N', r'Q_f=\frac{A_f\,(%s_P-%s_N)}{d_P/K_P+d_N/K_N}' % (u, u))]
    for kind, title, latex in (('value', 'Side with a given value', r'Q_b=\frac{K_P A_b}{d_P}\,(%s_P-%s_b)' % (u, u)),
                               ('exchange', 'Side with an exchange with the surroundings', r'Q_b=\frac{A_b\,(%s_P-%s_\infty)}{d_P/K_P+1/h}' % (u, u)),
                               ('flux', 'Side with a given flux', r'Q_b=q_b A_b'), ('closed', 'Closed side', r'Q_b=0')):
        if kind in kinds:
            rows.append((title, latex))
    if problem.time:
        inside = r'\Big(%s-\sum_f Q_f\Big)^{(j)}' % '+'.join(terms) if terms else r'\Big(-\sum_f Q_f\Big)^{(j)}'
        rows.append(('One step of size Δt, in five stages; the last stage is the end of the step', r'C_P V_P\,\frac{%s_P^{(i)}-%s_P^{\,n}}{\Delta t}=\sum_{j\le i} a_{ij}\,%s,\qquad %s_P^{\,n+1}=%s_P^{(5)}' % (u, u, inside, u, u)))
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
            'scheme': _formulas(problem), 'limits': {'cells': largest(problem.axes, len(problem.fields), bool(problem.time)), 'regions': MAX_REGIONS}, 'mesh': mesh,
            'time': None if problem.time is None else {'id': problem.time, 'begins': float(problem.begins), 'unit': 's',
                                                       'starts': [{'field': s.field, 'equationId': s.equation_id, 'latex': s.latex} for s in problem.starts]}}


def _check(name, value, tolerance, text):
    return {'id': name, 'valor': float(value), 'tolerancia': tolerance, 'descripcion': text}


LARGEST = 1e150     # above it a square can no longer be written


def _checks(problem, solution):
    checks = [_check('linear_residual', solution.residual, RESIDUAL_TOLERANCE, 'Linear system: largest componentwise backward error')]
    for n, field in enumerate(problem.fields):
        checks += [_check('balance:' + field, solution.balance[n], BALANCE_TOLERANCE, 'Balance of ' + field + ': flow through the sides minus production, relative to all that is exchanged'),
                   _check('cell_balance:' + field, solution.cell_balance[n], BALANCE_TOLERANCE, 'Balance of ' + field + ' in its worst cell, relative to all that is exchanged')]
        if solution.limits[n] is not None:
            checks.append(_maximum_principle(field, solution.limits[n], solution.values[n], 1e-9 * float(np.max(np.abs(solution.values[n])))))
    return checks


def _maximum_principle(field, limits, values, tolerance):
    return _check('maximum_principle:' + field, max(0.0, limits[0] - float(values.min()), float(values.max()) - limits[1]), tolerance,
                  'Without production, no value of ' + field + ' is outside those of the surroundings')


def _checks_in_time(problem, record, views, tolerance):
    checks = [_check('linear_residual', record.residual, RESIDUAL_TOLERANCE, 'Linear systems of every step: largest componentwise backward error')]
    for n, field in enumerate(problem.fields):
        checks += [_check('balance:' + field, record.balance[n], BALANCE_TOLERANCE, 'Balance of ' + field + ' in the worst step: stored plus flow through the sides minus production, relative to all that is exchanged in it'),
                   _check('cell_balance:' + field, record.cell_balance[n], BALANCE_TOLERANCE, 'Balance of ' + field + ' in the worst cell of any step, relative to all that is exchanged in it'),
                   _check('accumulated_balance:' + field, record.accumulated[n], BALANCE_TOLERANCE, 'Balance of ' + field + ' from the start to the end, relative to all that was exchanged')]
        if record.limits[n] is not None:
            # Each step may pass a limit by its own error, so the tolerance is that of the steps.
            checks.append(_maximum_principle(field, record.limits[n], np.stack([v.values[n] for v in views]), BEYOND * tolerance * float(record.spans[n]) + 1e-9 * max(map(abs, record.limits[n]))))
    return checks


@dataclass(frozen=True)
class View:
    """What the two meshes have in common at one instant."""
    values: np.ndarray      # (fields, cells of the chosen mesh)
    totals: np.ndarray      # (fields, sides)
    left: np.ndarray = None     # (fields, sides): since the start


def _view(mesh, solution, grid, refined, left=None):
    values = solution.values
    if refined:
        centre = (slice(None), *(slice(REFINEMENT // 2, None, REFINEMENT) for _ in grid.shape))
        values = values.reshape(-1, *(REFINEMENT * n for n in grid.shape))[centre].reshape(len(values), -1).copy()
    return View(values, np.stack([np.bincount(mesh.part, flow[mesh.inner:], len(mesh.parts)) for flow in solution.flows]), left)


def _estimate(problem, mesh, coarse, fine, in_time):
    over = (lambda rows: rows) if in_time else (lambda rows: rows[0])
    fields = {}
    for n, field in enumerate(problem.fields):
        difference = [RICHARDSON * np.abs(a.values[n] - b.values[n]) for a, b in zip(coarse, fine)]
        totals = RICHARDSON * np.abs(np.stack([a.totals[n] - b.totals[n] for a, b in zip(coarse, fine)]))
        fields[field] = {'maximum': over([float(d.max()) for d in difference]), 'rootMeanSquare': over([float(d.max() * np.sqrt(np.sum((d / (d.max() or 1.0)) ** 2 * mesh.volumes) / np.sum(mesh.volumes))) for d in difference]),
                         'location': over([[float(x) for x in mesh.centres[int(np.argmax(d))]] for d in difference]),
                         'sides': {side: over(totals[:, s].tolist()) for s, side in enumerate(mesh.parts)}}
        if in_time:
            left = RICHARDSON * np.abs(np.stack([a.left[n] - b.left[n] for a, b in zip(coarse, fine)]))
            fields[field]['left'] = {side: left[:, s].tolist() for s, side in enumerate(mesh.parts)}
    return {'method': 'cells_cut_in_three', 'factor': RICHARDSON, 'fields': fields}


def _writable(solution):
    if not all(np.all(np.abs(v) < LARGEST) for v in (solution.values, solution.flows, solution.boundary_values, solution.production)):
        _fail('not_finite', 'spatial', 'With these data the solution has numbers too large to be written. Review the values and their units.')


def _below_zero(field, lowest, when):
    _fail('below_absolute_zero', 'spatial', 'With these data ' + field + ' falls to ' + format(lowest, '.6g') + ' K' + when + '. The given flow leaves faster than a real body allows; review the data.')


def _admissible(problem, solution, when=''):
    for n, field in enumerate(problem.fields):
        row, lowest = problem.symbols[field], min(float(solution.values[n].min()), float(solution.boundary_values[n].min()))
        if lowest <= 0 and row['dimension'] == ABSOLUTE:
            _below_zero(field, lowest, when)
        if lowest <= 0 and row['positive']:
            _fail('premise_not_met', field, field + ' must be positive: the deduction recorded this condition. With these data it falls to ' + format(lowest, '.6g') + ' (SI)' + when + '.')


def _march(problem, data, grid, mesh, coefficients, times, chosen=None):
    """(frames, views, record, seen) on the chosen mesh. With ``chosen``, the record of that run, on the check mesh: no step is longer than half of the one it repeats."""
    frames, views, seen = [], [], {'instants': [], 'lowest': data.starts(mesh).min(axis=1)}

    def keep(n, frame):
        _writable(frame.solution)
        views.append(_view(mesh, frame.solution, grid, chosen is not None, frame.left))
        if chosen is None:
            _admissible(problem, frame.solution, ' at ' + problem.time + ' = ' + format(times.instants[n], '.6g') + ' s')
            frames.append(frame)

    def watch(instant, walk):
        lowest = walk.values.min(axis=1) + walk.reference
        seen['instants'].append(instant)
        seen['lowest'] = np.minimum(seen['lowest'], lowest)
        for field, value in zip(problem.fields, lowest):
            if value <= 0 and problem.symbols[field]['dimension'] == ABSOLUTE:
                _below_zero(field, value, ' at ' + problem.time + ' = ' + format(instant, '.6g') + ' s')

    def half(instant):
        begins, sizes = chosen.path
        return sizes[max(0, np.searchsorted(begins, instant + 1e-12 * times.duration, side='right') - 1)] / 2
    forcing = Forcing(lambda t, inside: data.at(t, inside).supplies(mesh), data.stops[1:-1], lambda instants, inside: data.at(instants[0], inside).ahead(mesh, instants), data.allows(mesh), data.peaks(mesh),
                      (lambda t, inside: data.at(t, inside).spreads(mesh)) if chosen is None else None) if problem.driven_in_time else None
    record = march(mesh, coefficients, data.starts(mesh), times.instants, times.tolerance * (1 if chosen is None else CHECK_TOLERANCE), keep, forcing, half if chosen else None, watch if chosen is None else None)
    return frames, views, record, seen


def _same_supply(problem, chosen, finer):
    """What the sources and the given fluxes supply does not depend on the mesh nor on the field, so both runs, and two counts in each, must agree."""
    (stages, missed, size), (again, more, large) = chosen.given, finer.given
    wrong = np.argwhere(np.max(np.stack([missed, more, np.abs(stages - again)]), axis=0) > SUPPLIED * np.maximum(size, large))
    if len(wrong):
        what, n = wrong[0]
        _fail('not_accurate', 'spatial', 'The steps do not follow ' + ('the source' if what == 0 else 'the given flux') + ' in the balance of ' + problem.fields[n]
              + ': it changes in a time much shorter than them, and two counts of what it supplies differ. Use a smaller tolerance or more intervals.')


def resolve(request):
    """Solve the published problem with the recipe and return a common result set."""
    model_id, problem, bounds = _open(request)
    recipe = request['spatialExecution']
    if recipe is None:
        _fail('missing_recipe', 'spatialExecution', 'Choose the mesh in Transform first.')
    grid = read_mesh(recipe, problem, bounds)
    data, times = Data(problem, *read_data(recipe, problem)), None
    if problem.time is not None:
        times = read_times(recipe, problem)
        most = max(1, MAX_PUBLISHED // (grid.cells * len(problem.fields) * (len(problem.axes) + 1)) - 1)
        if times.intervals > most:
            _fail('too_many_results', 'time.intervals', 'The result would hold every field and flux of ' + format(grid.cells, ',') + ' cells at ' + str(times.intervals + 1)
                  + ' instants. On this mesh give at most ' + str(most) + ' intervals. The steps of the calculation do not depend on this number.')
        data = data.during(times.instants[0], times.instants[-1])
        data = data.at(times.begins, (data.stops[0] + data.stops[1]) / 2)
    first = problem.balances[0].field
    sides, found, systems = [(c.side, c.axis, c.end) for c in problem.conditions if c.field == first], [], []
    for number, which in enumerate((grid, grid.refined(REFINEMENT))):
        check()
        mesh = to_mesh(which, sides)
        data = data if number else data.exact(mesh)
        coefficients = data.coefficients(mesh)
        if times is None:
            with np.errstate(all='ignore'), linear.observed() as reports:
                solution = solve(mesh, coefficients, problem.fields)
            _writable(solution)
            if number == 0:
                _admissible(problem, solution)
            frames, views, record, seen, checks = [Frame(solution)], [_view(mesh, solution, grid, number)], None, None, _checks(problem, solution)
        else:
            with linear.observed() as reports:
                frames, views, record, seen = _march(problem, data, grid, mesh, coefficients, times, found[0][4] if number else None)
                if number == 0:
                    data.confirm(record.highest)
            checks = _checks_in_time(problem, record, views, times.tolerance * CHECK_TOLERANCE ** number)
        failed = [row for row in checks if not row['valor'] <= row['tolerancia']]
        if failed:
            _fail('not_accurate', 'spatial', 'The solution on the ' + ('chosen', 'check')[number] + ' mesh is not accurate enough: ' + '; '.join(row['descripcion'] + ' is ' + format(row['valor'], '.2e') for row in failed)
                  + '. The numbers of this problem (cell sizes, flux coefficients, exchange with the surroundings) differ too much for this calculation.')
        found.append((mesh, coefficients, frames, views, record, seen, checks))
        systems.append(linear.used(reports))
    if times is not None and problem.driven_in_time:
        _same_supply(problem, found[0][4], found[1][4])
    check()
    return _publish(model_id, problem, recipe, grid, data, times, systems, *found)


def _further(mesh, left, chosen, finer, span):
    """Whether a field is somewhere further from the value of its cell than the estimated error there and in the cells around it, where
    the difference of two meshes may change its sign."""
    error = np.abs(chosen - finer)
    low, high = mesh.owner[:mesh.inner], mesh.neighbour[:mesh.inner]
    for _ in range(mesh.centres.shape[1]):      # also those that share only a corner
        around = error.copy()
        np.maximum.at(around, low, error[high])
        np.maximum.at(around, high, error[low])
        error = around
    return bool(np.any(left > COVERED * np.maximum(RICHARDSON * error, NOTICED * span)))


def _uneven_in_time(problem, mesh, record, frames, views, finer):
    """The sources and given amounts that changed much inside the cells at some step, as ``Coefficients.uneven``.

    What they gave while they did, inside a cell, must be a part that counts of what they gave to one: the tail of a pulse is not.
    A smaller source counts too where it leaves the field further from the value of its cell than the estimated error says there.
    """
    (made, inside, *_), found = record.uneven, []
    for i, field in enumerate(problem.fields):
        parts = [('source', None, slice(mesh.cells))] + [('condition', c.side, mesh.cells + mesh.on(c.side)) for c in problem.conditions if c.field == field]
        found += [(field, what, side) for what, side, at in parts if np.max(inside[i, at]) > RELEVANT * np.max(made[i, at])]
        if (field, 'source', None) not in found and frames[0].within is not None and any(_further(mesh, f.within[i], a.values[i], b.values[i], record.spans[i]) for f, a, b in zip(frames, views, finer)):
            found.append((field, 'source', None))
    return tuple(found)


def _uneven_inside(problem, mesh, coefficients, frames, views, finer, times, spans):
    """The data that do not change by themselves in time and leave a field further from the value of some cell than the estimated error says there."""
    count, found = len(problem.fields), []
    for i, what, other, mean, spread, ends in coefficients.inside if mesh.cell_sizes is not None else ():
        left = Within(mesh, coefficients, count)

        def rows(size):
            """The term of one balance, by the size of the field that it multiplies."""
            whole = np.zeros((5, count, mesh.cells))
            whole[:, i] = mean * size, spread * np.abs(size), *multiplied(ends, size)
            return whole[0], whole[1], whole[2:]
        if what == 'value at the start':
            left.begin(*rows(1.0))
        before = None
        for n, (frame, a, b) in enumerate(zip(frames, views, finer)):
            now = 1.0 if other is None else frame.solution.values[other]
            if times is None:
                left.pass_by(np.inf, *rows(now))
            elif n:
                step = times.instants[n] - times.instants[n - 1]
                left.pass_by(step, *(rows((before + now) / 2) if what != 'value at the start' else (None, np.zeros(1))))
            before = now
            if _further(mesh, left.left[:, i].sum(axis=0), a.values[i], b.values[i], spans[i]):
                found.append((problem.fields[i], what, None))
                break
    return tuple(found)


def _all_notices(problem, data, grid, mesh, coefficients, frames, times, seen, record, views, finer):
    """Notices of every instant after the start, once each, and those of the start itself."""
    spans = record.spans if record is not None else np.ptp(np.concatenate([frames[0].solution.values, frames[0].solution.boundary_values], axis=1), axis=1)
    always = _uneven_inside(problem, mesh, coefficients, frames, views, finer, times, spans)
    coefficients = replace(coefficients, uneven=tuple(dict.fromkeys((*coefficients.uneven, *always))))
    if times is None:
        return notices(problem, data, grid, mesh, coefficients, frames[0].solution)
    found, marked = {}, set()
    uneven = (*always, *(_uneven_in_time(problem, mesh, record, frames, views, finer) if problem.driven_in_time else ()))      # of every step
    looks = [(t, n) for n, t in enumerate(times.instants) if n]
    if problem.driven_in_time:      # the sides may differ only between two results
        steps = seen['instants']
        looks += [(steps[k], min(int(np.searchsorted(times.instants, steps[k])), len(frames) - 1)) for k in sorted({int(k) for k in np.linspace(0, len(steps) - 1, LOOKS)})]
    for instant, n in looks:
        check()
        now, then = data.at(instant), coefficients
        if problem.driven_in_time:
            then = now.coefficients(mesh)
            then = replace(then, uneven=tuple(dict.fromkeys((*then.uneven, *uneven))))
        rows, sides = notices(problem, now, grid, mesh, then, frames[n].solution)
        marked |= sides
        for row in rows:
            found.setdefault((row['code'], row['field'], tuple(row['sides'])), row)
    return list(found.values()), marked


def _publish(model_id, problem, recipe, grid, data, times, systems, chosen, finer):
    mesh, coefficients, frames, views, record, seen, checks = chosen
    axes, rows, in_time = problem.axes, _field_rows(problem), times is not None
    lead, over = ([problem.time], lambda values: values) if in_time else ([], lambda values: values[0])
    found, marked = _all_notices(problem, data, grid, mesh, coefficients, frames, times, seen, record, views, finer[3])
    early = {}
    if in_time:
        early, more = time_layers(problem, data, mesh, coefficients, frames, times.instants)
        found += more
    series = []
    for n, row in enumerate(rows):
        field, solutions = row['id'], [f.solution for f in frames]
        flux = [s.flux_vectors(mesh, n) for s in solutions]
        lowest = min([float(s.values[n].min()) for s in solutions] + ([float(seen['lowest'][n])] if in_time else []))
        if problem.symbols[field]['dimension'] != ABSOLUTE and lowest < -1e-12 * max(float(np.max(np.abs(s.values[n]))) for s in solutions):
            found.append({'code': 'negative_values', 'field': field, 'sides': [], 'message': field + ' has negative values, down to ' + format(lowest, '.4g') + ' ' + row['unit']
                          + '. If this quantity cannot be negative (for example a density or a concentration), the source or the conditions of this model take out more than there is, and this result has no physical meaning.'})

        def publish(name, text, unit, along, values):
            series.append(serie(name + ':' + field if ':' not in name else name.replace(':', ':' + field + ':', 1), text, unit, [*lead, *along], over([v.tolist() if isinstance(v, np.ndarray) else float(v) for v in values])))
        publish('field', field, row['unit'], axes, [s.values[n].reshape(grid.shape) for s in solutions])
        for a, axis in enumerate(axes):
            publish('flux:' + axis, 'Flux of the balance of ' + field + ' along ' + axis, row['fluxUnit'], axes, [f[:, a].reshape(grid.shape) for f in flux])
        for number, side in enumerate(mesh.parts):
            normal = next(c.axis for c in problem.conditions if c.side == side)
            faces, along = mesh.on(side), [a for a in range(len(axes)) if a != normal]
            shape, names, areas = tuple(grid.shape[a] for a in along), [axes[a] for a in along], mesh.areas[mesh.inner:][mesh.on(side)]
            publish('total:' + side, 'Flow of the balance of ' + field + ' leaving through ' + side, row['totalUnit'], [], [v.totals[n, number] for v in views])
            publish('side_flux:' + side, 'Outward flux of the balance of ' + field + ' on ' + side, row['fluxUnit'], names, [(s.flows[n, mesh.inner + faces] / areas).reshape(shape) for s in solutions])
            publish('side_value:' + side, field + ' on ' + side, row['unit'], names, [s.boundary_values[n, faces].reshape(shape) for s in solutions])
            if in_time:
                publish('left:' + side, 'Amount of the balance of ' + field + ' that left through ' + side + ' since the start', row['amountUnit'], [], [f.left[n, number] for f in frames])
        publish('production', 'Production inside, in the balance of ' + field, row['totalUnit'], [], [np.sum(s.production[n]) for s in solutions])
        if in_time:
            publish('storing', 'Rate at which the body stores, in the balance of ' + field, row['totalUnit'], [], [np.sum(f.solution.production[n]) - np.sum(v.totals[n]) for f, v in zip(frames, views)])
            publish('stored', 'Amount stored in the body since the start, in the balance of ' + field, row['amountUnit'], [], [f.made[n] - np.sum(f.left[n]) for f in frames])     # the check accumulated_balance compares it with the change of the field
            publish('made', 'Amount produced inside since the start, in the balance of ' + field, row['amountUnit'], [], [f.made[n] for f in frames])
    report = {'version': 2 if in_time else 1, 'sourceSignature': problem.signature, 'recipe': recipe, 'fields': rows,
              'axes': [_axis_summary(axis, edges) for axis, edges in zip(axes, grid.edges)], 'cells': grid.cells, 'checkCells': grid.cells * REFINEMENT ** len(axes),
              'regions': grid.regions.tolist(), 'sides': _side_rows(problem, lambda c: {'field': c.field, 'kind': c.kind, 'meshDependent': (c.field, c.side) in marked,
                                                                                         **({'unresolved': early.get((c.field, c.side), [])} if in_time else {})}),
              'errorEstimate': _estimate(problem, mesh, views, finer[3], in_time), 'notices': found, 'linearSystems': {'chosen': systems[0], 'check': systems[1]}}
    if in_time:
        report['time'] = {'axis': problem.time, 'duration': times.duration, 'tolerance': times.tolerance, 'checkTolerance': times.tolerance * CHECK_TOLERANCE, 'steps': record.steps, 'rejected': record.rejected,
                          'smallest': record.smallest, 'largest': record.largest, 'checkSteps': finer[4].steps}
    found_axes = [eje(axis, axis, 'coordenada', 'm', grid.centres[n]) for n, axis in enumerate(axes)]
    result = conjunto(str(model_id) + '.spatial', 'Fields in time' if in_time else 'Steady fields', 'resuelto', {'motor': ENGINE, 'metodo': (METHOD_IN_TIME if in_time else METHOD) + '_and_'.join(row['method'] for row in systems[0]), 'firma': None, 'spatial': report},
                      ([eje(problem.time, problem.time, 'tiempo', 's', times.instants)] if in_time else []) + found_axes, series, verificaciones=checks, modeloId=model_id)
    return leer_resultados(result)
