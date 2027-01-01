"""F7-S1: recipe, preview, refusals, cancellation and publication of the spatial path."""
import copy
import json

import numpy as np
import pytest
from fastapi import HTTPException

from backend.api_modelo import describe_compilation, resolver_modelo
from core.cancellation import Cancelled, stoppable
from core.modelo.equation_workbench import fundamental_report
from core.resultados import ErrorResultados, leer_resultados
from core.spatial import SpatialError, prepare, resolve
from core.spatial.structured import MAX_CELLS, spaced_edges
from spatial_models import SAMPLE, Deduction, blank_draft, interface_sample, recipe

K, W3, W2, H, KAPPA = 'K', 'W/m3', 'W/m2', 'W/(m2*K)', 'W/(m*K)'


@pytest.fixture(scope='module')
def plate():
    """Two materials, generation, and the four kinds of side."""
    d = Deduction(source='S_0', varying=True, parameters=[('S_0', W3), ('T_w', K), ('T_inf', K), ('h', H), ('q_w', W2)])
    d.temperature_on('left', 'T_w')
    d.gradient_on('right')
    d.flux_on('bottom', '-q_w')
    d.convection_on('top')
    return d.draft


VALUES = {'S_0': ('1e5', W3), 'T_w': ('100', 'degC'), 'T_inf': ('25', 'degC'), 'h': ('50', H), 'q_w': ('2', 'kW/m2')}
FIELDS = {'k': ('15', {'metal': '400'}, KAPPA)}
REGION = [('metal', {'x': ['5.1', '10'], 'y': ['0', '5']})]


def request_for(draft, cells=(20, 10), values=VALUES, fields=FIELDS, regions=REGION, **options):
    preview = prepare({'draft': draft, 'spatialExecution': None})
    return {'draft': draft, 'spatialExecution': recipe(preview, cells, values=values, fields=fields, regions=regions, **options)}


def refused(request, solve=True):
    with pytest.raises(SpatialError) as caught:
        (resolve if solve else prepare)(request)
    row = caught.value.diagnostics[0]
    assert row['path'] and row['message']
    return row


def changed(request, *path, value):
    copied = copy.deepcopy(request)
    place = copied['spatialExecution']
    for key in path[:-1]:
        place = place[key]
    place[path[-1]] = value
    return copied


# --- preview ---------------------------------------------------------------------------------------------------

def test_preview_reads_everything_from_the_deduction(plate):
    empty = prepare({'draft': plate, 'spatialExecution': None})
    assert empty['mesh'] is None and [c['kind'] for s in empty['sides'] for c in s['conditions']] == ['value', 'closed', 'flux', 'exchange']
    assert {d['id']: d['varies'] for d in empty['data']} == {'S_0': False, 'T_inf': False, 'T_w': False, 'h': False, 'k': True, 'q_w': False}
    assert {d['id'] for d in empty['data'] if d['absolute']} == {'T_w', 'T_inf'}
    assert [(f['id'], f['family'], f['unit'], f['fluxUnit'], f['totalUnit']) for f in empty['fields']] == [('T', 'energy', 'K', 'W/m^2', 'W/m')] and 'S_P' in empty['scheme'][0]['latex']
    request = request_for(plate)
    request['spatialExecution']['values'] = {}                     # Transform needs no data
    mesh = prepare(request)['mesh']
    assert mesh['cells'] == 200 and mesh['checkCells'] == 1800
    for limit, axis in ((0.051, 0), (0.1, 0), (0.05, 1)):
        assert any(abs(limit - e) < 1e-15 for e in mesh['axes'][axis]['edges'])
    assert np.sum(np.array(mesh['regions']) == 0) > 0


def test_mesh_edges_grow_by_the_ratio_and_reach_every_limit():
    free = spaced_edges(0.0, 1.0, 10, 4.0, [], '')
    widths = np.diff(free)
    assert widths[-1] / widths[0] == pytest.approx(4) and np.ptp(widths[1:] / widths[:-1]) < 1e-12
    held = spaced_edges(0.0, 1.0, 5, 1.0, [0.01, 0.02, 0.99], '')
    assert {0.0, 0.01, 0.02, 0.99, 1.0} <= set(held) and len(held) == 6 and np.all(np.diff(held) > 0)
    with pytest.raises(SpatialError, match='at least 4 cells'):
        spaced_edges(0.0, 1.0, 3, 1.0, [0.1, 0.2, 0.3], 'mesh.x')


