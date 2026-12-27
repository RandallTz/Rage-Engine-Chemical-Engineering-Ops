"""rage.flowsheet work connection (F4; optional `work` key on a v1 connection) and the F4 reader findings.

M (`hydraulic-motor`, prescribed shaft power) drives B (`liquid-brake`, recorded laminar shear law with a
temperature-dependent viscosity). The assembly replaces M's prescribed power by minus B's boundary shear-work rate.
Independent reference: DOP853 and a joint stationary root with package enthalpies from the chemical potential
(flowsheet_work_inputs.reference_pair; no engine expression).

    python -m pytest -q tests/test_flowsheet_work.py
Writes .tmp/flowsheet_work/{accepted,rejections,template-cases,*-result}.json for frontend/verificar_flowsheet_work.mjs.
"""
import copy
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pytest
import sympy as sp

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from core.compilador.derived_graph import LoweringError  # noqa: E402
from core.modelo import leer_modelo_comun  # noqa: E402
from core.modelo.flowsheet import FlowsheetError, digest  # noqa: E402
from core.modelo.lector import ErrorModelo  # noqa: E402
from flowsheet_work_inputs import CACHE as OUT, MOTOR, MOTOR_DATA, authored, brake_power, reference_pair, source, work_flowsheet  # noqa: E402
from m1_acceptance import SharedAuthor  # noqa: E402


def write(name, value):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps(value), encoding='utf-8')


@pytest.fixture(scope='module')
def documents():
    return authored()


@pytest.fixture(scope='module')
def model(documents):
    return leer_modelo_comun(work_flowsheet(*documents))


@pytest.fixture(scope='module')
def system(model):
    from core.compilador.flowsheet_network import FlowsheetDerivedSystem
    return FlowsheetDerivedSystem(model)


def solve(model, mode):
    from core.compilador.flowsheet_network import resolve, selection_for
    selection = selection_for(model, mode)
    result = resolve(model, selection)
    write(mode + '-result.json', {'result': result, 'selection': selection})
    return result


@pytest.fixture(scope='module')
def dynamic(model):
    return solve(model, 'dynamic')


def temperature(result, stage):
    [row] = [r for r in result['series'] if r['id'].startswith(f'shaft.stage.{stage}.closure.') and r['nombre'].startswith('T__')]
    return np.atleast_1d(np.array(row['valores'], dtype=float))


# ---------------------------------------------------------------- admission

