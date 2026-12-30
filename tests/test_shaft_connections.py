"""Shaft connections between flowsheet instances (F6): one shared speed per rigid shaft, one torque per end.

Three comparisons: against the same system in one document, against an independent DOP853 integration and torque
balance (shaft_connection_inputs.pump_reference, rotor_dynamics reference), and an energy balance over all the instances.

    python -m pytest -q tests/test_shaft_connections.py
Writes .tmp/shaft_connections/{accepted,rejections,*-result}.json for frontend/verificar_flowsheet_shaft.mjs.
"""
import copy
import json
import sys
from pathlib import Path

import numpy as np
import pytest
import sympy as sp

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from core.compilador.derived import DerivedSystem, resolve_system, source_signature  # noqa: E402
from core.compilador.derived_graph import LoweringError  # noqa: E402
from core.compilador.flowsheet_network import FlowsheetDerivedSystem, read_compilation, resolve, selection_for  # noqa: E402
from core.modelo import leer_modelo_comun  # noqa: E402
from core.modelo.equation_workbench import build  # noqa: E402
from core.modelo.flowsheet import FlowsheetError, digest  # noqa: E402
from derived_closure_inputs import _datum  # noqa: E402
from flowsheet_work_inputs import BRAKE, water_enthalpy  # noqa: E402
from rotor_dynamics_inputs import FILM, ROTOR, ROTOR_DATA  # noqa: E402
from shaft_connection_inputs import CACHE as OUT, PUMP, PUMP_DATA, authored, brake_flowsheet, joined, pump_flowsheet, pump_reference, shell  # noqa: E402


def write(name, value):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps(value), encoding='utf-8')


def solve(model, mode, name=None):
    model = leer_modelo_comun(model)
    selection = selection_for(model, mode)
    result = resolve(model, selection)
    assert result['estado'] == 'resuelto', result['procedencia'].get('mensaje')
    if name:
        write(name, {'result': result, 'selection': selection, 'model': model})
    return result


class Series:
    """Series of a flowsheet result by instance stage and quantity name, or of a single document by quantity name."""

    def __init__(self, result):
        self.rows, self.result = result['series'], result
        self.t = np.array(result['ejes'][0]['valores'], dtype=float) if result['ejes'] else None

    def __call__(self, name, stage=None, suffix=None):
        found = [r for r in self.rows if (stage is None or f'.stage.{stage}.' in r['id'])
                 and (r['id'].endswith(suffix) if suffix else r['nombre'].startswith(name))]
        [row] = found
        return np.atleast_1d(np.array(row['valores'], dtype=float))


def integral(t, power):
    from scipy.interpolate import CubicSpline
    return CubicSpline(t, power).antiderivative()(t)


def notices(report):
    return {(n['ownerId'], n['torque']): n['share'] for n in report['derivedExecution'].get('contactPowers', [])}


def sign(model):
    """Pin the input signatures and the selection again after a change, so only the physics can refuse the model."""
    operations = model['motores']['equationWorkbench']['operations']
    for operation in operations:
        operation.pop('sourceSignatures', None)
    for operation, receipt in zip(operations, build(leer_modelo_comun(copy.deepcopy(model))).receipts):
        if receipt.calculated_input_signatures:
            operation['sourceSignatures'] = dict(receipt.calculated_input_signatures)
    model['motores']['derivedExecution']['sourceSignature'] = source_signature(model, build(model))
    return model


def changed(model, reason, change):
    model = copy.deepcopy(model)
    [row] = [o for o in model['motores']['equationWorkbench']['operations'] if o['kind'] == 'declare_relation' and o['reason'].startswith(reason)]
    row['right'] = change(row['right'])
    return sign(model)


def with_template(model, name, template):
    model['flowsheet']['templates'][name] = template
    return model


# ---------------------------------------------------------------- admission

