"""A mixer and a splitter of liquid streams, deduced with the shared fundamental-law tools.

Both are the recorded liquid vessel of tests/flowsheet_inputs.py (component mass, first law, momentum of the outlet path,
UNIFAC Dortmund closure, liquid only) with other boundaries:

- the mixer has three material inlets, and its boundary is adiabatic. Each extra inlet enters the same component and energy
  balances through the same operations as the feed, as in the column stage (tests/demo02_column.py);
- the splitter has one inlet and two outlets, and its boundary is adiabatic. The level drives the first outlet, as in the
  tank. The second outlet has a path and a momentum balance of its own, with a control valve: a ratio controller sets the
  pressure drop of the valve, so that the flow goes to a declared fraction of the total that leaves, exactly in steady state and with one time constant
  after a change. A valve only dissipates, so that drop is recorded as positive: a split that the vessel cannot push out has
  no solution.

No balance, terminal formula or closure value is written here: only premises, definitions and data.
"""
import copy
import sys
from pathlib import Path

import sympy as sp

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / 'tests'):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from core.balances import energy_derivation as energy, material_derivation as material, momentum_derivation as momentum  # noqa: E402
from core.compilador.derived import source_signature  # noqa: E402
from core.mathematics.dimensions import catalog  # noqa: E402
from core.modelo.equation_workbench import build  # noqa: E402
from core.modelo.operation_journal import replay  # noqa: E402
from demo02_drum import MATERIAL  # noqa: E402
from derived_closure_inputs import OWNER, T, _datum  # noqa: E402
from derived_momentum_inputs import PATH_ACTIONS, PIPE, author_outlet, select_outlet  # noqa: E402
from flowsheet_inputs import DRUM4, drum4_source  # noqa: E402

SECOND = 'pipe2'
f = lambda name: sp.Function(name)(T)
# The premise that wall friction is neglected is recorded with its bound over the published ranges (the larger of 64/Re and Blasius).
NEGLECTED = ('Distributed wall friction is neglected and the irreversible loss is the local-loss term: the wall loss is a small part of it at the largest flows, '
             'and a small pressure at the smallest')
LAWS = 'Laminar friction f_D = 64/Re (Hagen-Poiseuille) and, above Re = 2300, the larger of it and the Blasius smooth-pipe law f_D = 0.316 Re^(-1/4)'
ONLY_LEVEL = ('Neglecting it lowers the calculated liquid level and raises the pressure drop of a control valve; the outlet streams of a steady state do not depend on it.')
SMALL_PATH = {'reason': NEGLECTED, 'source': {
    'kind': 'order-of-magnitude bound', 'citation': LAWS,
    'validRange': 'Viscosity of at most 2.5 mPa s and density of at least 800 kg/m3 (estimates for 300-345 K). With the default geometry the wall loss is at most 2 % of the local loss '
                  'at the largest flows, and 10 % at 2e-4 kg/s through a mixer or outlet 1 and at 4.2e-4 kg/s through outlet 2. Its share grows as the flow falls and passes 100 % at '
                  'the smallest flows of outlet 2, but wherever it is above 10 % the wall loss is below 45 Pa, or below 600 Pa at the worst joined ends of area, length and loss '
                  'coefficient. ' + ONLY_LEVEL}}
PROCESS_PATH = {'reason': NEGLECTED, 'source': {
    'kind': 'order-of-magnitude bound', 'citation': LAWS,
    'validRange': 'Viscosity of at most 2.5 mPa s and density of at least 800 kg/m3 (estimates for 300-370 K). With the default geometry the wall loss is at most 6 % of the local loss '
                  'at the largest flows, and 10 % at 0.04 kg/s through a mixer or outlet 1 and at 0.16 kg/s through outlet 2. Its share grows as the flow falls and passes 100 % at '
                  'the smallest flows of outlet 2, but wherever it is above 10 % the wall loss is below 7 Pa. At the worst joined ends of area, length and loss coefficient it '
                  'reaches 12 % at the largest flows. ' + ONLY_LEVEL}}
MIXER = {**DRUM4, 'adiabatic': True, 'feed': 4e-4, 'length': 0.2, 'friction': SMALL_PATH,
         'feed2': {'rate': 4e-4, 'T': 325., 'P': 101325., 'z': (0.33, 0.33, 0.17, 0.17)},
         'feed3': {'rate': 2e-4, 'T': 330., 'P': 101325., 'z': (0.33, 0.33, 0.17, 0.17)}}