def test_work_rejections_are_located_and_shared_with_the_client(documents):
    base = work_flowsheet(*documents)
    leer_modelo_comun(copy.deepcopy(base))
    at, coupling = 'flowsheet.connections.coupling', 'flowsheet_work_coupling_invalid'
    connection = lambda m: m['flowsheet']['connections'][0]
    template = lambda m, k: m['flowsheet']['templates'][k]
    material = lambda m: connection(m).update({'from': {'instance': 'M', 'port': 'return'}, 'to': {'instance': 'B', 'port': 'supply'}})
    cases = [
        ('missing coupling', lambda m: connection(m).pop('work'), 'flowsheet_unsupported_connection', at),
        ('null coupling', lambda m: connection(m).update(work=None), 'flowsheet_invalid', at + '.work'),
        ('coupling field', lambda m: connection(m)['work'].update(speed=1), 'flowsheet_invalid', at + '.work'),
        ('law endpoint', lambda m: connection(m)['work'].update(law='both'), coupling, at + '.work.law'),
        ('unknown power datum', lambda m: connection(m)['work'].update(prescribedPower='solve.nothing'), coupling, at + '.work.prescribedPower'),
        ('non-string power datum', lambda m: connection(m)['work'].update(prescribedPower=['solve.shaftPower']), coupling, at + '.work.prescribedPower'),
        ('prototype power datum', lambda m: connection(m)['work'].update(prescribedPower='constructor'), coupling, at + '.work.prescribedPower'),
        ('non-power datum', lambda m: connection(m)['work'].update(prescribedPower='service.flow'), coupling, at + '.work.prescribedPower'),
        ('power datum of the law endpoint', lambda m: connection(m)['work'].update(law='from'), coupling, at + '.work.prescribedPower'),
        ('instance value of the replaced power', lambda m: m['flowsheet']['instances'][0]['data'].update(
            {'solve.shaftPower': {'texto': '-3.0', 'unidad': 'W'}}), coupling, at + '.work.prescribedPower'),
        ('work recycle', lambda m: m['flowsheet']['recycles'].append('coupling'), 'flowsheet_unknown_recycle', 'flowsheet.recycles'),
        ('heat key on work ports', lambda m: connection(m).update(heat={'law': 'to', 'exteriorTemperature': 'brake.T0'}), 'flowsheet_invalid', at + '.heat'),
        ('work key on material ports', material, 'flowsheet_invalid', at + '.work'),
        ('work to material', lambda m: connection(m).update(to={'instance': 'B', 'port': 'supply'}), 'flowsheet_port_kind', at),
        ('self connection', lambda m: connection(m).update(to={'instance': 'M', 'port': 'shaft'}), 'flowsheet_self_connection', at),
        ('port also exposed', lambda m: m['flowsheet']['exposures'].append({'id': 'again', 'instance': 'B', 'port': 'shaft'}), 'flowsheet_port_reused', 'flowsheet.exposures[4]'),
        ('dangling shaft', lambda m: m['flowsheet']['connections'].clear(), 'flowsheet_dangling_port', 'flowsheet.instances[0]'),
        ('heat term as work port', lambda m: template(m, 'brake')['template']['ports'][2]['boundary'].update(id='calor'),
         'flowsheet_template_invalid', 'flowsheet.templates.brake.template.ports[2].boundary'),
        ('uncovered flow', lambda m: template(m, 'motor')['motores']['equationWorkbench']['operations'][2].update(left='x0000000000'),
         'flowsheet_template_invalid', 'flowsheet.templates.motor.corrientes[1]'),
        ('text balance flag', lambda m: template(m, 'motor')['volumenes'][0]['balances'].update(momento='true'),
         'flowsheet_template_invalid', 'flowsheet.templates.motor.volumenes[0].balances.momento')]
    rows = []
    for name, edit, code, path in cases:
        value = copy.deepcopy(base)
        edit(value)
        with pytest.raises(FlowsheetError) as caught:
            leer_modelo_comun(value)
        assert (caught.value.code, caught.value.ruta) == (code, path), (name, caught.value.diagnostics)
        rows.append({'name': name, 'model': value, 'code': code, 'path': path})
    write('rejections.json', rows)
    write('accepted.json', {'base': base})


def test_a_port_on_a_neglected_work_term_is_incompatible(documents):
    """A declared term datum keeps the port readable, but a first law without shear work cannot be connected."""
    from demo02_cstr import frozen_model
    template = frozen_model()
    volume = template['volumenes'][0]
    template['datos']['neglected.power'] = copy.deepcopy(next(d for d in documents[0]['datos'].values() if d['declaracion']['unidad'] == 'W'))
    volume['terminos'] = {'trabajo_viscoso': 'neglected.power'}
    port = next(p for p in template['template']['ports'] if p['id'] == 'jacket')
    port.update(id='shaft', kind='work', boundary={'type': 'term', 'id': 'trabajo_viscoso'})
    leer_modelo_comun(copy.deepcopy(template))
    value = work_flowsheet(template, documents[1])
    with pytest.raises(FlowsheetError) as caught:
        leer_modelo_comun(value)
    assert (caught.value.code, caught.value.ruta) == ('flowsheet_port_kind', 'flowsheet.connections.coupling.from.port')
    rows = json.loads((OUT / 'rejections.json').read_text(encoding='utf-8')) if (OUT / 'rejections.json').exists() else []
    write('rejections.json', [r for r in rows if r['name'] != 'neglected work'] + [
        {'name': 'neglected work', 'model': value, 'code': caught.value.code, 'path': caught.value.ruta}])