# --- result -----------------------------------------------------------------------------------------------------

def test_http_routes_solve_and_publish_a_readable_result(plate):
    request = request_for(plate)
    assert describe_compilation(copy.deepcopy(request))['mesh']['cells'] == 200
    result = json.loads(json.dumps(resolver_modelo(request)))
    leer_resultados(result)
    heat = {s['id'].split(':')[2]: s['valores'] for s in result['series'] if s['id'].startswith('total:')}
    assert heat['bottom'] == pytest.approx(-400) and heat['right'] == 0
    assert sum(heat.values()) == pytest.approx(2000, rel=1e-10)
    tampered = copy.deepcopy(result)
    next(s for s in tampered['series'] if s['id'] == 'total:T:top')['valores'] *= 1.01
    with pytest.raises(ErrorResultados, match='integral of its flux'):
        leer_resultados(tampered)
    tampered = copy.deepcopy(result)
    del tampered['procedencia']['spatial']
    with pytest.raises(ErrorResultados):
        leer_resultados(tampered)


def test_given_edges_are_used_as_written(plate):
    edges = ['0', '0.02', '0.051', '0.08', '0.1', '0.2']
    result = resolve(request_for(plate, edges={'x': edges}))
    assert result['procedencia']['spatial']['axes'][0]['edges'] == [float(e) for e in edges]
    assert refused(request_for(plate, edges={'x': ['0', '0.05', '0.1', '0.2']}))['code'] == 'limit_inside_cell'
    assert refused(request_for(plate, edges={'x': ['0', '0.1', '0.051', '0.2']}))['code'] == 'edges_not_increasing'
    assert refused(request_for(plate, edges={'x': ['0', '0.1']}))['code'] == 'edges_outside_domain'


def test_a_uniform_body_reports_no_invented_imbalance():
    d = Deduction(parameters=[('T_w', K)])
    for side in ('left', 'right', 'bottom', 'top'):
        d.temperature_on(side, 'T_w')
    result = resolve(request_for(d.draft, values={'k': ('400', KAPPA), 'T_w': ('26.85', 'degC')}, fields={}, regions=()))
    assert np.allclose(next(s['valores'] for s in result['series'] if s['id'] == 'field:T'), 300, rtol=1e-13, atol=0)


def test_cancelling_stops_the_calculation(plate):
    calls = []

    def stop():
        calls.append(1)
        return len(calls) > 4
    with pytest.raises(Cancelled), stoppable(stop):
        resolve(request_for(plate))


# --- refusals of data and recipe ------------------------------------------------------------------------------

@pytest.mark.parametrize('path, value, code', [
    (('values', 'h', 'text'), '', 'missing_data'), (('values', 'h', 'text'), 'nan', 'invalid_number'), (('values', 'h', 'text'), '-5', 'negative_exchange'),
    (('values', 'h', 'unit'), 'W/m2', 'wrong_unit'), (('values', 'h', 'unit'), 'nonsense', 'invalid_unit'), (('values', 'T_w', 'text'), '-300', 'below_absolute_zero'),
    (('values', 'q_w', 'text'), '-1e6', 'below_absolute_zero'), (('fields', 'k', 'background'), '', 'uncovered_cell'), (('fields', 'k', 'background'), '0', 'nonpositive_diffusion'),
    (('fields', 'k', 'regions'), {}, 'missing_data'), (('values', 'extra'), {'text': '1', 'unit': 'K'}, 'unknown_quantity'), (('values',), {}, 'missing_data'),
    (('mesh', 'x', 'cells'), 0, 'invalid_cells'), (('mesh', 'x', 'cells'), 20_000, 'too_many_cells'), (('mesh', 'x', 'ratio'), '1e5', 'invalid_ratio'),
    (('mesh', 'x', 'cells'), 1, 'too_few_cells'), (('mesh',), {'x': {'cells': 5, 'ratio': '1'}}, 'invalid_recipe'), (('sourceSignature',), 'old', 'outdated_recipe'),
    (('regions', 0, 'box', 'x'), ['5', '30'], 'region_outside_domain'), (('regions', 0, 'unit'), 's', 'wrong_unit'),
])
def test_each_wrong_datum_is_refused_where_it_is(plate, path, value, code):
    assert refused(changed(request_for(plate), *path, value=value))['code'] == code


