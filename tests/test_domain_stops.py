"""A run stopped by a recorded domain limit names its premise and equation; depletion stays depletion (F4 finding RE-1).

Every stop time is compared with an independent solution: the analytic dilution and filling balances, the analytic
two-region conduction, and a DOP853 integration of the brake enthalpy balance that uses no engine expression.

    python -m pytest -q tests/test_domain_stops.py
"""
import copy
import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from core.compilador import NoSoportado  # noqa: E402
from core.compilador.derived import DerivedSystem, resolve_system, source_signature  # noqa: E402
from core.modelo import leer_modelo_comun  # noqa: E402
from core.modelo.equation_workbench import edit  # noqa: E402
from core.resultados import leer_resultados  # noqa: E402
from matter_lowering_inputs import matter_case  # noqa: E402

OUT = ROOT / '.tmp' / 'domain-stops'


def bounded(model, **domain):
    """The model with one more recorded domain on its integrated state."""
    model = copy.deepcopy(model)
    [state] = model['motores']['derivedExecution']['states']
    operation = {'kind': 'declare_domain', 'family': 'matter', 'sources': [state['equationId']], 'symbol': state['quantityId'],
                 'reason': 'Validity range under test', **domain}
    report = edit(model, {'kind': 'append', 'operation': operation})
    model['motores']['equationWorkbench'] = report['definition']
    model['motores']['derivedExecution']['sourceSignature'] = source_signature(model)
    return model, 'operation.' + str(report['definition']['cursor'])


def interval(lower, upper, opened=False):
    return {'domain': 'interval', 'lower': lower, 'upper': upper, 'lowerOpen': opened, 'upperOpen': opened, 'endpointUnit': 'kg/m^3'}


def publish(name, value):
    """Inputs of frontend/verificar_domain_stops.mjs."""
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f'{name}.json').write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')


def run(model, method):
    model['estudio']['metodoSolicitado'] = method
    result = leer_resultados(json.loads(json.dumps(resolve_system(DerivedSystem(model)), allow_nan=False)))
    assert result['estado'] == 'parcial' and len(result['eventos']) == 1
    return result, result['eventos'][0], result['procedencia'].get('stop')


@pytest.fixture(scope='module')
def dilution():
    return matter_case('dilution')


# rho = (6 + 0.3 t)/(2 + rate t): it rises to 4 at rate -0.5 and falls to 2 at rate 0.5.
@pytest.mark.parametrize('method', ['rk45', 'bdf'])
@pytest.mark.parametrize('opened', [False, True])
@pytest.mark.parametrize('rate, limits, side, bound, expected', [(-.5, ('0', '4'), 'upper', 4., 2 / 2.3), (.5, ('2', '9'), 'lower', 2., 2 / .7)])
def test_a_recorded_interval_is_named_at_its_crossing(dilution, method, opened, rate, limits, side, bound, expected):
    model, premise = bounded(dilution, **interval(*limits, opened))
    model['datos']['expansionRate']['declaracion']['texto'] = str(rate)
    result, event, stop = run(model, method)
    assert event['codigo'] == stop['code'] == 'derived_validity'
    assert (stop['equationId'], stop['side'], stop['boundSI'], stop['unit'], stop['strict']) == (premise, side, bound, 'kg/m^3', opened)
    assert abs(event['valor'] - expected) < 2e-7 and stop['time'] == stop['lastValidTime'] == event['valor'] == result['ejes'][0]['valores'][-1]
    message = result['procedencia']['mensaje']
    assert message == event['descripcion'] and message.startswith('Recorded domain limit reached') and message.isascii()
    assert premise in message and stop['condition'] in message and f'{side} bound {bound:.0f} kg/m^3' in message
    publish('limit', result)


@pytest.mark.parametrize('method', ['rk45', 'bdf'])
@pytest.mark.parametrize('case, data, expected', [('dilution', {'flow': -2}, 3.), ('filling', {'volumeFlow': -1, 'flow': -3}, 2.)])
def test_running_out_of_material_is_still_depletion(method, case, data, expected):
    """The mass reaches zero: at 6 - 2 t, and at constant density with the volume at 2 - t."""
    model = matter_case(case)
    for key, value in data.items():
        model['datos'][key]['declaracion']['texto'] = str(value)
    result, event, stop = run(model, method)
    assert event['codigo'] == 'agotamiento' and stop is None
    publish('depletion', result)
    assert abs(event['valor'] - expected) < 2e-7


def test_a_closed_zero_bound_on_a_density_is_depletion(dilution):
    model, _ = bounded(dilution, **interval('0', '4'))
    model['datos']['flow']['declaracion']['texto'] = '-2'
    _, event, stop = run(model, 'rk45')
    assert event['codigo'] == 'agotamiento' and stop is None


def test_an_initial_value_outside_the_domain_is_located(dilution):
    model, premise = bounded(dilution, **interval('0', '2'))
    with pytest.raises(NoSoportado) as caught:
        DerivedSystem(model)
    [row] = caught.value.diagnostics
    assert row['code'] == 'INITIALIZATION_OUT_OF_DOMAIN' and row['equationId'] == premise
    assert premise in row['message'] and str(caught.value) == row['message']