def test_reader_findings_on_a_standalone_template(documents):
    """J1R-2 (balance flags are booleans) and the coverage of a prescribed-flow premise, as cases shared with the client."""
    motor = documents[0]
    operations = motor['motores']['equationWorkbench']['operations']
    supply, returned = 1, 2
    assert [operations[k]['kind'] for k in (supply, returned)] == ['declare_relation'] * 2
    flags = lambda **changes: lambda m: m['volumenes'][0]['balances'].update(changes)

    def isolated(m):   # a return flow isolated from a recorded row is covered too
        author = SharedAuthor(source(MOTOR, dict(MOTOR_DATA)))
        flow = lambda stream: author.quantity(sp.Function(f'q__{stream}__1')(sp.Symbol('t', real=True)))
        author.append('declare_symbol', name='throughFlow', unit='kg/s')
        author.relation(flow('coolantIn'), 'throughFlow', 'Prescribed supply', kind='constitutive')
        row = author.relation('throughFlow', flow('coolantOut'), 'Filled rigid volume', kind='constitutive')
        author.append('isolate', sources=[row], symbol=flow('coolantOut'))
        m['motores']['equationWorkbench'] = author.definition

    def datum(m):      # declared flow data prescribe the stream without a workbench relation
        m['motores']['equationWorkbench']['operations'][supply]['left'] = 'x0000000000'
        m['corrientes'][0]['materia']['caudalIds'] = {'1': 'service.flow'}

    def renamed(m):    # quotes and backslashes in a stream identity hash as in the Python workbench
        m['corrientes'][1]['id'] = m['template']['ports'][1]['boundary']['id'] = "re\\turn 'a'"
        text = sp.srepr(sp.Function("q__re\\turn 'a'__1")(sp.Symbol('t', real=True)))
        m['motores']['equationWorkbench']['operations'][returned]['left'] = 'x' + hashlib.sha256(text.encode()).hexdigest()[:10]

    def stream(name):  # any stream identity: the workbench hashes the name in Python repr form
        def change(m):
            m['corrientes'][1]['id'] = m['template']['ports'][1]['boundary']['id'] = name
            text = sp.srepr(sp.Function(f'q__{name}__1')(sp.Symbol('t', real=True)))
            m['motores']['equationWorkbench']['operations'][returned]['left'] = 'x' + hashlib.sha256(text.encode()).hexdigest()[:10]
        return change

    def padded(character):
        def change(m):
            m['motores']['equationWorkbench']['operations'][returned]['left'] += character
        return change
    names = ('re\u00a0turn', 're\nturn', 're\tturn', 're\rturn', 're\x7fturn', 're\u200bturn', 're\u00adturn', 're\ue000turn', 're\u3000turn',
             're\U000e0001turn', 're\U0001f600turn', 'ret\u00e9', 'it\'s "x"')
    cases = [*[(f'stream {ascii(name)}', stream(name), None) for name in names],
             *[(f'padded {ascii(c)}', padded(c), None) for c in ('\x1c', '\x1f', '\u0085', '\u00a0', ' ')],
             *[(f'padded {ascii(c)}', padded(c), 'corrientes[1]') for c in ('\ufeff', '\u200b')],
             ('recorded', lambda m: None, None), ('declared flow data', datum, None), ('isolated flow', isolated, None), ('quoted stream', renamed, None),
             ('supply not covered', lambda m: m['motores']['equationWorkbench']['operations'][supply].update(left='x0000000000'), 'corrientes[0]'),
             ('return not covered', lambda m: m['motores']['equationWorkbench']['operations'][returned].update(left='x0000000000'), 'corrientes[1]'),
             ('relation after the cursor', lambda m: m['motores']['equationWorkbench'].update(cursor=returned), 'corrientes[1]'),
             *[(f'{key} = {value!r}', flags(**{key: value}), f'volumenes[0].balances.{key}')
               for key in ('materia', 'energia', 'momento') for value in ('true', 1, None)],
             ('missing flag', lambda m: m['volumenes'][0]['balances'].pop('momento'), 'volumenes[0].balances'),
             ('extra flag', flags(extra=True), 'volumenes[0].balances')]
    rows = []
    for name, edit, path in cases:
        value = copy.deepcopy(motor)
        value['motores'].pop('derivedExecution')   # reader cases; the selection pins the unedited graph
        edit(value)
        if path is None:
            leer_modelo_comun(value)
        else:
            with pytest.raises(ErrorModelo) as caught:
                leer_modelo_comun(value)
            assert caught.value.ruta == path, (name, str(caught.value))
        rows.append({'name': name, 'model': value, 'path': path})
    write('template-cases.json', rows)


# ---------------------------------------------------------------- assembly