SPLITTER = {**DRUM4, 'adiabatic': True, 'm0': (0.45, 0.45, 0.35, 0.1), 'split': 0.3, 'Pout2': 101325., 'tau': 60., 'F0': 7e-4, 'F02': 3e-4,
            'length': 0.2, 'pipeArea': 8.5e-6, 'pipeArea2': 7e-5, 'length2': 0.1, 'loss2': 300., 'friction': SMALL_PATH}
INLETS = ('feed2', 'feed3')
RATE = {'feed2': 'secondFeedRate', 'feed3': 'thirdFeedRate'}


def _adiabatic(model):
    journal = energy.edit_journal(model['motores']['energyDerivation'], OWNER, {'kind': 'adiabatic'})
    model['motores']['energyDerivation'] = journal
    volume = model['volumenes'][0]
    volume['supuestos']['energia'].update(replay(journal['volumes'][OWNER], energy.fundamental, energy.normalize)[-1])


def _source(data):
    """The liquid vessel with an adiabatic boundary and, for a mixer, two more inlets at declared exterior states."""
    model = copy.deepcopy(drum4_source(data))
    if data.get('adiabatic'):
        _adiabatic(model)
    components = model['volumenes'][0]['componenteIds']
    for name in (n for n in INLETS if n in data):
        row = data[name]
        _datum(model, name + '.T', row['T'], 'K', 'frontera')
        _datum(model, name + '.P', row['P'], 'Pa', 'frontera')
        model['corrientes'].append({
            'id': name, 'desde': None, 'hasta': OWNER, 'componenteIds': list(components), 'mecanismo': 'convectivo', 'constante': False,
            'materia': {'modo': 'por_componente', 'base': 'masica', 'caudalIds': {}},
            'estadoExterior': {'temperaturaId': name + '.T', 'presion': {'tipo': 'dato', 'datoId': name + '.P'},
                               'composicion': {'base': 'molar', 'fracciones': {str(i): z for i, z in enumerate(row['z'], 1)}}}})
    return model


def _phase(model, stream, volume):
    next(s for s in model['corrientes'] if s['id'] == stream)['extraccion'] = {volume: {'tipo': 'fase', 'fase': 'liquido'}}


def _prepare(model):
    _phase(model, 'liquid', OWNER)
    _phase(model, 'discharge', PIPE)
    next(v for v in model['volumenes'] if v['id'] == PIPE)['termodinamica']['motivo'] = (
        'The path transports the drawn liquid phase without separate storage or a separate thermodynamic closure.')


def _second_path(model, data):
    """The second outlet: a path like the first one."""
    _prepare(model)
    first = next(v for v in model['volumenes'] if v['id'] == PIPE)
    path = copy.deepcopy(first)
    path['id'] = SECOND
    path['frontera'] = {'tipo': 'rigida', 'datoId': _datum(model, 'path2.volume', data['pipeArea2'] * data['length2'], 'm3', 'frontera')}
    model['volumenes'].append(path)
    components = list(first['componenteIds'])
    stream = lambda name, a, b: {'id': name, 'desde': a, 'hasta': b, 'componenteIds': list(components), 'mecanismo': 'convectivo', 'constante': False,
                                 'materia': {'modo': 'por_componente', 'base': 'masica', 'caudalIds': {}}}
    model['corrientes'] += [stream('second', OWNER, SECOND), stream('discharge2', SECOND, None)]
    _phase(model, 'second', OWNER)
    _phase(model, 'discharge2', SECOND)
    engines = model['motores']
    journal = momentum.edit_journal(engines['momentumDerivation'], SECOND, {'kind': 'start'})
    for action in PATH_ACTIONS:
        journal = momentum.edit_journal(journal, SECOND, {'kind': action})
    engines['momentumDerivation'] = momentum.edit_journal(journal, SECOND, {'kind': 'bind_ports', 'inletStreamId': 'second', 'outletStreamId': 'discharge2'})
    # Matter and energy: the same recorded premises as the first path.
    for key, module in (('materialDerivation', material), ('energyDerivation', energy)):
        engines[key]['volumes'][SECOND] = copy.deepcopy(engines[key]['volumes'][PIPE])
        module.read_journal(engines[key]) if key == 'energyDerivation' else module.replay_volume(engines[key]['volumes'][SECOND])


