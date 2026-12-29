"""The distance to each recorded limit in Results, and the limit that rejects a steady calculation (F4 finding RE-2).

References use no engine expression: the analytic dilution balance, the closed-form conduction state of
tests/test_f3_steady_state.py, and a scalar root of the brake enthalpy balance.

    python -m pytest -q tests/test_domain_margins.py
"""
import copy
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
import pytest
from scipy.optimize import brentq, minimize_scalar

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from core.compilador import NoSoportado  # noqa: E402
from core.compilador.derived import DerivedSystem, resolve_system  # noqa: E402
from core.compilador.steady import resolve as resolve_steady  # noqa: E402
from core.solvers.integrador import interior_minima  # noqa: E402
from core.modelo import leer_modelo_comun  # noqa: E402
from core.resultados import ErrorResultados, leer_resultados  # noqa: E402
from matter_lowering_inputs import matter_case  # noqa: E402
from test_domain_stops import bounded, interval  # noqa: E402
from test_f3_steady_state import analytic_reference, thermal_case  # noqa: E402

OUT = ROOT / '.tmp' / 'domain-margins'


def publish(name, value):
    """Inputs of frontend/verificar_domain_margins.mjs."""
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f'{name}.json').write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')


def run(model, method='rk45'):
    model['estudio']['metodoSolicitado'] = method
    return leer_resultados(json.loads(json.dumps(resolve_system(DerivedSystem(model)), allow_nan=False)))


def limits(result, equation, **match):
    return [row for row in result['procedencia']['domainMargins']['rows']
            if row['equationId'] == equation and all(row.get(k) == v for k, v in match.items())]


@pytest.fixture(scope='module')
def dilution():
    return matter_case('dilution')


# rho = (6 + 0.3 t)/(2 + 0.2 t) falls from 3 to 2.5 kg/m3 in 5 s.
@pytest.mark.parametrize('method', ['rk45', 'bdf'])
@pytest.mark.parametrize('unit, upper', [('kg/m^3', '4'), ('g/cm^3', '0.004')])
def test_the_margin_is_the_distance_in_si_and_changes_no_trajectory(dilution, method, unit, upper):
    model, premise = bounded(dilution, **{**interval('0', upper), 'endpointUnit': unit})
    result, plain = run(model, method), run(copy.deepcopy(dilution), method)
    [low], [high] = limits(result, premise, side='lower'), limits(result, premise, side='upper')
    assert (high['boundSI'], high['unit'], high['time'], high['dependsOn']) == (pytest.approx(4, rel=1e-14), 'kg/m^3', 0., 'run')
    assert high['margin'] == pytest.approx(1, rel=1e-12)
    assert low['margin'] == pytest.approx(7.5 / 3, rel=1e-6) and low['time'] == 5.
    assert not limits(plain, premise)
    assert not any('datum_' in row['condition'] + row['quantity'] for row in result['procedencia']['domainMargins']['rows'])
    for field in ('ejes', 'series', 'eventos', 'verificaciones', 'estado'):
        assert json.dumps(result[field]) == json.dumps(plain[field])
    assert [result['procedencia'][k] for k in ('pasos', 'rechazos')] == [plain['procedencia'][k] for k in ('pasos', 'rechazos')]
    publish('dynamic', result)


@pytest.mark.parametrize('method', ['rk45', 'bdf'])
def test_a_stopped_run_ends_with_no_margin(dilution, method):
    model, premise = bounded(dilution, **interval('0', '4'))
    model['datos']['expansionRate']['declaracion']['texto'] = '-0.5'
    result = run(model, method)
    [row] = limits(result, premise, side='upper')
    assert row['margin'] < 1e-6 and row['time'] == result['procedencia']['stop']['time']
    publish('stopped', result)