def test_one_shaft_power_with_equal_and_opposite_terms(system):
    [row] = system.work_couplings
    assert row['law']['instanceId'] == 'B' and row['prescribed']['instanceId'] == 'M' and row['prescribed']['replacedDatum'] == 'solve.shaftPower'
    [(_, power)] = system.work_powers
    assert sp.srepr(power) == row['powerSI']
    assert power.free_symbols and power.free_symbols <= set(system.outputs)   # the brake's closure temperature only
    # Only the motor's energy row changes, and only by the power: compare with the unconnected instance.
    offset, motor = system.offsets[0], system.stages[0]
    for k in (1.0, 1.0005, 0.9995):
        y = np.array(system.initial(), dtype=float)
        y[system.offsets[1] + 1] *= k
        outputs = system.closure_values(0., y)
        values = {**dict(zip(system.variables, y)), **dict(zip(system.outputs, outputs))}
        T_brake = float(next(v for q, v in zip([*motor.closure_quantities, *system.stages[1].closure_quantities], outputs)
                             if str(q).startswith('T__') and q in system.stages[1].closure_quantities))
        assert float(power.xreplace(values)) == pytest.approx(brake_power(T_brake), rel=1e-9)
        alone = np.asarray(motor.rhs(0., y[offset:offset + motor.size]), dtype=float)[:motor.size]
        connected = np.asarray(system.rhs(0., y), dtype=float)[offset:offset + motor.size]
        difference = connected - alone
        assert difference[0] == 0.
        assert difference[1] == pytest.approx(-brake_power(T_brake) + 10., rel=1e-8)   # the prescribed -10 W is replaced


def test_unresolved_power_and_shared_data_are_rejected_at_assembly(documents):
    from core.compilador.flowsheet_network import FlowsheetDerivedSystem
    from core.compilador.indexed_network import work_coupling
    motor, brake = documents
    two_laws = copy.deepcopy(brake)
    two_laws['datos']['solve.shaftPower'] = copy.deepcopy(motor['datos']['solve.shaftPower'])
    with pytest.raises(LoweringError) as caught:
        FlowsheetDerivedSystem(leer_modelo_comun(work_flowsheet(two_laws, brake)))
    assert (caught.value.diagnostics[0]['code'], caught.value.diagnostics[0]['path']) == ('index_network_work_two_laws', 'flowsheet.connections.coupling.from')
    # A power datum that also acts in another equation cannot be replaced without changing that equation.
    system = FlowsheetDerivedSystem(leer_modelo_comun(work_flowsheet(motor, brake)))
    connection, stage = system.expansion['connections'][0], system.stages[0]
    datum = next(p for p in stage.parameter_values if float(stage.parameter_values[p]) == -10.)
    mass = next(d for d in stage.rates if str(d.expr.func).startswith('m__'))
    original = stage.rates[mass]
    try:
        stage.rates[mass] = original + datum
        with pytest.raises(LoweringError) as caught:
            work_coupling(connection, system.stages, 'here')
    finally:
        stage.rates[mass] = original
    assert (caught.value.diagnostics[0]['code'], caught.value.diagnostics[0]['path']) == ('index_network_shared_boundary_datum', 'here.work.prescribedPower')


@pytest.mark.parametrize('law', ['to', 'from'])
@pytest.mark.parametrize('value', [None, '7.0'])
def test_two_prescribed_powers_are_rejected(documents, law, value):
    """Review N1: with data at both ends one value would be silently overridden, equal or contradictory (-10 W and +7 W)."""
    from core.compilador.flowsheet_network import FlowsheetDerivedSystem
    second = dict(copy.deepcopy(documents[0]), id='second-motor')
    model = work_flowsheet(documents[0], second, law='to')
    model['flowsheet']['connections'][0]['work']['law'] = law
    if value is not None:   # on the law endpoint; the reader already refuses a value on the replaced datum
        model['flowsheet']['instances'][1 if law == 'to' else 0]['data']['solve.shaftPower'] = {'texto': value, 'unidad': 'W'}
    with pytest.raises(LoweringError) as caught:
        FlowsheetDerivedSystem(leer_modelo_comun(model))
    assert (caught.value.diagnostics[0]['code'], caught.value.diagnostics[0]['path']) == (
        'index_network_work_prescribed_law', 'flowsheet.connections.coupling.' + law)


def test_a_law_must_really_depend_on_its_instance(system, monkeypatch):
    """A closure temperature alone is enough (the recorded brake); one that cancels is still a prescription."""
    from core.compilador.indexed_network import work_coupling
    connection, brake = system.expansion['connections'][0], system.stages[1]
    _, law_rate = work_coupling(connection, system.stages, 'here')['law']
    [T] = law_rate.atoms(sp.core.function.AppliedUndef)
    assert T in brake.closure_quantities and T not in brake.states
    expand, rate = brake._expand, sp.Function('energy_viscous_rate__' + connection['to']['volumeId'])(brake.time)
    monkeypatch.setattr(brake, '_expand', lambda e: 7*((T + 1)**2 - T**2 - 2*T) if e == rate else expand(e))
    with pytest.raises(LoweringError) as caught:
        work_coupling(connection, system.stages, 'here')
    assert (caught.value.diagnostics[0]['code'], caught.value.diagnostics[0]['path']) == ('index_network_work_prescribed_law', 'here.to')