def test_overlapping_regions_are_refused(plate):
    request = request_for(plate, regions=[*REGION, ('other', {'x': ['8', '15'], 'y': ['0', '10']})])
    assert refused(request, solve=False)['code'] == 'overlapping_regions'


def test_the_largest_mesh_is_stated(plate):
    assert prepare({'draft': plate, 'spatialExecution': None})['limits']['cells'] == MAX_CELLS[2]
    assert prepare(request_for(plate, cells=(400, 250)))['mesh']['cells'] == MAX_CELLS[2]


def test_http_refusals_are_located(plate):
    with pytest.raises(HTTPException) as caught:
        resolver_modelo(changed(request_for(plate), 'values', 'h', 'text', value=''))
    assert caught.value.status_code == 422 and caught.value.detail['diagnostics'][0]['path'] == 'values.h'


def test_a_temperature_difference_does_not_accept_degrees_celsius():
    d = Deduction(parameters=[('T_w', K), ('DeltaT', K)])
    d.temperature_on('left', 'T_w')
    d.temperature_on('right', 'T_w+DeltaT')
    d.gradient_on('bottom')
    d.gradient_on('top')
    values = {'k': ('1', KAPPA), 'T_w': ('300', K), 'DeltaT': ('10', 'degC')}
    assert refused(request_for(d.draft, values=values, fields={}, regions=()))['code'] == 'ambiguous_unit'


# --- refusals of the model ------------------------------------------------------------------------------------

def preview_refusal(draft):
    return refused({'draft': draft, 'spatialExecution': None}, solve=False)


def closed(d, skip=()):
    for side in ('left', 'right', 'bottom', 'top'):
        if side not in skip:
            d.temperature_on(side, 'T_w')
    return d


def test_only_fluxes_have_no_unique_solution():
    d = Deduction(source='S_0', parameters=[('S_0', W3), ('q_w', W2)])
    for side in ('left', 'right', 'bottom'):
        d.gradient_on(side)
    d.flux_on('top', 'q_w')
    values = {'k': ('2', KAPPA), 'S_0': ('1e4', W3), 'q_w': ('1000', W2)}
    row = refused(request_for(d.draft, values=values, fields={}, regions=()))
    assert row['code'] == 'undetermined_field'
    row = refused(request_for(d.draft, values={**values, 'q_w': ('900', W2)}, fields={}, regions=()))
    assert row['code'] == 'no_steady_state' and '200' in row['message'] and '180' in row['message']


def test_models_outside_the_executed_form_are_refused_with_their_place():
    assert preview_refusal(blank_draft())['code'] == 'no_spatial_model'
    d = closed(Deduction(parameters=[('T_w', K)]), skip=('top',))
    row = preview_refusal(d.draft)
    assert row['code'] == 'missing_condition' and row['path'].endswith('.top')
    d.temperature_on('top', 'T_w')
    d.gradient_on('top')
    assert preview_refusal(d.draft)['code'] == 'repeated_condition'
    assert preview_refusal(closed(Deduction(conductivity='k_0*T(x, y)/T_w', parameters=[('k_0', KAPPA), ('T_w', K)])).draft)['code'] == 'nonlinear'
    growing = closed(Deduction(source='S_0*T(x, y)/T_w', parameters=[('S_0', W3), ('T_w', K)]))
    assert refused(request_for(growing.draft, values={'k': ('1', KAPPA), 'S_0': ('10', W3), 'T_w': ('300', K)}, fields={}, regions=()))['code'] == 'growing_source'
    radiating = closed(Deduction(parameters=[('T_w', K), ('s_r', 'W/(m2*K^4)')]), skip=('top',))
    radiating.flux_on('top', 's_r*T_w^4')
    assert prepare({'draft': radiating.draft, 'spatialExecution': None})['sides'][3]['conditions'][0]['kind'] == 'flux'


def test_a_steady_field_in_a_balance_with_time_is_refused():
    d = closed(Deduction(steady=False, parameters=[('T_w', K)]))
    assert preview_refusal(d.draft)['code'] == 'mixed_time'