def _port(identity, stream, volume=OWNER, outlet=False):
    return {'id': identity, 'volumeId': volume, 'direction': 'outlet' if outlet else 'inlet', 'kind': 'material',
            'boundary': {'type': 'stream', 'id': stream}, **({'donorPhase': 'liquido'} if outlet else {'exteriorState': 'estadoExterior'}),
            'variables': copy.deepcopy(MATERIAL)}


def _template(identity, ports):
    return {'format': 'rage.model-template', 'version': 1, 'id': identity, 'templateVersion': '1', 'equipment': True,
            'recipe': {'journals': ['materialDerivation', 'energyDerivation', 'momentumDerivation', 'thermodynamicDerivation', 'equationWorkbench']},
            'ports': ports}


def _quantity(model):
    replayed = build(model)
    quantities = {**catalog(replayed.graph, replayed.units), **replayed.introduced}
    return replayed, lambda expression: next(k for k, v in quantities.items() if v == expression or str(v) == expression)


def _finish(model, identity, title, mass=1):
    selection = model['motores']['derivedExecution']
    selection['checks'][0]['scaleDataId'] = _datum(model, 'scale.mass', mass, 'kg')
    model.update(id=identity, nombre=title)
    selection['sourceSignature'] = source_signature(model, build(model))
    return model


def author_mixer(data=MIXER, method='bdf'):
    author, out = author_outlet(data, prepare=_prepare, source_factory=_source, vapour=False)
    q, components = author.quantity, author.model['volumenes'][0]['componenteIds']
    for stream in INLETS:
        author.append('declare_symbol', name=RATE[stream], unit='kg/s')
    for i in components:
        for stream in INLETS:
            out[f'{stream}.{i}'] = author.relation(q(f(f'q__{stream}__{i}')), f"{RATE[stream]}*{q(f(f'inlet_mass_fraction_{i}__{stream}'))}",
                'Prescribed inlet rate with the package composition of the declared inlet state', kind='constitutive')
            out[f'mass.{i}'] = author.substitute(out[f'mass.{i}'], out[f'{stream}.{i}'], f(f'q__{stream}__{i}'))
    for stream in INLETS:
        for i in components:
            out['energy'] = author.substitute(out['energy'], out[f'{stream}.{i}'], f(f'q__{stream}__{i}'), 'energy')
        average = f('energy_average_0__' + stream)
        relation = author.relation(q(average), q(f('inlet_specific_enthalpy__' + stream)),
            'Inlet stream specific enthalpy at its declared exterior state (package)', 'energy', 'constitutive')
        out['energy'] = author.substitute(out['energy'], relation, average, 'energy')
    author.model['template'] = _template('liquid-mixer', [_port('feed', 'feed'), *(_port(s, s) for s in INLETS), _port('liquid', 'discharge', PIPE, True)])
    model = select_outlet(author, out, data, method)
    _, named = _quantity(model)
    for stream, key in zip(INLETS, ('solve.F2', 'solve.F3')):
        model['motores']['derivedExecution']['parameters'][named(RATE[stream])] = _datum(model, key, data[stream]['rate'], 'kg/s')
    return _finish(model, 'liquid-mixer', 'Mixer of three liquid streams, adiabatic (equipment)'), out