# --- a limit passed and left again within one accepted step -----------------------------------------------------------
def excursion(dilution, upper):
    """V = 2 - 0.4 t + 0.1 t2, so rho = (6 + 0.3 t)/V rises to 4.1588 kg/m3 at 2.36 s and falls again."""
    from core.compilador.derived import source_signature
    from core.mathematics.dimensions import catalog
    from core.modelo.equation_workbench import build, edit
    model = copy.deepcopy(dilution)
    history = model['motores']['equationWorkbench']
    position = next(n for n, op in enumerate(history['operations'], 1) if op.get('reason') == 'Prescribed expanding control volume')
    report = edit(model, {'kind': 'append', 'operation': {'family': 'matter', 'kind': 'declare_symbol', 'name': 'curve', 'unit': 'm3/s^2'}})
    # The new coefficient must precede the volume law: the later operations are typed again after it.
    kept, later = history['operations'][:position-1], history['operations'][position-1:]
    declared = {k: v for k, v in report['definition']['operations'][-1].items() if k != 'sourceSignatures'}
    model['motores']['equationWorkbench'] = {**history, 'operations': kept, 'cursor': len(kept)}
    def append(operation):
        model['motores']['equationWorkbench'] = edit(model, {'kind': 'append', 'operation': operation})['definition']
    append(declared)
    graph = build(model)
    t = next(key for key, q in {**catalog(graph.graph, graph.units), **graph.introduced}.items() if str(q) == 't')
    def shifted(value):
        return json.loads(re.sub(r'operation\.(\d+)', lambda m: 'operation.' + str(int(m[1]) + (int(m[1]) >= position)), json.dumps(value)))
    for index, operation in enumerate(later):
        operation = shifted({k: v for k, v in operation.items() if k != 'sourceSignatures'})
        append({**operation, 'right': operation['right'] + f'+curve*{t}^2'} if index == 0 else operation)
    model['motores']['derivedExecution'] = shifted(model['motores']['derivedExecution'])
    model['datos']['curve'] = {'magnitud': 'curve', 'funcion': 'parametro', 'declaracion': {'texto': '0.1', 'unidad': 'm3/s^2'},
                               'origen': {'propietarioId': 'estudio', 'ruta': 'curve'}}
    model['datos']['expansionRate']['declaracion']['texto'] = '-0.4'
    model['motores']['derivedExecution']['parameters']['curve'] = 'curve'
    model['motores']['derivedExecution']['sourceSignature'] = source_signature(model)
    model, premise = bounded(model, **interval('0', repr(upper)))
    model['estudio'].update(rtol=1e-9, atol={'cantidad': 1e-11})
    return model, premise


def density(t):
    return (6 + .3*t)/(2 - .4*t + .1*t*t)


PEAK = minimize_scalar(lambda t: -density(t), bounds=(1.5, 3.5), method='bounded', options={'xatol': 1e-10}).x


@pytest.mark.parametrize('method', ['rk45', 'bdf'])
def test_a_limit_passed_between_two_accepted_points_stops_the_run(dilution, method):
    """Outside the limit from 2.348 to 2.373 s: RK45 stepped over it and published `resuelto` with a positive margin."""
    upper = density(PEAK)*(1 - 1e-5)
    model, premise = excursion(dilution, upper)
    result = run(model, method)
    stop = result['procedencia']['stop']
    assert result['estado'] == 'parcial' and (stop['equationId'], stop['side']) == (premise, 'upper')
    assert stop['time'] == pytest.approx(brentq(lambda t: density(t) - upper, 1., PEAK), abs=1e-3)
    assert limits(result, premise, side='upper')[0]['margin'] < 1e-7


@pytest.mark.parametrize('method', ['rk45', 'bdf'])
def test_the_margin_is_read_inside_the_steps(dilution, method):
    """The published samples pass the peak at up to 1.5e-4 kg/m3; the limit lies 4e-5 kg/m3 above it."""
    upper = density(PEAK)*(1 + 1e-5)
    model, premise = excursion(dilution, upper)
    result = run(model, method)
    [row] = limits(result, premise, side='upper')
    assert result['estado'] == 'resuelto'
    assert row['margin'] == pytest.approx(upper - density(PEAK), abs=2e-7) and row['time'] == pytest.approx(PEAK, abs=.01)
    assert 'may be stopped there; a smaller tolerance decides' in result['procedencia']['domainMargins']['scope']
    assert 'cannot be excluded' in result['procedencia']['domainMargins']['scope']
    publish('inside', result)


@pytest.mark.parametrize('method', ['rk45', 'bdf'])
def test_reading_inside_the_steps_leaves_a_package_run_unchanged(method, monkeypatch):
    """F4 finding G-4: those readings moved the starting state of the package, and the series in their last digits."""
    from core.compilador.derived import DerivedSystem, resolve_system
    from demo01_flash import frozen_model
    def solved():
        model = frozen_model()
        model['estudio']['metodoSolicitado'] = method
        system = DerivedSystem(model)
        assert method != 'bdf' or system.closures[0].seed is not None
        result = resolve_system(system)
        return json.dumps([result['ejes'], result['series'], result['eventos']])
    read = solved()
    monkeypatch.setattr(DerivedSystem, 'interior_margins', [])
    assert read == solved()


@pytest.fixture(scope='module')
def thermal():
    return thermal_case()