def test_shaft_rejections_are_located_and_shared_with_the_client():
    from flowsheet_work_inputs import authored as f4_documents
    base, brake = pump_flowsheet(), brake_flowsheet()
    for value in (base, brake):
        leer_modelo_comun(copy.deepcopy(value))
    power_brake = f4_documents()[1]
    at = 'flowsheet.connections.shaft'
    connection = lambda m: m['flowsheet']['connections'][0]
    instance = lambda m, i, key, unit: m['flowsheet']['instances'][i]['data'].update({key: {'texto': '9.0', 'unidad': unit}})
    port_of = lambda m, name: m['flowsheet']['templates'][name]['template']['ports'][-1]
    drive, pump = authored('drive'), authored('pump')

    def pair(first, second):
        ends = {'one': first, 'two': second}
        exposed = [(i, p['id']) for i, t in (('M', first), ('P', second)) for p in t['template']['ports'] if p['kind'] == 'material']
        return shell(ends, [('M', 'one'), ('P', 'two')], [joined('shaft', ('M', 'shaft'), ('P', 'shaft'))], exposed)

    def two_rotors_on_one_speed():
        # The brake turns at one received speed; its two ports are joined to two rotors.
        rotor = authored('rotor')
        connections = [joined('working', ('R', 'working'), ('B', 'working')), joined('journal', ('S', 'journal'), ('B', 'journal'))]
        return shell({'rotor': rotor, 'brake': authored('brake')}, [('R', 'rotor'), ('S', 'rotor'), ('B', 'brake')], connections,
                     [('R', 'coupling'), ('R', 'journal'), ('S', 'coupling'), ('S', 'working'), ('B', 'supply'), ('B', 'return')])

    def open_port():
        value = copy.deepcopy(brake)
        value['flowsheet']['connections'] = [c for c in value['flowsheet']['connections'] if c['id'] != 'journal']
        value['flowsheet']['exposures'] = [{'id': 'journal-b', 'instance': 'B', 'port': 'journal'}, *value['flowsheet']['exposures'], {'id': 'journal-r', 'instance': 'R', 'port': 'journal'}]
        return value

    def edited(edit):
        value = copy.deepcopy(base)
        edit(value)
        return value

    def without_law(m):     # no recorded operation gives the boundary shear-work rate of the pump
        [row] = [o for o in m['flowsheet']['templates']['pump']['motores']['equationWorkbench']['operations'] if o['kind'] == 'declare_relation' and o['reason'].startswith('Traction')]
        row['left'] = 'x0000000000'
    second_drive, second_pump = dict(copy.deepcopy(drive), id='second-drive'), dict(copy.deepcopy(pump), id='second-pump')
    coupling, template = 'flowsheet_work_coupling_invalid', 'flowsheet_template_invalid'
    cases = [
        ('missing law', edited(without_law), 'flowsheet_shaft_law_missing', at + '.to.port'),
        ('two rotors', pair(drive, second_drive), 'flowsheet_shaft_two_rotors', at),
        ('no rotor', pair(pump, second_pump), 'flowsheet_shaft_no_rotor', at),
        ('two rotors on one received speed', two_rotors_on_one_speed(), 'flowsheet_shaft_two_rotors', 'flowsheet.connections.journal'),
        ('open port on a connected speed', open_port(), 'flowsheet_shaft_open_port', 'flowsheet.exposures[0].port'),
        ('prescribed speed on the connected port', edited(lambda m: instance(m, 1, 'shaft.speed', '1/s')), coupling, at + '.to.port'),
        ('prescribed torque on the connected port', edited(lambda m: instance(m, 0, 'rotor.fluid_torque', 'N*m')), coupling, at + '.from.port'),
        ('law at the rotor', edited(lambda m: connection(m)['work'].update(law='from')), coupling, at + '.work.law'),
        ('law endpoint', edited(lambda m: connection(m)['work'].update(law='both')), coupling, at + '.work.law'),
        ('power declared as well', edited(lambda m: connection(m)['work'].update(prescribedPower='shaft.speed')), 'flowsheet_invalid', at + '.work'),
        ('missing coupling', edited(lambda m: connection(m).pop('work')), 'flowsheet_unsupported_connection', at),
        ('speed datum in another unit', edited(lambda m: port_of(m, 'pump')['shaft'].update(speed='pump.friction')), template, 'flowsheet.templates.pump.template.ports[2].shaft.speed'),
        ('torque datum in another unit', edited(lambda m: port_of(m, 'drive')['shaft'].update(torque='rotor.inertia')), template, 'flowsheet.templates.drive.template.ports[0].shaft.torque'),
        ('unknown datum', edited(lambda m: port_of(m, 'pump')['shaft'].update(speed='constructor')), template, 'flowsheet.templates.pump.template.ports[2].shaft.speed'),
        ('torque unit of the port', edited(lambda m: port_of(m, 'pump')['variables']['torque'].update(unitSI='W')), template, 'flowsheet.templates.pump.template.ports[2].variables.torque'),
        ('power as a third variable', edited(lambda m: port_of(m, 'pump')['variables'].update(power={'unitSI': 'W'})), template, 'flowsheet.templates.pump.template.ports[2].variables'),
        ('unknown contact torque', edited(lambda m: port_of(m, 'drive')['boundary'].update(id='body_torque')), template, 'flowsheet.templates.drive.template.ports[0].boundary'),
        ('shaft on a material port', edited(lambda m: m['flowsheet']['templates']['pump']['template']['ports'][0].update(shaft={'speed': 'shaft.speed'})), template,
         'flowsheet.templates.pump.template.ports[0].shaft')]
    # A shaft port and a power port exchange different variables.
    mixed = pair(drive, dict(copy.deepcopy(power_brake), id='power-brake'))
    cases.append(('shaft to power port', mixed, 'flowsheet_port_kind', at))
    rows = []
    for name, value, code, path in cases:
        with pytest.raises(FlowsheetError) as caught:
            leer_modelo_comun(copy.deepcopy(value))
        assert (caught.value.code, caught.value.ruta) == (code, path), (name, caught.value.diagnostics)
        rows.append({'name': name, 'model': value, 'code': code, 'path': path})
    write('rejections.json', rows)
    write('accepted.json', [base, brake, pump_flowsheet(True), brake_flowsheet(True)])