def test_a_product_rule_form_is_not_conservative():
    """The same physics after expanding d(k dT) by the product rule no longer balances cell by cell."""
    d = closed(Deduction(conductivity='k_0*(1+b*x)', parameters=[('k_0', KAPPA), ('b', '1/m'), ('T_w', K)]))
    from core.spatial.expressions import Reader
    tree = {'tipo': 'producto', 'argumentos': [{'tipo': 'simbolo', 'id': 'k'}, {'tipo': 'derivada', 'expresion': {'tipo': 'simbolo', 'id': 'T'}, 'respecto': 'x', 'orden': 2}]}
    with pytest.raises(SpatialError) as caught:
        Reader(['T'], ('x', 'y'), {'k': ('x', 'y')}).read(tree, 'row')
    assert caught.value.code == 'not_conservative'
    assert prepare({'draft': d.draft, 'spatialExecution': None})['data'][0]['id'] == 'T_w'


def test_a_mixture_of_forms_is_refused_by_the_reader():
    from core.spatial.expressions import Reader
    t, x = {'tipo': 'simbolo', 'id': 'T'}, lambda e, a: {'tipo': 'derivada', 'expresion': e, 'respecto': a, 'orden': 1}
    reader = Reader(['T'], ('x', 'y'), {})
    for tree, code in ((x(x(t, 'x'), 'y'), 'cross_derivative'), ({'tipo': 'producto', 'argumentos': [t, x(t, 'x')]}, 'nonlinear'),
                       ({'tipo': 'potencia', 'base': t, 'exponente': {'tipo': 'numero', 'valor': 4}}, 'nonlinear'), (x(x(x(t, 'x'), 'x'), 'x'), 'unsupported_form')):
        with pytest.raises(SpatialError) as caught:
            reader.read(tree, 'row')
        assert caught.value.code == code


def test_a_relation_recorded_for_the_conductivity_reaches_the_conditions():
    """k(x, y) = k_0 (1 + b x) is recorded but not substituted: k is not asked as a datum and both forms agree."""
    results = []
    for conductivity in ('k_0*(1+b*x)', None):
        parameters = [('k_0', KAPPA), ('b', '1/m'), ('T_w', K), ('T_inf', K), ('h', H)]
        d = Deduction(parameters=parameters, **({'conductivity': conductivity} if conductivity else {'varying': True}))
        if not conductivity:
            d.op('declare_relation', relationKind='constitutive', left=d.q('k(x, y)'), right=d.text('k_0*(1+b*x)'), reason='Linear property')
        d.temperature_on('left', 'T_w')
        d.gradient_on('right')
        d.gradient_on('bottom')
        d.convection_on('top')
        values = {'k_0': ('2', KAPPA), 'b': ('3', '1/m'), 'T_w': ('400', K), 'T_inf': ('300', K), 'h': ('20', H)}
        results.append(resolve(request_for(d.draft, values=values, fields={}, regions=())))
    a, b = (np.array(next(s['valores'] for s in r['series'] if s['id'] == 'field:T')) for r in results)
    np.testing.assert_allclose(a, b, rtol=1e-13)


def test_the_time_only_compiler_still_refuses_spatial_models(plate):
    block = fundamental_report(plate)['spatial']
    assert block['solve'] == {'accepted': False, 'code': 'requires_discretization'}


def test_a_listed_quantity_identifier_can_name_the_conductivity():
    """The panel inserts quantities by their listed identifiers, as in every other expression."""
    model = Deduction(varying=True)
    report = model.report
    operation = next(o for o in model.draft['definition']['operations'] if o['kind'] == 'declare_fourier_law')
    position = model.draft['definition']['operations'].index(operation) + 1
    listed = next(q for q in report['quantities'] if q['name'] == 'k(x, y)')
    edit = {k: v for k, v in operation.items() if k != 'sourceSignatures'} | {'coefficient': '2*' + listed['input']}
    changed = fundamental_report(model.draft, {'kind': 'replace', 'position': position, 'operation': edit, 'reason': 'Twice the conductivity'})
    assert changed['definition']['operations'][position - 1]['coefficient'] == '2*' + listed['id']