# ---------------------------------------------------------------- execution

def test_dynamic_pair_matches_the_independent_integration(dynamic):
    times = np.array(dynamic['ejes'][0]['valores'])
    reference, _ = reference_pair(times)
    motor, brake = temperature(dynamic, 1), temperature(dynamic, 2)
    errors = np.max(np.abs(motor - reference[0])), np.max(np.abs(brake - reference[1]))
    print('max |dT| motor %.2e K, brake %.2e K; end %.9f %.9f K' % (*errors, motor[-1], brake[-1]))
    assert max(errors) < 2e-6
    assert brake[-1] - brake[0] > 5 and brake_power(brake[0]) - brake_power(brake[-1]) > 1   # the coupling varies along the run


def test_steady_pair_matches_the_joint_stationary_balances(model):
    result = solve(model, 'steady')
    _, steady = reference_pair(np.array([0., 1.]))
    assert abs(temperature(result, 1)[-1] - steady[0]) < 2e-6 and abs(temperature(result, 2)[-1] - steady[1]) < 2e-6


def test_the_connection_orientation_only_signs_the_reported_power(documents, system):
    from core.compilador.flowsheet_network import FlowsheetDerivedSystem
    value = work_flowsheet(*documents, law='from')
    row = value['flowsheet']['connections'][0]
    row['from'], row['to'] = row['to'], row['from']
    reversed_system = FlowsheetDerivedSystem(leer_modelo_comun(value))
    y = np.array(system.initial(), dtype=float)
    assert np.array_equal(system.rhs(0., y), reversed_system.rhs(0., y))
    assert sp.simplify(system.work_powers[0][1] + reversed_system.work_powers[0][1]) == 0


def test_an_exposed_work_port_publishes_the_recorded_power(documents):
    """An unconnected law endpoint publishes its shear-work rate along the run, not a constant datum."""
    from core.compilador.flowsheet_network import resolve, selection_for
    value = work_flowsheet(*documents, tf=300., samples=4)
    value['flowsheet']['connections'] = []
    value['flowsheet']['exposures'] += [{'id': 'shaft-m', 'instance': 'M', 'port': 'shaft'}, {'id': 'shaft-b', 'instance': 'B', 'port': 'shaft'}]
    value = leer_modelo_comun(value)
    result = resolve(value, selection_for(value, 'dynamic'))
    powers = {k: next(r for r in result['series'] if r['id'].endswith(f'port.{k}.power'))['valores'] for k in ('shaft-m', 'shaft-b')}
    assert powers['shaft-m'] == pytest.approx([-10.] * 4)
    assert powers['shaft-b'] == pytest.approx(brake_power(temperature(result, 2)), rel=1e-8)
    assert 'workCouplings' not in result['procedencia']['flowsheetCompilation']


def test_compilation_lists_exactly_the_work_rows(dynamic):
    from core.compilador.flowsheet_network import read_compilation
    report = dynamic['procedencia']['flowsheetCompilation']
    assert report['version'] == 2 and report['heatCouplings'] == [] and [r['kind'] for r in report['connections']] == ['work']
    signed = lambda r: dict({k: v for k, v in r.items() if k != 'signature'}, signature=digest({k: v for k, v in r.items() if k != 'signature'}))
    read_compilation(signed(report))
    for mutate in (lambda r: r.pop('workCouplings'), lambda r: r.update(workCouplings=[]), lambda r: r.update(workCouplings=None),
                   lambda r: r['connections'][0].update(kind='material'), lambda r: r['connections'][0].update(kind='heat'),
                   lambda r: r['connections'][0].update(recycle=True), lambda r: r['workCouplings'][0].update(connectionId=['coupling']),
                   lambda r: r['workCouplings'].append(copy.deepcopy(r['workCouplings'][0])), lambda r: r['workCouplings'][0].update(identity='approximate'),
                   lambda r: r['workCouplings'][0]['law'].update(endpoint='from'), lambda r: r['workCouplings'][0]['prescribed'].pop('replacedDatum')):
        bad = copy.deepcopy(report)
        mutate(bad)
        with pytest.raises(FlowsheetError) as caught:
            read_compilation(signed(bad))
        assert caught.value.code == 'invalid_flowsheet_compilation'