# ---------------------------------------------------------------- assembly proof

@pytest.fixture(scope='module')
def pump_system():
    return FlowsheetDerivedSystem(leer_modelo_comun(pump_flowsheet()))


def test_equal_speed_opposite_torque_and_power_in_either_orientation(pump_system):
    turned = FlowsheetDerivedSystem(leer_modelo_comun(pump_flowsheet(True)))
    y = np.array(pump_system.initial(), dtype=float)
    assert np.array_equal(pump_system.rhs(0., y), turned.rhs(0., y))
    [(_, w, torque, power)], [(_, w2, torque2, power2)] = pump_system.shaft_states, turned.shaft_states
    assert w == w2 and w in pump_system.variables and sp.expand(torque + torque2) == 0 and sp.expand(power + power2) == 0
    d = PUMP_DATA
    assert float(torque.subs(w, 50.)) == pytest.approx(d['displacement'] * (d['Pj'] - d['Pin']) + d['friction'] * 50., rel=1e-12)
    assert sp.expand(power - w * torque) == 0
    [row] = pump_system.shaft_couplings
    assert (row['rotor']['instanceId'], row['law']['instanceId'], row['identity']) == ('M', 'P', 'equal_speed_opposite_torque')
    assert pump_system.work_couplings == []


def test_the_connected_proof_replaces_the_notice_of_a_single_instance(pump_system):
    """Alone, the drive publishes that its load power reaches no volume; connected, only the bearing heat leaves."""
    assert notices(DerivedSystem(authored('drive')).report) == {(ROTOR, 'fluid_torque'): 1., (ROTOR, 'bearing_torque'): 1.}
    [(owner, torque)] = notices(pump_system.stages[0].report)
    assert torque == 'bearing_torque'
    brake = FlowsheetDerivedSystem(leer_modelo_comun(brake_flowsheet()))
    assert all(not notices(stage.report) for stage in brake.stages)


BEARING_HEAT = 'Immersed bearing'