def test_the_sample_of_the_interface_is_current():
    """frontend/testing/spatialExecution.json; rewrite it with ``python tests/spatial_models.py``."""
    def same(a, b, path=''):
        if isinstance(a, dict):
            assert isinstance(b, dict) and set(a) == set(b), path
            for k in a:
                same(a[k], b[k], path + '.' + k)
        elif isinstance(a, list):
            assert isinstance(b, list) and len(a) == len(b), path
            for i, (x, y) in enumerate(zip(a, b)):
                same(x, y, path + '.' + str(i))
        elif isinstance(a, float) or isinstance(b, float):
            assert a == pytest.approx(b, rel=1e-6, abs=1e-6), path
        else:
            assert a == b, path
    same(json.loads(json.dumps(interface_sample())), json.loads(SAMPLE.read_text(encoding='utf8')))


# --- findings of the independent review (30 December 2026) -------------------------------------------------------

WALL = [('T_w', K), ('T_inf', K), ('h', H), ('q_w', W2), ('S_0', W3), ('L', 'm'), ('k_2', KAPPA)]


def wall(**options):
    return Deduction(**{'sizes': ('10',), 'parameters': WALL, **options})


def solved(model, cells, **data):
    preview = prepare({'draft': model.draft, 'spatialExecution': None})
    return resolve({'draft': model.draft, 'spatialExecution': recipe(preview, cells, **data)})


def stopped(code, action):
    with pytest.raises(SpatialError) as caught:
        action()
    assert caught.value.code == code, str(caught.value)
    return str(caught.value)


def heat(result, side):
    return next(s['valores'] for s in result['series'] if s['id'] == 'total:T:' + side)


def test_a_side_closed_with_another_fourier_law_is_refused():
    model = wall()
    model.temperature_on('left', 'T_w')
    model.fourier = model.op('declare_fourier_law', sources=[model.balance], symbol=model.q('heat_flux_energy__dominio(x, y, z, t)'), potential=model.q('T(x)'),
                             coefficient=model.text('k_2'), reason='Another solid')
    model.flux_on('right', 'q_w')
    assert 'another flux law' in stopped('several_flux_laws', lambda: prepare({'draft': model.draft, 'spatialExecution': None}))


def test_a_relation_substituted_in_the_balance_is_not_asked_again():
    model = wall(source='S_0')
    relation = model.op('declare_relation', relationKind='constitutive', left=model.q('k'), right=model.text('2*k_2'), reason='Twice')
    model.equation = model.op('substitute', sources=[model.equation], relation=relation, symbol=model.q('k'))
    model.temperature_on('left', 'T_w')
    model.temperature_on('right', 'T_w')
    assert [d['id'] for d in prepare({'draft': model.draft, 'spatialExecution': None})['data']] == ['S_0', 'T_w', 'k_2']
    result = solved(model, 9, values={'k_2': (1.0, KAPPA), 'S_0': (1000.0, W3), 'T_w': (300.0, K)})
    assert heat(result, 'left') == pytest.approx(50, rel=1e-12) and heat(result, 'right') == pytest.approx(50, rel=1e-12)


@pytest.mark.parametrize('left, right', [('2*k_2', 'k'), ('h*L/k', '3')])
def test_a_relation_that_cannot_be_applied_is_refused(left, right):
    model = wall()
    model.op('declare_relation', relationKind='constitutive', left=model.text(left), right=model.text(right), reason='Link')
    model.temperature_on('left', 'T_w')
    model.convection_on('right')
    stopped('unapplied_relation', lambda: prepare({'draft': model.draft, 'spatialExecution': None}))


def test_a_coordinate_outside_the_domain_is_never_a_datum():
    model = wall(source='S_0*z/L', expand=False)
    model.temperature_on('left', 'T_w')
    model.temperature_on('right', 'T_w')
    stopped('coordinates', lambda: prepare({'draft': model.draft, 'spatialExecution': None}))


@pytest.mark.parametrize('size, unit, k, h, source, cells', [('1', 'mm', 400.0, 5.0, 1e5, 100), ('10', 'mm', 400.0, 5.0, 1e4, 1000), ('0.5', 'mm', 150.0, 10.0, 1e6, 200), ('0.1', 'mm', 400.0, 5.0, 1e7, 10)])
def test_a_thin_weakly_cooled_plate_is_solved_accurately(size, unit, k, h, source, cells):
    model = wall(source='S_0', sizes=(size,), unit=unit)
    model.gradient_on('left')
    model.convection_on('right')
    result = solved(model, cells, values={'k': (k, KAPPA), 'h': (h, H), 'S_0': (source, W3), 'T_inf': (300.0, K)})
    total = source * float(size) / 1000
    assert heat(result, 'right') == pytest.approx(total, rel=1e-12)
    assert next(s['valores'] for s in result['series'] if s['id'] == 'side_value:T:right') == pytest.approx(300 + total / h, rel=1e-12)
    assert all(row['valor'] <= row['tolerancia'] for row in result['verificaciones'])