@pytest.mark.parametrize('scaled', [False, True])
def test_a_caloric_range_is_named_in_both_formulations(scaled):
    """Two conducting regions: the cold one warms through its declared upper temperature. The scaled run uses another clock."""
    from derived_execution_inputs import fixture
    model, document, _ = fixture('c')
    reference = document['reference']
    model = copy.deepcopy(model)
    capacities = np.array(reference['mass']) * np.array(reference['specificCapacity'])
    initial = np.array(reference['initialTemperature'])
    equilibrium, rate = capacities @ initial / capacities.sum(), reference['conductance'] * (1 / capacities).sum()
    cold = int(np.argmin(initial))
    limit = (initial[cold] + equilibrium) / 2
    expected = math.log(2) / rate
    model['datos'][model['volumenes'][cold]['termodinamica']['parametros']['TMaxId']]['declaracion'] = {'texto': repr(float(limit)), 'unidad': 'K'}
    if scaled:
        selection, system = model['motores']['derivedExecution'], DerivedSystem(copy.deepcopy(model))
        def datum(key, value, unit):
            model['datos'][key] = {'magnitud': 'scale', 'funcion': 'parametro', 'declaracion': {'texto': str(value), 'unidad': unit},
                                   'origen': {'propietarioId': 'estudio', 'ruta': key}}
            return key
        selection['scaling'] = {selection['timeId']: datum('scale.time', 75, 's')}
        for row in selection['states']:
            unit = system._unit(system._quantity(row['quantityId']))
            selection['scaling'][row['quantityId']] = datum('scale.' + row['quantityId'], 60000 if unit == 'J' else 5, unit)
    result, event, stop = run(model, 'bdf')
    assert event['codigo'] == stop['code'] == 'derived_validity' and stop['side'] == 'upper' and stop['unit'] == 'K'
    assert stop['boundSI'] == pytest.approx(limit) and stop['equationId'] in result['procedencia']['mensaje']
    assert abs(stop['time'] - expected) < 1e-5 * expected and stop['time'] == event['valor']


@pytest.mark.parametrize('method', ['bdf', 'rk45'])
def test_a_stop_inside_a_connected_flowsheet_names_the_instance(method):
    """The brake warms through the end of its fitted range while it turns the motor's shaft."""
    from core.compilador.flowsheet_network import resolve, selection_for
    from flowsheet_work_inputs import BRAKE_DATA, EXPONENTIAL, authored, authored_limited, water_enthalpy, work_flowsheet
    from scipy.integrate import solve_ivp
    data = {**BRAKE_DATA, **EXPONENTIAL}
    h, liquid = water_enthalpy()
    speed, entering = data['omega'] * data['R'], h(data['Tin'], data['Pin'])
    def warming(t, y):   # constant mass and pressure: m cp dT/dt = flow (h_in - h) + shear power
        power = data['mu0'] * math.exp(-data['b'] * (y[0] - data['T0'])) * speed ** 2 / data['delta'] * data['area']
        return [(data['coolantFlow'] * (entering - liquid(y[0])) + power) / (data['mj0'] * liquid.derivative()(y[0]))]
    def limit(t, y): return y[0] - 303.
    limit.terminal = True
    expected = float(solve_ivp(warming, (0, 3000.), [data['Tj0']], method='DOP853', rtol=1e-12, atol=1e-10, events=limit).t_events[0][0])

    model = work_flowsheet(authored()[0], authored_limited())
    model['estudio']['metodoSolicitado'] = method
    for template in model['flowsheet']['templates'].values():
        template['estudio']['metodoSolicitado'] = method
    result = resolve(leer_modelo_comun(model), selection_for(model, 'dynamic'))
    stop, [event] = result['procedencia']['stop'], result['eventos']
    print(method, 'stop %.9f s, reference %.9f s' % (stop['time'], expected), result['procedencia']['mensaje'])
    assert result['estado'] == 'parcial' and event['codigo'] == stop['code'] == 'derived_validity'
    assert (stop['stage'], stop['instanceId'], stop['side'], stop['boundSI'], stop['unit']) == (2, 'B', 'upper', 303., 'K')
    assert abs(stop['time'] - expected) < 1e-4 and stop['lastValidTime'] == event['valor'] == result['ejes'][0]['valores'][-1]
    brake = result['procedencia']['flowsheetCompilation']['stages'][1]['dynamicReport']['equationWorkbench']['equations']
    assert stop['equationId'] in {row['id'] for row in brake}
    assert event['propietarioId'] == result['indexedNetwork']['stages'][1]['ownerId']
    assert event['descripcion'] == result['procedencia']['mensaje'] and event['descripcion'].startswith('Instance B: Recorded domain limit')
    publish('connected', {'selection': selection_for(model, 'dynamic'), 'result': result})