@pytest.mark.parametrize('factor', ['2', '-1'], ids=['counted-twice', 'reversed'])
def test_a_power_that_only_the_connection_reveals_is_refused(factor):
    """The brake instance alone is consistent with any heat; connected, the friction power of the rotor must arrive once."""
    template = changed(authored('brake'), BEARING_HEAT, lambda right: f'{factor}*({right})')
    DerivedSystem(copy.deepcopy(template))
    with pytest.raises(LoweringError) as caught:
        FlowsheetDerivedSystem(leer_modelo_comun(with_template(brake_flowsheet(), 'brake', template)))
    assert caught.value.diagnostics[0]['code'] == 'rotor_interface_power', caught.value


def test_a_power_partly_lost_on_the_way_is_published():
    template = changed(authored('brake'), BEARING_HEAT, lambda right: f'({right})/2')
    system = FlowsheetDerivedSystem(leer_modelo_comun(with_template(brake_flowsheet(), 'brake', template)))
    [((_, torque), share)] = notices(system.stages[1].report).items()
    assert torque == 'bearing_torque' and share == pytest.approx(.5)


def test_a_prescribed_power_is_not_a_torque_law():
    """The F4 motor takes its shaft power as a datum. A speed added to its port acts in no equation, so there is no torque."""
    from flowsheet_work_inputs import authored as f4_documents
    motor = copy.deepcopy(f4_documents()[0])
    speed = _datum(motor, 'shaft.speed', 50., '1/s')
    [port] = [p for p in motor['template']['ports'] if p['kind'] == 'work']
    port.update(shaft={'speed': speed}, variables={'speed': {'unitSI': '1/s'}, 'torque': {'unitSI': 'N*m'}})
    value = with_template(pump_flowsheet(), 'pump', sign(motor))
    with pytest.raises(LoweringError) as caught:
        FlowsheetDerivedSystem(leer_modelo_comun(value))
    assert (caught.value.diagnostics[0]['code'], caught.value.diagnostics[0]['path']) == ('index_network_shared_boundary_datum', 'flowsheet.connections.shaft.to')
    assert 'bound to none' in str(caught.value)


def test_a_power_that_does_not_vanish_at_rest_is_not_the_work_of_a_shaft():
    template = changed(authored('pump'), 'Traction', lambda right: '{0}*{0}/pumpFriction'.format(right.split('*')[0]))
    with pytest.raises(LoweringError) as caught:
        FlowsheetDerivedSystem(leer_modelo_comun(with_template(pump_flowsheet(), 'pump', template)))
    assert caught.value.diagnostics[0]['code'] == 'index_network_shaft_power_law', caught.value


def quantity(model, name):
    from core.mathematics.dimensions import catalog
    replayed = build(leer_modelo_comun(copy.deepcopy(model)))
    return next(key for key, q in {**catalog(replayed.graph, replayed.units), **replayed.introduced}.items() if str(q) == name)


def flow_work(model, side='In'):
    """The hydraulic power of the pump written with a stream flow: q (P - Pin) v / M = D w (P - Pin)."""
    q, p, v, m = (quantity(model, name) for name in (f'q__coolant{side}__1(t)', f'P__{PUMP}(t)', f'phase_v__{PUMP}__L(t)', f'phase_M__{PUMP}__L(t)'))
    return f'{q}*({p}-supplyPressure)*{v}/{m}'


WATER_TRACTION = 'Traction continuity and no slip on the moving surface; the fixed walls do no work; positive into the water'


@pytest.mark.parametrize('mode', ['dynamic', 'steady'])
@pytest.mark.parametrize('side, factor', [('In', '1'), ('In', '-3'), ('Out', '1'), ('Out', '-1')])
def test_a_shaft_power_written_with_the_pump_flow_is_refused(side, factor, mode):
    """Review finding F-1: only the transport q h keeps its flow unresolved; a power written with q is D w (P - Pin)."""
    from core.modelo.steady_transform import steady_transform
    model = authored('single_pump')
    wrong = changed(model, WATER_TRACTION, lambda right: f'{right}+{factor}*{flow_work(model, side)}')
    with pytest.raises(LoweringError) as caught:
        DerivedSystem(wrong) if mode == 'dynamic' else steady_transform(wrong)
    assert caught.value.diagnostics[0]['code'] == 'rotor_interface_power', caught.value