def test_convection_with_an_extra_loss_has_no_false_absolute_zero():
    model = wall()
    model.temperature_on('left', 'T_w')
    model.convection_on('right', 'h', 'T_inf-q_w/h')
    result = solved(model, 5, values={'k': (10.0, KAPPA), 'h': (1.0, H), 'q_w': (400.0, W2), 'T_inf': (300.0, K), 'T_w': (400.0, K)})
    assert heat(result, 'right') == pytest.approx(500 / 1.01, rel=1e-12)


def test_a_field_cannot_vary_where_the_deduction_says_it_does_not():
    class Layered(Deduction):
        def op(self, kind, **fields):
            if kind == 'declare_symbol' and fields['name'] == 'kx':
                return super().op('declare_function', name='kx', unit=KAPPA, dependencies=[self.q('x')])
            return super().op(kind, **fields)
    model = Layered(sizes=('10', '10'), parameters=[('T_w', K), ('kx', KAPPA)], conductivity='kx(x)')
    model.temperature_on('left', 'T_w')
    for side in ('right', 'bottom', 'top'):
        model.gradient_on(side)
    data = {'values': {'T_w': (400.0, K)}, 'fields': {'kx': ('1', {'a': '100'}, KAPPA)}}
    assert 'along y' in stopped('unexpected_variation', lambda: solved(model, 10, regions=[('a', {'x': ['0', '10'], 'y': ['0', '5']})], **data))
    solved(model, 10, regions=[('a', {'x': ['0', '5'], 'y': ['0', '10']})], **data)


def test_a_region_without_cells_is_refused():
    model = wall(varying=True)
    model.temperature_on('left', 'T_w')
    model.temperature_on('right', 'T_inf')
    stopped('empty_region', lambda: solved(model, 10, regions=[('thin', {'x': ['5', '5.00000000001']})], values={'T_w': (400.0, K), 'T_inf': (300.0, K)}, fields={'k': ('1', {'thin': '2'}, KAPPA)}))


def notices(result):
    evidence = result['procedencia']['spatial']
    return [n['code'] for n in evidence['notices']], {s['id'] for s in evidence['sides'] if s['conditions'][0]['meshDependent']}


@pytest.mark.parametrize('h, expected', [(10.0, []), (1e5, ['corner_layer'])])
def test_a_layer_thinner_than_the_corner_cell_is_reported(h, expected):
    model = Deduction(sizes=('10', '10'), parameters=[('T_w', K), ('T_inf', K), ('h', H)])
    model.temperature_on('left', 'T_w')
    model.gradient_on('right')
    model.gradient_on('bottom')
    model.convection_on('top')
    codes, marked = notices(solved(model, 40, values={'k': (1.0, KAPPA), 'h': (h, H), 'T_w': (400.0, K), 'T_inf': (300.0, K)}))
    assert codes == expected and marked == ({'left', 'top'} if expected else set())


@pytest.mark.parametrize('ratio, expected', [(3.0, []), (10.0, ['material_point'])])
def test_materials_that_touch_at_one_point(ratio, expected):
    """The exact heat of this square is k dT sqrt(ratio) (Keller, Dykhne). Without a notice the estimate covers the error."""
    model = Deduction(sizes=('10', '10'), varying=True, parameters=[('T_w', K), ('T_inf', K)])
    model.temperature_on('left', 'T_w')
    model.temperature_on('right', 'T_inf')
    model.gradient_on('bottom')
    model.gradient_on('top')
    result = solved(model, 40, regions=[('a', {'x': ['0', '5'], 'y': ['0', '5']}), ('b', {'x': ['5', '10'], 'y': ['5', '10']})],
                    values={'T_w': (400.0, K), 'T_inf': (300.0, K)}, fields={'k': ('1', {'a': repr(ratio), 'b': repr(ratio)}, KAPPA)})
    codes, marked = notices(result)
    assert codes == expected and marked == ({'left', 'right'} if expected else set())
    error, estimate = abs(heat(result, 'right') - 100 * ratio ** 0.5), result['procedencia']['spatial']['errorEstimate']['fields']['T']['sides']['right']
    assert (estimate >= error) == (not expected), (estimate, error)