def widen(model, name, upper):
    """Move a declared solver bound beyond the recorded 370 K, so that only the recorded limit can reject."""
    model = copy.deepcopy(model)
    for key, value in model['datos'].items():
        if key.endswith('.upperDataId') and value['declaracion'] == {'texto': '370', 'unidad': 'K'}:
            value['declaracion']['texto'] = upper
        if key.endswith('.upperDataId') and value['declaracion']['unidad'] in ('J', 'W'):
            value['declaracion']['texto'] = '1000000'
    model['datos'][name]['declaracion']['texto'] = str(model['datos'][name]['declaracion']['texto'])
    return model


def test_a_steady_root_lists_its_margins(thermal):
    result = leer_resultados(json.loads(json.dumps(resolve_steady(copy.deepcopy(thermal)), allow_nan=False)))
    expected = analytic_reference(thermal)
    rows = [row for row in result['procedencia']['domainMargins']['rows'] if row['unit'] == 'K' and row['side'] == 'upper']
    margins = sorted(row['margin'] for row in rows)
    references = sorted(370 - expected[f'T__{owner}(t)'] for owner in ('region_one', 'region_two'))
    assert sorted(set(round(m, 6) for m in margins)) == pytest.approx(references, abs=1e-5)
    assert all('time' not in row and row['boundSI'] == 370 for row in rows)
    assert {row['dependsOn'] for row in result['procedencia']['domainMargins']['rows']} == {'run', 'data'}
    # A unit is not a limited quantity (review finding F-4).
    assert not any(row['quantity'].replace(' ', '') in (r'\mathrm{K}', '1') for row in result['procedencia']['domainMargins']['rows'])
    publish('steady', result)


def test_a_steady_rejection_names_the_recorded_limit(thermal):
    model = widen(thermal, 'steady.heatInput', '900')
    model['datos']['steady.reservoirTemperature']['declaracion']['texto'] = '365'
    assert max(analytic_reference(model)[f'T__{owner}(t)'] for owner in ('region_one', 'region_two')) > 370
    with pytest.raises(NoSoportado) as caught:
        resolve_steady(model)
    [row] = caught.value.diagnostics
    premise = row['premise']
    assert row['code'] == 'nonlinear_domain' and row['equationId'] == premise['equationId']
    assert (premise['side'], premise['boundSI'], premise['unit']) == ('upper', 370., 'K') and premise['valueSI'] > 370
    assert str(caught.value) == row['message'] and 'Recorded domain limit violated' in row['message'] and premise['equationId'] in row['message']


def test_a_seed_outside_its_solver_bounds_names_the_unknown(thermal):
    model = copy.deepcopy(thermal)
    key = next(k for k, v in model['datos'].items() if k.endswith('.seedDataId') and v['declaracion'] == {'texto': '335', 'unidad': 'K'})
    model['datos'][key]['declaracion']['texto'] = '280'
    with pytest.raises(NoSoportado) as caught:
        resolve_steady(model)
    [row] = caught.value.diagnostics
    assert row['code'] == 'nonlinear_invalid_seed' and len(row['quantityIds']) == 1
    assert 'T__region_one(t) = 280 is outside its solver bounds [290, 370] K' in row['message']


# --- connected equipment -------------------------------------------------------------------------------------------
@pytest.fixture(scope='module')
def brakes():
    from flowsheet_work_inputs import BRAKE_DATA, EXPONENTIAL, authored, authored_exponential, authored_limited, water_enthalpy, work_flowsheet
    data = {**BRAKE_DATA, **EXPONENTIAL}
    h, liquid = water_enthalpy()
    speed, entering = data['omega'] * data['R'], h(data['Tin'], data['Pin'])
    def imbalance(temperature):
        power = data['mu0'] * math.exp(-data['b'] * (temperature - data['T0'])) * speed ** 2 / data['delta'] * data['area']
        return data['coolantFlow'] * (entering - liquid(temperature)) + power
    return {'wide': work_flowsheet(authored()[0], authored_exponential()), 'limited': work_flowsheet(authored()[0], authored_limited()),
            'temperature': brentq(imbalance, 295., 370., xtol=1e-12)}


def solve(model, mode):
    from core.compilador.flowsheet_network import resolve, selection_for
    model = leer_modelo_comun(copy.deepcopy(model))
    return resolve(model, selection_for(model, mode)), selection_for(model, mode)