def test_the_right_shaft_power_may_be_written_with_the_pump_flow(pump_system):
    model = authored('single_pump')
    right = lambda m, speed: lambda _: f'{flow_work(m)}+pumpFriction*{quantity(m, speed)}^2'
    same = DerivedSystem(changed(model, WATER_TRACTION, right(model, f'omega__{ROTOR}(t)')))
    assert notices(same.report) == notices(DerivedSystem(model).report)
    pump = authored('pump')
    connected = FlowsheetDerivedSystem(leer_modelo_comun(with_template(pump_flowsheet(), 'pump', changed(pump, 'Traction', right(pump, 'shaftSpeed(t)')))))
    assert sp.simplify(connected.shaft_states[0][2] - pump_system.shaft_states[0][2]) == 0
    assert [n['factor'] for n in connected.stages[1].report['derivedExecution']['shaftTorques']] == [1]
    # An extra power is an extra load of the rotor, so the two instances agree; the recorded torque does not, and the notice says so.
    extra = changed(pump, 'Traction', lambda r: f'{r}+{flow_work(pump)}')
    [notice] = FlowsheetDerivedSystem(leer_modelo_comun(with_template(pump_flowsheet(), 'pump', extra))).stages[1].report['derivedExecution']['shaftTorques']
    assert notice['factor'] is None and 'not a multiple of a recorded torque' in notice['message']


@pytest.mark.parametrize('factor', ['2', '-2', '(1/2)'])
def test_a_shaft_torque_that_is_a_multiple_of_the_recorded_torque_is_refused(factor):
    template = changed(authored('pump'), 'Traction', lambda right: f'{factor}*({right})')
    DerivedSystem(copy.deepcopy(template))
    with pytest.raises(LoweringError) as caught:
        FlowsheetDerivedSystem(leer_modelo_comun(with_template(pump_flowsheet(), 'pump', template)))
    assert (caught.value.diagnostics[0]['code'], caught.value.diagnostics[0]['path']) == ('index_network_shaft_torque_factor', 'flowsheet.connections.shaft.to')
    assert 'pumpTorque' in str(caught.value)


def test_the_sign_of_each_shaft_torque_is_published(pump_system):
    signs = lambda system: [[(n['torque'], n['factor']) for n in s.report['derivedExecution'].get('shaftTorques', [])] for s in system.stages]
    assert signs(pump_system) == [[], [('pumpTorque(t)', 1)]]
    assert signs(FlowsheetDerivedSystem(leer_modelo_comun(brake_flowsheet()))) == [[('motorTorque(t)', -1)], [], [('brakeTorque(t)', 1), ('bearingTorque(t)', 1)]]
    template = changed(authored('pump'), 'Traction', lambda right: f'-({right})')
    reversed_pump = FlowsheetDerivedSystem(leer_modelo_comun(with_template(pump_flowsheet(), 'pump', template)))
    assert signs(reversed_pump) == [[], [('pumpTorque(t)', -1)]]


@pytest.mark.parametrize('name', ['mechanical', 'rigid'])
def test_a_volume_may_carry_the_name_of_a_row(name, monkeypatch):
    """Review finding F-4: only the owner of a row is renamed, not a row name such as `mechanical.power`."""
    import shaft_connection_inputs as inputs
    monkeypatch.setattr(inputs, 'FILM', name)
    system = FlowsheetDerivedSystem(leer_modelo_comun(with_template(pump_flowsheet(), 'drive', inputs.author_drive())))
    assert len(system.shaft_states) == 1


# ---------------------------------------------------------------- motor and pump

@pytest.fixture(scope='module')
def pump_run():
    return Series(solve(pump_flowsheet(), 'dynamic', 'dynamic-result.json'))