def test_the_reader_rejects_altered_evidence():
    sample = json.loads(SAMPLE.read_text(encoding='utf8'))['result']
    leer_resultados(copy.deepcopy(sample))
    assert sample['procedencia']['spatial']['errorEstimate']['method'] == 'cell_means_cut_in_three'
    older = copy.deepcopy(sample)       # saved when the estimate was of the centre of each cell
    older['procedencia']['spatial']['errorEstimate']['method'] = 'cells_cut_in_three'
    leer_resultados(older)

    def series(result, name):
        return next(s for s in result['series'] if s['id'] == name)
    changes = {
        'mark': lambda r, e: e['sides'][0]['conditions'][0].update(meshDependent=True), 'moved region': lambda r, e: e['regions'][0].__setitem__(0, 0),
        'untold jump': lambda r, e: e['notices'].append({'code': 'corner_jump', 'field': 'T', 'sides': ['left'], 'message': 'x'}),
        'false negative': lambda r, e: e['notices'].append({'code': 'negative_values', 'field': 'T', 'sides': [], 'message': 'x'}),
        'second check': lambda r, e: r['verificaciones'].insert(0, {**r['verificaciones'][0]}), 'factor': lambda r, e: e['errorEstimate'].update(factor=100),
        'reversed flux': lambda r, e: series(r, 'flux:T:x').update(valores=[[-v for v in row] for row in series(r, 'flux:T:x')['valores']]),
        'one flux': lambda r, e: series(r, 'flux:T:y')['valores'][3].__setitem__(2, 1e4),
        'temperature': lambda r, e: series(r, 'field:T')['valores'][0].__setitem__(0, -5.0), 'regions': lambda r, e: e.update(regions='x'), 'region': lambda r, e: e['regions'][0].__setitem__(0, 7),
        'recipe': lambda r, e: e.update(recipe={}), 'cells': lambda r, e: e['recipe']['mesh']['x'].update(cells=9), 'signature': lambda r, e: e.update(sourceSignature=None),
        'unknown': lambda r, e: e['fields'][0].update(id='q'), 'unit': lambda r, e: e['fields'][0].update(totalUnit='K'), 'smallest': lambda r, e: e['axes'][0].update(smallest=-1.0),
        'insulated': lambda r, e: e['sides'][0]['conditions'][0].update(kind='closed'), 'rms': lambda r, e: e['errorEstimate']['fields']['T'].update(rootMeanSquare=1e9), 'method': lambda r, e: e['errorEstimate'].update(method='exact'),
        'location': lambda r, e: e['errorEstimate']['fields']['T'].update(location=[9.0, 9.0]), 'tolerance': lambda r, e: r['verificaciones'][0].update(valor=1e3, tolerancia=1e9),
        'wall': lambda r, e: r['series'].remove(series(r, 'side_value:T:left')), 'motor': lambda r, e: r['procedencia'].update(motor='other')}
    for name, change in changes.items():
        bad = copy.deepcopy(sample)
        change(bad, bad['procedencia']['spatial'])
        with pytest.raises(ErrorResultados):
            leer_resultados(bad)
            pytest.fail(name)


def test_a_relation_with_the_unknown_never_makes_it_a_datum():
    model = wall(parameters=[*WALL, ('C_h', 'W/(m2*K2)')])
    model.op('declare_relation', relationKind='constitutive', left=model.q('h'), right=model.text('C_h*(T(x)-T_inf)'), reason='Natural convection')
    model.temperature_on('left', 'T_w')
    model.convection_on('right')
    stopped('nonlinear', lambda: prepare({'draft': model.draft, 'spatialExecution': None}))


def test_two_relations_of_an_unused_quantity_still_restrict_the_data():
    model = wall(parameters=[*WALL, ('Bi', '1')])
    model.op('declare_relation', relationKind='constitutive', left=model.q('Bi'), right=model.text('h*L/k'), reason='Definition')
    model.temperature_on('left', 'T_w')
    model.convection_on('right')
    assert 'Bi' not in {d['id'] for d in prepare({'draft': model.draft, 'spatialExecution': None})['data']}
    model.op('declare_relation', relationKind='constitutive', left=model.q('Bi'), right='3', reason='Given')
    stopped('unapplied_relation', lambda: prepare({'draft': model.draft, 'spatialExecution': None}))