@pytest.mark.parametrize('mode', ['steady', 'dynamic'])
def test_every_margin_of_a_flowsheet_names_its_instance(brakes, mode):
    result, selection = solve(brakes['wide'], mode)
    margins = result['procedencia']['domainMargins']
    [upper] = [row for row in margins['rows'] if row['instanceId'] == 'B' and row.get('boundSI') == 373.]
    assert upper['margin'] == pytest.approx(373 - brakes['temperature'], abs=1e-4 if mode == 'steady' else .02)
    assert {(row['stage'], row['instanceId']) for row in margins['rows']} == {(1, 'M'), (2, 'B')}
    assert margins['notEnforced'] and all(row['instanceId'] in ('M', 'B') for row in margins['notEnforced'])
    publish('flowsheet-' + mode, {'selection': selection, 'result': result})


def test_a_steady_flowsheet_rejection_names_its_instance(brakes):
    """The steady temperature lies above the recorded 303 K. The route answered HTTP 500 before 28 December 2026."""
    from fastapi.testclient import TestClient
    from backend.main import app
    from core.compilador.flowsheet_network import selection_for
    assert brakes['temperature'] > 303
    model = leer_modelo_comun(copy.deepcopy(brakes['limited']))
    response = TestClient(app).post('/modelo/resolver', json={'modelo': model, 'flowsheetExecution': selection_for(model, 'steady')})
    assert response.status_code == 422
    detail = response.json()['detail']
    [row] = detail['diagnostics']
    premise = row['premise']
    assert row['code'] == 'nonlinear_domain' and row['path'] == 'flowsheet' and row['equationId'] == premise['equationId']
    assert (premise['instanceId'], premise['stage'], premise['side'], premise['boundSI'], premise['unit']) == ('B', 2, 'upper', 303., 'K')
    assert premise['valueSI'] > 303 and detail['message'] == row['message']
    assert 'Instance B: Recorded domain limit violated' in row['message'] and premise['equationId'] in row['message']
    publish('rejection', detail)


def test_the_reader_rejects_altered_margins(dilution):
    model, _ = bounded(dilution, **interval('0', '4'))
    result = run(model)
    def altered(change):
        value = copy.deepcopy(result)
        change(value['procedencia']['domainMargins'])
        return value
    for change in (lambda d: d.update(version=2), lambda d: d.pop('scope'), lambda d: d['rows'][0].update(margin=-1.),
                   lambda d: d['rows'][0].update(extra=1), lambda d: d['rows'][0].update(time=1e9), lambda d: d['rows'][0].pop('time'),
                   lambda d: d['rows'][0].update(stage=1), lambda d: d['rows'][0].update(side='left'),
                   lambda d: d['notEnforced'].append({'equationId': 'a', 'condition': 'b', 'reason': 'other'})):
        with pytest.raises(ErrorResultados):
            leer_resultados(altered(change))


@pytest.mark.parametrize('narrow', [.1, .01, 1e-3, 1e-5])
def test_a_magnitude_that_passes_zero_between_readings_is_seen(narrow):
    """|q| >= bound with q through zero inside one step: the margin is a narrow V, not a parabola."""
    from types import SimpleNamespace
    rng = np.random.default_rng(5)
    for zero, bend in zip(rng.uniform(.02, .98, 200), rng.uniform(-.4, .4, 200)):
        q = lambda t: (t - zero)*(1 + bend*(t - .5))
        system = SimpleNamespace(interior_margins=(0,), dominio=lambda t, y: [abs(q(t)) - narrow])
        value, t = interior_minima(system, (0., 1., lambda t: [0.]))[0]
        assert value < 0, (zero, bend, value, t)


def test_a_smooth_margin_needs_few_more_readings():
    from types import SimpleNamespace
    reads = []
    system = SimpleNamespace(interior_margins=(0,), dominio=lambda t, y: reads.append(t) or [(t - .4)**2 + (t - .4)**4 + .1])
    value, _ = interior_minima(system, (0., 1., lambda t: [0.]))[0]
    assert value == pytest.approx(.1, abs=1e-4) and len(reads) <= 14


def test_a_laminar_path_does_not_run_through_rest():
    """The recorded range 1 <= Re <= 2100 excludes the reversal of the flow; the run used to end as solved."""
    from provider_network_inputs import LAMINAR, author, select
    from core.compilador import resolver
    session, out = author('inertial', LAMINAR)
    for rtol in (1e-9, 1e-4, 1e-3):
        model = select(session, out, 'inertial', {**LAMINAR, 'dischargePressure': 110325., 'tf': 20.})
        model['estudio']['rtol'] = rtol
        model['estudio']['atol']['cantidad'] = 1e-3*rtol
        result = resolver(model)
        flow = next(s['valores'] for s in result['series'] if s['nombre'] == 'q__in__1(t)')
        assert result['estado'] == 'parcial' and flow[-1] > 0 and 'operation.' in result['procedencia']['mensaje']