def test_dynamic_motor_and_pump_match_one_document_and_the_independent_integration(pump_run):
    result = resolve_system(DerivedSystem(authored('single_pump')))
    assert result['estado'] == 'resuelto'
    single = Series(result)
    (w, T, _, _), _, _ = pump_reference(pump_run.t)
    speed, water = pump_run('omega__', 1), pump_run('T__', 2)
    against = lambda a, b: (np.max(np.abs(speed - a)), np.max(np.abs(water - b)))
    document, reference = against(single('omega__' + ROTOR), single('T__' + PUMP)), against(w, T)
    print('\nmotor-pump: one document |dw| %.2g 1/s |dT| %.2g K; DOP853 |dw| %.2g 1/s |dT| %.2g K; end %.6f 1/s %.6f K' % (*document, *reference, speed[-1], water[-1]))
    for errors in (document, reference):
        assert errors[0] < 1e-6 and errors[1] < 2e-6
    assert speed[-1] - speed[0] > 50 and water[-1] - water[0] > .15
    assert np.max(np.abs(pump_run('q__', 2) - w * pump_reference(pump_run.t[:2])[2] * PUMP_DATA['displacement'])) < 1e-9


def test_energy_closes_over_the_two_instances_and_the_shaft_power_appears_once(pump_run):
    r, d = pump_run, PUMP_DATA
    w = r('omega__', 1)
    stored = r('E__', 1) + r('H__', 2)
    enter, leave = (r('q__', 2) * r(None, 2, f'port.p-{side}.enthalpy') for side in ('supply', 'return'))
    motor, bearing = integral(r.t, r('motor_torque__', 1) * w), integral(r.t, d['bearing'] * w * w)
    supplied = motor - bearing + integral(r.t, enter - leave)
    drift = np.max(np.abs(stored - stored[0] - supplied))
    shaft = integral(r.t, r(None, 2, 'shaft.shaft.power'))[-1]
    print('\nenergy: motor %.3f J, shaft %.3f J, |stored - supplied| %.2g J' % (motor[-1], shaft, drift))
    assert motor[-1] > 1000 and shaft > 900 and drift < 1e-6 * motor[-1]
    ends = {role: [r(None, j, 'shaft.shaft.' + role) for j in (1, 2)] for role in ('speed', 'torque', 'power')}
    assert np.array_equal(*ends['speed']) and np.max(np.abs(sum(ends['torque']))) < 1e-15 and np.max(np.abs(sum(ends['power']))) < 1e-12
    assert np.allclose(ends['power'][1], ends['speed'][1] * ends['torque'][1], rtol=1e-14)


def test_steady_motor_and_pump_match_one_document_and_the_torque_balance():
    from core.modelo.steady_transform import steady_transform
    r = Series(solve(pump_flowsheet(), 'steady', 'steady-result.json'))
    _, (w, T), _ = pump_reference(np.array([0., 1.]))
    speed, water = r('omega__', 1)[0], r('T__', 2)[0]
    model, system = steady_transform(authored('single_pump'))
    assert 'bearing torque' in system.flow_notices and 'fluid torque' not in system.flow_notices
    single = Series(system.solve())
    one = single('omega__' + ROTOR)[0], single('T__' + PUMP)[0]
    print('\nsteady: balance |dw| %.2g 1/s |dT| %.2g K; one document |dw| %.2g 1/s |dT| %.2g K' % (abs(speed - w), abs(water - T), abs(speed - one[0]), abs(water - one[1])))
    assert abs(speed - w) < 1e-6 and abs(water - T) < 2e-6
    assert abs(speed - one[0]) < 1e-6 and abs(water - one[1]) < 2e-6
    # Energy over both instances: the motor power leaves with the water and as bearing heat.
    heated = r('q__', 2)[0] * (r(None, 2, 'port.p-return.enthalpy')[0] - r(None, 2, 'port.p-supply.enthalpy')[0])
    motor = r('motor_torque__', 1)[0] * speed
    assert abs(motor - PUMP_DATA['bearing'] * speed**2 - heated) < 1e-6 * motor