def test_strong_absorption_with_weak_convection_is_published():
    model = wall()
    model.temperature_on('left', 'T_w')
    model.convection_on('right', 'h', 'T_inf-q_w/h')
    result = solved(model, 5, values={'k': (100.0, KAPPA), 'h': (1e-3, H), 'q_w': (-1000.0, W2), 'T_inf': (300.0, K), 'T_w': (400.0, K)})
    assert heat(result, 'right') == pytest.approx((400 - 300 - 1e6) / (1e-3 + 1e3), rel=1e-12)


def test_no_notice_where_nothing_flows():
    model = Deduction(sizes=('10', '10'), varying=True, parameters=[('T_w', K)])
    for side in ('left', 'right', 'bottom'):
        model.temperature_on(side, 'T_w')
    model.gradient_on('top')
    result = solved(model, 10, regions=[('a', {'x': ['0', '5'], 'y': ['0', '5']}), ('b', {'x': ['5', '10'], 'y': ['5', '10']})],
                    values={'T_w': (400.0, K)}, fields={'k': ('1', {'a': '100', 'b': '100'}, KAPPA)})
    assert notices(result) == ([], set())


def solved_plate(cells=(12, 10)):
    model = Deduction(sizes=('10', '6'), parameters=[('T_w', 'K'), ('T_c', 'K')])
    for side in ('left', 'right', 'bottom', 'top'):
        model.temperature_on(side, 'T_c' if side == 'top' else 'T_w')
    return resolve(request_for(model.draft, cells=cells, fields=None, regions=(), values={'k': (15.0, 'W/(m*K)'), 'T_w': (300.0, 'K'), 'T_c': (400.0, 'K')}))


def test_the_result_names_the_linear_method_of_each_mesh(monkeypatch):
    from core.spatial import linear
    evidence = lambda r: (r['procedencia']['metodo'], {k: [(row['method'], len(row['reasons'])) for row in rows] for k, rows in r['procedencia']['spatial']['linearSystems'].items()})
    assert evidence(solved_plate()) == ('finite_volume_sparse_lu', {'chosen': [('sparse_lu', 0)], 'check': [('sparse_lu', 0)]})
    # The iteration on the check mesh only, then a failure of it that the direct solution replaces.
    monkeypatch.setattr(linear.Solver, '_choice', lambda self: linear.ITERATIVE if self._matrix.shape[0] > 120 else linear.DIRECT)
    assert evidence(solved_plate()) == ('finite_volume_sparse_lu', {'chosen': [('sparse_lu', 0)], 'check': [('multigrid_krylov', 0)]})

    def fail(matrix):
        raise linear.NotConverged('a reason')
    monkeypatch.setattr(linear, 'Iterative', fail)
    result = solved_plate()
    assert evidence(result) == ('finite_volume_sparse_lu', {'chosen': [('sparse_lu', 0)], 'check': [('sparse_lu', 1)]})
    assert 'a reason' in result['procedencia']['spatial']['linearSystems']['check'][0]['reasons'][0]


def test_the_reader_checks_the_linear_methods_and_opens_older_results():
    result = solved_plate()
    older = copy.deepcopy(result)
    del older['procedencia']['spatial']['linearSystems']
    leer_resultados(older)
    rows = lambda r: r['procedencia']['spatial']['linearSystems']
    for change in (lambda r: r['procedencia'].update(metodo='finite_volume_multigrid_krylov'), lambda r: rows(r).pop('check'), lambda r: rows(r)['check'].clear(), lambda r: rows(r)['chosen'][0].update(method='other'),
                   lambda r: rows(r)['chosen'][0].update(iterations=3), lambda r: rows(r)['check'][0].update(solutions=-1), lambda r: rows(r)['check'][0].update(reasons=['']), lambda r: rows(r)['check'].append(dict(rows(r)['check'][0]))):
        wrong = copy.deepcopy(result)
        change(wrong)
        with pytest.raises(ErrorResultados):
            leer_resultados(wrong)