def author_splitter(data=SPLITTER, method='bdf', heat_builder=None):
    author, out = author_outlet(data, prepare=lambda model: _second_path(model, data), source_factory=_source, vapour=False, heat_builder=heat_builder)
    add, q, o, p = author.append, author.quantity, OWNER, SECOND
    components = author.model['volumenes'][0]['componenteIds']
    area, length = (sp.Symbol(name + '__' + p, real=True) for name in ('A', 'L'))
    for name, unit in (('splitFraction', '1'), ('secondOutletPressure', 'Pa'), ('controllerTime', 's')):
        add('declare_symbol', name=name, unit=unit)
    for name, unit in (('secondMassFlow', 'kg/s'), ('secondTargetFlow', 'kg/s'), ('valveDrop', 'Pa')):
        add('declare_function', name=name, unit=unit, dependencies=[q(T)])
    target = author.relation('(1-splitFraction)*secondTargetFlow', 'splitFraction*liquidMassFlow',
        'Set point of the ratio controller: the second outlet takes a declared fraction of the liquid that leaves the vessel', kind='definition')
    out['target'] = target = add('isolate', sources=[target], symbol='secondTargetFlow')
    second = {}
    for i in components:
        row = author.relation(q(f(f'q__second__{i}')), f'secondMassFlow*liquidMassFraction_{i}',
            'Definition of component mass flow for a common convective stream velocity; both outlets draw the same liquid', kind='definition')
        second[i] = row = author.substitute(row, out[f'liquidMassFraction.{i}'], f(f'liquidMassFraction_{i}'))
        out[f'mass.{i}'] = author.substitute(out[f'mass.{i}'], row, f(f'q__second__{i}'))
        out['energy'] = author.substitute(out['energy'], row, f(f'q__second__{i}'), 'energy')
    average = f('energy_average_0__second')
    enthalpy = author.relation(q(average), q(f('energy_average_0__liquid')),
        'Both outlets draw the same liquid phase, so they carry the same specific enthalpy', 'energy', 'constitutive')
    enthalpy = author.substitute(enthalpy, out['enthalpy.liquid'], f('energy_average_0__liquid'), 'energy')
    out['energy'] = author.substitute(out['energy'], enthalpy, average, 'energy')
    # Sum of the component flows of the second path: the mass fractions of the drawn phase add to one.
    total = add('combine', sources=[second[i] for i in components])
    total = author.substitute(total, f'thermodynamics.{o}.phase-molar-mass-L', f(f'phase_M__{o}__L'))
    total = add('factor', sources=[total])
    whole = add('isolate', sources=[total], symbol=q(f('q__second__1')))
    rate = add('differentiate', sources=[total], symbol=q(T))
    rate = add('isolate', sources=[rate], symbol=q(sp.diff(f('q__second__1'), T)))
    port, exterior, loss = f('p1__' + p), f('p2__' + p), f('loss__' + p)
    # The irreversible loss of the path is the closure of its journal, with the premises of the first path.
    friction = author.substitute(f'momentum.{p}.path.darcy-weisbach', whole, f('q__second__1'), 'momentum')
    diameter = author.relation(q(sp.Symbol('D__' + p, real=True)), f'(4*{q(area)}/pi)^(1/2)',
        'Definition: hydraulic diameter of the declared circular section', 'momentum', 'definition')
    friction = author.substitute(friction, diameter, sp.Symbol('D__' + p, real=True), 'momentum')
    wall = add('declare_relation', 'momentum', left=q(sp.Symbol('f__' + p, real=True)), right='0', relationKind='constitutive',
        reason=data['friction']['reason'], source=data['friction']['source'])
    out['secondLoss'] = friction = author.substitute(friction, wall, sp.Symbol('f__' + p, real=True), 'momentum')
    # The control valve is a separate element of the path: it takes the pressure that the loss leaves, and corrects the flow.
    valve = author.relation('valveDrop', f'{q(port)}-{q(exterior)}-{q(loss)}+{q(length)}/{q(area)}*(secondMassFlow-secondTargetFlow)/controllerTime',
        'Ratio control: the control valve takes the pressure difference that the loss of the path leaves, and corrects the flow error with a first-order '
        'response of declared time constant. Premise: the valve reaches that pressure drop at once', 'momentum', 'constitutive')
    valve = author.substitute(valve, target, f('secondTargetFlow'), 'momentum')
    current = author.substitute(f'momentum.{p}.path.pressure-form', rate, sp.diff(f('q__second__1'), T), 'momentum')
    drive = author.relation(q(f('drive__' + p)), '-valveDrop', 'The only device on the path is the control valve, and its pressure drop opposes the flow', 'momentum', 'constitutive')
    current = author.substitute(current, drive, f('drive__' + p), 'momentum')
    current = author.substitute(current, valve, f('valveDrop'), 'momentum')
    z1, z2, rho = (sp.Symbol(name + '__' + p, real=True) for name in ('z1', 'z2', 'rho'))
    for symbol, right, reason, kind in [
            (rho, f"{q(f(f'phase_M__{o}__L'))}/{q(f(f'phase_v__{o}__L'))}", 'The path carries the drawn liquid phase, with the density of its donor', 'constitutive'),
            (z2, q(z1), 'Horizontal discharge path: equal endpoint elevations', 'definition')]:
        relation = author.relation(q(symbol), right, reason, 'momentum', kind)
        current = author.substitute(current, relation, symbol, 'momentum')
        if symbol == rho:
            out['secondLoss'] = friction = author.substitute(friction, relation, symbol, 'momentum')
    out['secondFlow'] = add('isolate', 'momentum', sources=[current], symbol=q(sp.diff(f('secondMassFlow'), T)))
    floor = author.result.graph.nodes[out['floorPressure']].equation.lhs
    coupling = author.relation(q(port), q(floor), 'Continuous pressure at the shared material port', 'momentum')
    valve = author.substitute(valve, coupling, port, 'momentum')
    valve = author.substitute(valve, out['floorPressure'], floor, 'momentum')
    outside = author.relation(q(exterior), 'secondOutletPressure', 'Prescribed exterior pressure at the second discharge port', 'momentum', 'constitutive')
    valve = author.substitute(valve, outside, exterior, 'momentum')
    out['valve'] = valve = author.substitute(valve, friction, loss, 'momentum')
    add('declare_domain', 'momentum', sources=[valve], symbol='valveDrop', domain='positive',
        reason='A valve only dissipates: the vessel must push the liquid of the second outlet against its discharge pressure')
    add('declare_domain', 'momentum', sources=[out['secondFlow']], symbol='secondMassFlow', domain='positive', reason='Forward flow through the second outlet')
    for symbol, reason in ((q(area), 'Positive path geometry'), (q(length), 'Positive path geometry'), ('controllerTime', 'Positive response time of the controller')):
        add('declare_domain', 'momentum', sources=[valve], symbol=symbol, domain='positive', reason=reason)
    # The path stores neither matter nor energy, as the first one.
    out['secondRates'] = []
    for i in components:
        derivative = sp.diff(f(f'm__{p}__{i}'), T)
        balance = next(k for k in author.selected if k.startswith(f'matter.{p}.{i}.') and author.source.nodes[k].equation.lhs == derivative
                       and author.source.nodes[k].equation.rhs != 0)
        zero = f'matter.{p}.{i}.stationary'
        out['secondRates'].append((derivative, zero))
        row = add('isolate', sources=[author.substitute(balance, zero, derivative)], symbol=q(f(f'q__discharge2__{i}')))
        out[f'discharge2.{i}'] = author.substitute(row, second[i], f(f'q__second__{i}'))
    derivative, zero = sp.diff(f('U__' + p), T), 'energy.' + p + '.zero-total-rate'
    balance = next(k for k in author.selected if k.startswith('energy.' + p + '.') and author.source.nodes[k].equation.lhs == derivative
                   and author.source.nodes[k].equation.rhs != 0)
    out['secondRates'].append((derivative, zero))
    row = author.substitute(balance, zero, derivative, 'energy')
    for i in components:
        row = author.substitute(row, second[i], f(f'q__second__{i}'), 'energy')
        row = author.substitute(row, out[f'discharge2.{i}'], f(f'q__discharge2__{i}'), 'energy')
    row = author.substitute(row, enthalpy, average, 'energy')
    out['enthalpy.discharge2'] = add('isolate', 'energy', sources=[row], symbol=q(f('energy_average_0__discharge2')))
    author.model['template'] = _template('liquid-splitter', [_port('feed', 'feed'), _port('liquid', 'discharge', PIPE, True), _port('second', 'discharge2', SECOND, True)])
    model = select_outlet(author, out, data, method)
    _, named = _quantity(model)
    selection = model['motores']['derivedExecution']
    selection['states'].append({'quantityId': named(f('secondMassFlow')), 'equationId': out['secondFlow']})
    selection['initialValues'][named(f('secondMassFlow'))] = _datum(model, 'solve.F02', data['F02'], 'kg/s')
    for name, key, value, unit in [('splitFraction', 'solve.split', data['split'], '1'), ('secondOutletPressure', 'solve.Pout2', data['Pout2'], 'Pa'),
                                   ('controllerTime', 'solve.tau', data['tau'], 's'), (str(area), 'solve.pipeArea2', data['pipeArea2'], 'm2'),
                                   (str(length), 'solve.length2', data['length2'], 'm'), ('K__' + p, 'solve.K2', data['loss2'], '1'), ('g__' + p, 'solve.g', data['g'], 'm/s2')]:
        selection['parameters'][named(name)] = _datum(model, key, value, unit)
    for quantity, row in [*out['secondRates'], (f('secondTargetFlow'), out['target']), (loss, out['secondLoss']), (f('valveDrop'), out['valve']), *[(f(f'q__discharge2__{i}'), out[f'discharge2.{i}']) for i in components],
                          (f('energy_average_0__discharge2'), out['enthalpy.discharge2'])]:
        selection['reconstructions'].append({'quantityId': named(quantity), 'equationId': row})
    return _finish(model, 'liquid-splitter', 'Splitter of a liquid stream at a declared fraction, adiabatic (equipment)'), out