def test_a_steady_rotor_with_a_wrong_power_is_refused():
    """The zero-rate run applies the same proof: the water may not receive the torque power twice."""
    from core.modelo.steady_transform import steady_transform
    model = changed(authored('single_pump'), 'Traction continuity and no slip on the moving surface; the fixed walls do no work; positive into the water', lambda right: '2*(' + right + ')')
    with pytest.raises(LoweringError) as caught:
        steady_transform(model)
    assert caught.value.diagnostics[0]['code'] == 'rotor_interface_power'


THREE_ROOTS = 'stallTorque*(0.13947+0.66*X-10*(X-2/15)*(X-1/3)*(X-2/3))'     # the net torque vanishes at 20, 50 and 100 1/s


def three_roots(model):
    speed = quantity(model, f'omega__{ROTOR}(t)')
    return changed(model, 'Straight-line', lambda _: THREE_ROOTS.replace('X', f'({speed}/noLoadSpeed)'))


@pytest.mark.parametrize('start, root', [(5., 20.), (55., 50.), (140., 100.)])
def test_an_unstable_steady_speed_is_published_as_such(start, root):
    """Review finding F-3: the growth rate is the slope of the net torque over the inertia when the water responds more slowly."""
    from core.modelo.steady_transform import steady_transform
    model = with_template(pump_flowsheet(tf=60., samples=61), 'drive', three_roots(authored('drive')))
    model['flowsheet']['instances'][0]['data']['rotor.initialSpeed'] = {'texto': repr(start), 'unidad': '1/s'}
    result = solve(model, 'steady', 'unstable-result.json' if root == 50. else None)
    r, stability = Series(result), result['procedencia']['networkEvidence']['numerical']['solver']['stability']
    assert r('omega__', 1)[0] == pytest.approx(root, abs=1e-6)
    x, d = root / PUMP_DATA['noLoad'], PUMP_DATA
    X = sp.Symbol('X')
    net = sp.diff(sp.sympify(THREE_ROOTS.replace('stallTorque', repr(d['stall'])), locals={'X': X}), X).subs(X, x) / d['noLoad'] - d['friction'] - d['bearing']
    slope = float(net) / d['inertia']                       # no feedback of the water on the rotor: this is one eigenvalue
    _, _, density = pump_reference(np.array([0., 1.]))
    thermal = -density * d['displacement'] * root / d['mj0']                   # and the exchange rate of the water is the other
    assert stability['verdict'] == ('unstable' if root == 50. else 'stable')
    assert stability['largestGrowthRateSI'] == pytest.approx(max(slope, thermal), rel=1e-6)
    assert ('unstable' in (result['procedencia'].get('mensaje') or '')) == (root == 50.)
    if root != 50.:
        return
    document = three_roots(authored('single_pump'))
    document['datos']['rotor.initialSpeed']['declaracion']['texto'] = repr(start)
    _, system = steady_transform(sign(document))
    single = system.solve()
    write('unstable-document-result.json', {'result': single, 'model': system.model})
    assert Series(single)('omega__' + ROTOR)[0] == pytest.approx(50., abs=1e-6)
    assert f'grows at the rate {slope:.4g}'[:26] in single['procedencia']['steadyDiagnostics']['scope']


def test_steady_failures_name_the_rotor_and_its_balance():
    model = pump_flowsheet(tf=60., samples=61)
    model['flowsheet']['instances'][0]['data']['rotor.initialSpeed'] = {'texto': '0.0', 'unidad': '1/s'}
    with pytest.raises(LoweringError, match='start from a nonzero speed'):
        solve(model, 'steady')
    constant = changed(authored('drive'), 'Straight-line', lambda _: 'stallTorque')
    constant['datos']['bearing.coefficient']['declaracion']['texto'] = '0'
    with pytest.raises(LoweringError, match=f'torque balance of the rotor {ROTOR} is a nonzero constant'):
        solve(with_template(pump_flowsheet(), 'drive', sign(constant)), 'steady')


# ---------------------------------------------------------------- motor, rotor and brake

@pytest.mark.parametrize('reverse', [False, True], ids=['drawn-from-the-rotor', 'drawn-to-the-rotor'])
def test_three_instances_reproduce_the_single_rotor_document(reverse):
    from rotor_dynamics_inputs import authored as rotor_document
    from test_rotor_dynamics import Run, reference, variant
    single = Run(variant(rotor_document()))      # 60 s, 601 samples
    r = Series(solve(brake_flowsheet(reverse), 'dynamic', None if reverse else 'brake-result.json'))
    speed, water, total = r('omega__', 2), r('T__', 3), r('E__', 2) + r('H__', 3)
    errors = np.max(np.abs(speed - single['omega__' + ROTOR])), np.max(np.abs(water - single['T__' + BRAKE]))
    w, T, _ = reference(r.t, water_enthalpy(), ROTOR_DATA)
    assert np.max(np.abs(speed - w)) < 1e-6 and np.max(np.abs(water - T)) < 2e-6
    capacity = float(water_enthalpy()[1].derivative()(300.)) * ROTOR_DATA['mj0']
    energy = np.max(np.abs(total - single['E__' + ROTOR] - single['H__' + BRAKE])) / capacity
    print('\nthree instances: |dw| %.2g 1/s, |dT| %.2g K, total energy %.2g K equivalent' % (*errors, energy))
    assert errors[0] < 1e-6 and errors[1] < 2e-6 and energy < 2e-6
    # Electrical supply of the motor equals the shaft power that the rotor receives; nothing is supplied twice.
    enter, leave = (r('q__', 3) * r(None, 3, f'port.b-{side}.enthalpy') for side in ('supply', 'return'))
    source = integral(r.t, r('energy_source_rate__', 1))
    assert source[-1] > 100 and np.max(np.abs(total - total[0] - source - integral(r.t, enter - leave))) < 1e-6 * source[-1]


# ---------------------------------------------------------------- publication

def test_exposed_shaft_ports_publish_speed_torque_and_their_product():
    value = pump_flowsheet(tf=5., samples=4)
    value['flowsheet']['connections'] = []
    value['flowsheet']['exposures'] += [{'id': 'shaft-m', 'instance': 'M', 'port': 'shaft'}, {'id': 'shaft-p', 'instance': 'P', 'port': 'shaft'}]
    r = Series(solve(value, 'dynamic', 'exposed-result.json'))
    d = PUMP_DATA
    at = lambda port, role: r(None, None, f'port.{port}.{role}')
    assert at('shaft-p', 'speed') == pytest.approx([50.] * 4)
    assert at('shaft-p', 'torque') == pytest.approx([d['displacement'] * (d['Pj'] - d['Pin']) + d['friction'] * 50.] * 4)
    assert at('shaft-m', 'torque') == pytest.approx([-.1] * 4)         # the load datum opposes the rotor
    for port in ('shaft-m', 'shaft-p'):
        assert at(port, 'power') == pytest.approx(at(port, 'speed') * at(port, 'torque'))
    report = r.result['procedencia']['flowsheetCompilation']
    assert 'shaftCouplings' not in report and 'workCouplings' not in report
    assert {row['kind']: set(row['variables']) for row in r.result['indexedNetwork']['endPorts'] if row['kind'] == 'work'} == {'work': {'speed', 'torque', 'power'}}


def test_compilation_lists_exactly_the_shaft_rows(pump_run):
    report = pump_run.result['procedencia']['flowsheetCompilation']
    signed = lambda r: dict({k: v for k, v in r.items() if k != 'signature'}, signature=digest({k: v for k, v in r.items() if k != 'signature'}))
    read_compilation(signed(report))
    row = lambda r: r['shaftCouplings'][0]
    for mutate in (lambda r: r.pop('shaftCouplings'), lambda r: r.update(shaftCouplings=[]), lambda r: r.update(workCouplings=[]),
                   lambda r: r.update(workCouplings=r.pop('shaftCouplings')), lambda r: r['shaftCouplings'].append(copy.deepcopy(row(r))),
                   lambda r: row(r).update(identity='equal_and_opposite'), lambda r: row(r)['law'].update(endpoint='from'), lambda r: row(r)['rotor'].pop('speed')):
        bad = copy.deepcopy(report)
        mutate(bad)
        with pytest.raises(FlowsheetError):
            read_compilation(signed(bad))
