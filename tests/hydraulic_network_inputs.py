"""Shared-law author: a constrained liquid network with a pump, a valve and two parallel branches (F6).

    supply --s1--> [feedline: pump + pipe] --s2--> (junction) --s3--> [valveline] --s4--> {tank} --s7--> [drainline] --s8--> discharge
                                                              \\--s5--> [bypass]    --s6--/

Fresh test source, never a product-library example. Everything is recorded through the family
journals and the shared Model session; no balance, operating point or combined formula is typed.
The one link the shared operations cannot deduce, gravity work in the first law, is declared as such:

- each path flow comes from its momentum journal (Cauchy to `path.pressure-form`), with the
  journal's own signed Darcy-Weisbach/local-loss closure. The stated flow direction is a recorded
  positive domain, and the substitution under that domain records |F| = F;
- the junction stores no mass; its one pressure is shared by the three path ends that meet there;
- the tank pressure is the hydrostatic storage reduction of its own mass inventory;
- the pump is a recorded pressure-rise law of the flow; the valve is a recorded local-loss law of
  its opening. The shaft power is the boundary shear work of the first law, positive into the
  liquid (the sign of the flowsheet `work` connections).

The network is data (`NETWORK`): paths, junctions and storages with identities. Three selections
of the same laws are built: `steady` (version 5), `quasi_steady` (version 4: one nonlinear block
for every flow and the junction pressure) and `inertial` (version 4: flows are states; the
junction pressure comes from the differentiated junction mass balance).
"""
import copy
import json
import math
from pathlib import Path
import sys

import numpy as np
import sympy as sp

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from control_loop import Session  # noqa: E402
from core.balances import energy_derivation as energy, material_derivation as material  # noqa: E402
from core.balances import momentum_derivation as momentum  # noqa: E402
from core.compilador.derived import source_signature  # noqa: E402
from core.mathematics.dimensions import catalog  # noqa: E402
from core.modelo import leer_modelo_comun  # noqa: E402
from core.modelo.equation_workbench import build  # noqa: E402
from core.modelo.operation_journal import replay  # noqa: E402
from core.termodinamica import derivation as thermodynamics  # noqa: E402

T = sp.Symbol('t', real=True)
FRICTION = {'kind': 'empirical correlation', 'citation': 'Blasius smooth-pipe law f_D = 0.316 Re^(-1/4), held at one value',
            'validRange': 'Smooth circular section, 4e3 <= Re <= 1e5'}
PUMP = {'kind': 'declared characteristic', 'citation': 'Quadratic pressure-rise characteristic at constant speed (test data)',
        'validRange': 'Forward flow between shut-off and the zero of the curve; constant speed, no cavitation'}
VALVE = {'kind': 'declared characteristic', 'citation': 'Local loss inversely proportional to the squared opening (linear flow area, test data)',
         'validRange': 'Turbulent flow in the stated direction, opening 0.05 to 1'}
EFFICIENCY = {'kind': 'declared characteristic', 'citation': 'Constant overall pump efficiency (test data)', 'validRange': 'Near the operating point'}

# Water at about 20 degrees Celsius; SI. `loss` is the local-loss coefficient, `darcy` the friction factor.
DATA = {
    'density': 998., 'gravity': 9.81, 'supplyPressure': 101325., 'dischargePressure': 101325., 'surfacePressure': 101325.,
    'elevation': {'supply': 0., 'junction': 1., 'tank': 2., 'discharge': 1.8}, 'section': 0.05, 'mass0': 60.,
    'supplyEnthalpy': 84000.,
    'path': {'feedline': {'length': 8., 'diameter': .05, 'darcy': .02, 'loss': 2.}, 'valveline': {'length': 3., 'diameter': .04, 'darcy': 0., 'loss': 4.},
             'bypass': {'length': 10., 'diameter': .03, 'darcy': .02, 'loss': 1.5}, 'drainline': {'length': 6., 'diameter': .05, 'darcy': .02, 'loss': 3.}},
    'pump': {'path': 'feedline', 'shutoff': 60000., 'linear': 1500., 'quadratic': 1200., 'efficiency': .7},
    'valve': {'path': 'valveline', 'opening': .6}, 'tf': 60.,
    # Inertial run only: flows at t = 0, away from the quasi-steady split.
    'initialFlows': {'q__s3__1(t)': 1.2, 'q__s5__1(t)': 1.1, 'q__s7__1(t)': 2.},
}
NETWORK = {
    'paths': {'feedline': ('s1', 'supply', 's2', 'junction'), 'valveline': ('s3', 'junction', 's4', 'tank'),
              'bypass': ('s5', 'junction', 's6', 'tank'), 'drainline': ('s7', 'tank', 's8', 'discharge')},
    'junctions': ('junction',), 'storages': ('tank',), 'exterior': ('supply', 'discharge'),
    # Regions where the first law is developed: every path up to the tank, and the junction between them.
    'energy': ('feedline', 'junction', 'valveline', 'bypass'),
}
PATH_ACTIONS = ('pressure_stress', 'integrate', 'fixed_boundary', 'uniform_sections', 'impermeable_wall', 'ports',
                'constant_area', 'reference_density', 'uniform_gravity', 'hydraulic', 'darcy_weisbach')
STORAGE_FLAGS = ('pressureStress', 'negligibleConvection', 'negligibleViscousStress', 'zeroLocalAccumulation', 'uniformGravity',
                 'referenceDensity', 'verticalGravity', 'pressureReference', 'prismaticStorage')
FIXED_MATTER = ('start', 'no_reaction', 'fixed_boundary', 'integrate', 'total', 'impermeable_remainder', 'no_accumulation')
STORED_MATTER = ('start', 'no_reaction', 'integrate', 'total', 'impermeable_remainder')
ENERGY = ('start', 'pressure_stress', 'no_kinetic', 'no_volume_source', 'integrate', 'fixed', 'reynolds', 'total', 'enthalpy', 'adiabatic', 'no_accumulation')


def fn(name):
    return sp.Function(name)(T)


def constant(name):
    return sp.Symbol(name, real=True)


def datum(model, key, value, unit, role='parametro'):
    model['datos'][key] = {'magnitud': key, 'funcion': role, 'declaracion': {'texto': repr(float(value)), 'unidad': unit},
                           'origen': {'propietarioId': 'estudio', 'ruta': key}}
    return key


def source(data=DATA, network=NETWORK):
    """Regions, streams and recorded physical journals; no workbench operation yet."""
    model = {'formato': 'rage.modelo', 'version': 0, 'id': 'hydraulic-network', 'nombre': 'Constrained liquid network (test)',
             'componentes': [{'id': 1, 'nombre': 'Liquid', 'simbolo': 'L'}], 'termodinamica': {'paquetes': []}, 'volumenes': [], 'corrientes': [],
             'intercambios': [], 'datos': {}, 'matematico': None, 'estudio': None, 'motores': {}, 'procedencia': {'tipo': 'nuevo'}}
    ends = {}
    for path, (inlet, start, outlet, end) in network['paths'].items():
        region = lambda name: None if name in network['exterior'] else name
        ends[inlet] = (region(start), path)
        ends[outlet] = (path, region(end))
    model['corrientes'] = [{'id': stream, 'desde': a, 'hasta': b, 'componenteIds': [1], 'mecanismo': 'convectivo', 'constante': False,
                            'materia': {'modo': 'por_componente', 'base': 'masica', 'caudalIds': {}}} for stream, (a, b) in ends.items()]
    journals = {key: {'format': f'rage.{name}-derivation', 'version': 1, 'volumes': {}} for key, name in [
        ('materialDerivation', 'material'), ('energyDerivation', 'energy'), ('thermodynamicDerivation', 'thermodynamic'), ('momentumDerivation', 'momentum')]}
    def record(key, module, owner, actions):
        for action in actions:
            journals[key] = module.edit_journal(journals[key], owner, action if isinstance(action, dict) else {'kind': action})
    for owner in (*network['paths'], *network['junctions'], *network['storages']):
        stored = owner in network['storages']
        record('materialDerivation', material, owner, STORED_MATTER if stored else FIXED_MATTER)
        record('thermodynamicDerivation', thermodynamics, owner, ('start', 'one_phase', 'no_phase_change', 'constant_density'))
        if owner in network['energy']:
            record('energyDerivation', energy, owner, [a for a in ENERGY if a != 'fixed'] + ([] if owner in network['paths'] else ['no_viscous_work', 'no_body_work']))
        if owner in network['paths']:
            inlet, _, outlet, _ = network['paths'][owner]
            record('momentumDerivation', momentum, owner, ('start', *PATH_ACTIONS, {'kind': 'bind_ports', 'inletStreamId': inlet, 'outletStreamId': outlet}))
        elif stored:
            record('momentumDerivation', momentum, owner, ('start', *({'kind': 'set_assumption', 'name': flag, 'value': True} for flag in STORAGE_FLAGS)))
        replayed = lambda key, module: replay(journals[key]['volumes'][owner], module.fundamental, module.normalize)[-1]
        state = energy.fundamental() if owner not in network['energy'] else replayed('energyDerivation', energy)
        medium = {k: v for k, v in replayed('thermodynamicDerivation', thermodynamics).items() if k != 'closure'}
        path = data['path'].get(owner)
        mass = data['mass0'] if stored else data['density'] * (path['length'] * math.pi * path['diameter']**2 / 4 if path else 1e-3)
        model['volumenes'].append({'id': owner, 'componenteIds': [1],
            'balances': {'materia': owner not in network['paths'], 'energia': False, 'momento': owner in network['paths'] or stored},
            'supuestos': {'materia': material.replay_volume(journals['materialDerivation']['volumes'][owner])[-1], 'energia': {**state, **medium}},
            'frontera': {'tipo': 'sin_relacion'},
            'inicial': {'cantidades': {'base': 'masica', 'datoIds': {'1': datum(model, owner + '.mass', mass, 'kg', 'inicial')}}},
            'termodinamica': {'tipo': 'supuesto', 'supuesto': 'fase_no_evaluada',
                              'motivo': 'One liquid phase of constant density; its thermodynamic state is not evaluated in this model'}})
    model['motores'].update(journals)
    return leer_modelo_comun(model)


class Recorder(Session):
    def q(self, expression):
        """Workbench identity, read from the source catalog: a respelled equal symbol has another hash."""
        if not hasattr(self, 'known'):
            self.known = {quantity: key for key, quantity in catalog(self.source, self.units).items()}
        return self.known[expression]

    def clone(self):
        other = super().clone()
        other.__class__ = type(self)
        return other

    def relation(self, left, right, reason, family='momentum', kind='constraint', **extra):
        return self.append('declare_relation', family, left=left if isinstance(left, str) else self.q(left), right=right, relationKind=kind, reason=reason, **extra)

    def substitute(self, row, relation, quantity, family='momentum', **extra):
        return self.append('substitute', family, sources=[row], relation=relation, symbol=quantity if isinstance(quantity, str) else self.q(quantity), **extra)

    def isolate(self, row, quantity, family='momentum'):
        return self.append('isolate', family, sources=[row], symbol=self.q(quantity))

    def positive(self, row, quantity, reason, family='momentum'):
        return self.append('declare_domain', family, sources=[row], symbol=quantity if isinstance(quantity, str) else self.q(quantity), domain='positive', reason=reason)


def author(mode='steady', data=DATA, network=NETWORK):
    """Record the network deduction. mode: steady, quasi_steady or inertial. Returns (session, rows)."""
    s = Recorder(source(data, network))
    out = {'path': {}, 'loss': {}, 'drive': {}, 'outlet': {}, 'rate': {}, 'zeroRate': {}, 'junction': {}, 'storage': {}, 'pressure': {}, 'level': {}, 'rise': {}, 'power': {}, 'mechanical': {},
           'massRate': {f'm__{owner}__1': f'matter.{owner}.1.stationary' for owner in (*network['paths'], *network['junctions'])}}
    def balance(family, owner, rate):
        return next(k for k in s.selected if k.startswith(f'{family}.{owner}.') and s.source.nodes[k].equation.lhs == rate and s.source.nodes[k].equation.rhs != 0)
    flow = {path: fn(f'q__{ports[0]}__1') for path, ports in network['paths'].items()}
    exit_flow = {path: fn(f'q__{ports[2]}__1') for path, ports in network['paths'].items()}
    pump, valve = data['pump']['path'], data['valve']['path']
    with s.batch():
        declare = lambda name, unit, family='momentum': s.append('declare_symbol', family, name=name, unit=unit)
        for place in data['elevation']:
            declare('elevation_' + place, 'm')
        for place in network['exterior']:
            declare('pressure_' + place, 'Pa')
        for place in network['junctions']:
            s.append('declare_function', 'momentum', name='pressure_' + place, unit='Pa', dependencies=[s.q(T)])
        for name, unit in [('shutoffRise', 'Pa'), ('linearDroop', 'Pa/(kg/s)'), ('quadraticDroop', 'Pa/(kg/s)^2'), ('pumpEfficiency', '1'),
                           ('openLoss', '1'), ('valveOpening', '1')]:
            declare(name, unit)
        # Matter: a filled fixed path or junction stores no mass, so its balance fixes one flow.
        for path in network['paths']:
            rate = sp.diff(fn(f'm__{path}__1'), T)
            row = s.substitute(balance('matter', path, rate), f'matter.{path}.1.stationary', rate, 'matter')
            out['outlet'][path] = s.isolate(row, exit_flow[path], 'matter')
        def through(row, owner, family='matter'):
            for path, ports in network['paths'].items():
                if ports[3] == owner:
                    row = s.substitute(row, out['outlet'][path], exit_flow[path], family)
            return row
        for owner in network['junctions']:
            rate = sp.diff(fn(f'm__{owner}__1'), T)
            out['junction'][owner] = through(s.substitute(balance('matter', owner, rate), f'matter.{owner}.1.stationary', rate, 'matter'), owner)
        for owner in network['storages']:
            out['storage'][owner] = through(balance('matter', owner, sp.diff(fn(f'm__{owner}__1'), T)), owner)
            # Hydrostatics of the inventory at the port elevation shared by the paths that meet there.
            out['pressure'][owner] = f'momentum.{owner}.storage.port-pressure'
            out['level'][owner] = [(symbol, s.relation(symbol, 'elevation_' + owner, reason, kind='definition')) for symbol, reason in [
                (constant('z_0__' + owner), 'The storage floor lies at the elevation of its ports'), (constant('z__' + owner), 'Every port of the storage is at its floor')]]
            for symbol in (constant('A_v__' + owner), constant('rho__' + owner)):
                s.positive(f'momentum.{owner}.storage.port-pressure', symbol, 'Positive section and density of the stored liquid')
        # Momentum: one deduced row per path.
        for path, (_, start, _, end) in network['paths'].items():
            F, rate = flow[path], sp.diff(flow[path], T)
            A, D, L, rho = (constant(name + '__' + path) for name in ('A', 'D', 'L', 'rho'))
            closure = f'momentum.{path}.path.darcy-weisbach'
            forward = s.positive(closure, F, 'Stated flow direction: from the inlet port to the outlet port')
            for symbol in (rho, D, L):
                s.positive(closure, symbol, 'Positive path geometry and density')
            s.relation(A, f'pi*{s.q(D)}^2/4', 'Definition: area of the circular section', kind='definition')
            loss = closure
            if data['path'][path]['darcy'] == 0:
                factor = s.relation(constant('f__' + path), '0', 'Distributed wall friction is negligible against the local loss', kind='constitutive')
                loss = s.substitute(loss, factor, constant('f__' + path))
            if path == valve:
                law = s.relation(constant('K__' + path), 'openLoss/valveOpening^2', 'Quadratic valve loss: the coefficient depends on the opening only',
                                 kind='constitutive', source=VALVE)
                s.append('declare_domain', 'momentum', sources=[law], symbol='valveOpening', domain='interval', lower='0.05', upper='1', lowerOpen=False,
                         upperOpen=False, endpointUnit='1', reason='Opening range of the recorded valve law')
                loss = s.substitute(loss, law, constant('K__' + path))
            # The one place where the direction enters: |F| = F on the recorded domain.
            row = s.substitute(f'momentum.{path}.path.pressure-form', loss, fn('loss__' + path), domains=[forward], applySigns=True)
            out['loss'][path] = loss
            if path == pump:
                drive = s.relation(fn('drive__' + path), f'shutoffRise-linearDroop*{s.q(F)}-quadraticDroop*{s.q(F)}^2',
                                   'Pressure rise of the pump as a function of its flow', kind='constitutive', source=PUMP)
                # With the forward direction this is the whole stated range: 0 < F <= F(zero of the curve).
                s.append('declare_domain', 'momentum', sources=[drive], symbol=s.q(fn('drive__' + path)), domain='nonnegative',
                         reason='The recorded characteristic holds between shut-off and the zero of its pressure rise')
            else:
                drive = s.relation(fn('drive__' + path), '0', 'No pressure drive on this path')
            out['drive'][path] = drive
            row = s.substitute(row, drive, fn('drive__' + path))
            for port, place in (('p1__', start), ('p2__', end)):
                port = fn(port + path)
                if place in network['storages']:
                    field = s.source.nodes[out['pressure'][place]].equation.lhs
                    row = s.substitute(row, s.relation(port, s.q(field), 'Continuous pressure at the port shared with the storage'), port)
                    row = s.substitute(row, out['pressure'][place], field)
                    for symbol, level in out['level'][place]:
                        row = s.substitute(row, level, symbol)
                else:
                    row = s.substitute(row, s.relation(port, 'pressure_' + place, 'Continuous pressure at the shared node; negligible node momentum storage'), port)
            for height, place in (('z1__', start), ('z2__', end)):
                height = constant(height + path)
                row = s.substitute(row, s.relation(height, 'elevation_' + place, 'The path end lies at the elevation of its node', kind='definition'), height)
            if mode == 'quasi_steady':
                row = s.append('apply_zero', 'momentum', sources=[row], symbol=s.q(rate),
                               reason='Quasi-steady flow: the inertial pressure (L/A) dF/dt is negligible against drive and losses')
                out['zeroRate'][path] = row + '.condition'
                out['path'][path] = row
            else:
                out['path'][path] = s.isolate(row, rate)
        if mode == 'inertial':
            # The junction pressure appears only in the rates: differentiate the junction mass balance and
            # substitute each deduced rate. The undifferentiated balance then fixes one inlet flow.
            for owner in network['junctions']:
                row = s.append('differentiate', 'matter', sources=[out['junction'][owner]], symbol=s.q(T))
                inlet = [p for p, ports in network['paths'].items() if ports[3] == owner]
                for path in [p for p, ports in network['paths'].items() if owner in (ports[1], ports[3])]:
                    row = s.substitute(row, out['path'][path], sp.diff(flow[path], T), 'matter')
                out['rate'][owner] = row
                out['dependent'] = {inlet[0]: s.isolate(out['junction'][owner], flow[inlet[0]], 'matter')}
        if network['energy']:
            powers(s, out, flow, network, pump)
            if mode != 'inertial':
                first_law(s, out, balance, flow, exit_flow, network, pump)
    return s, out


def powers(s, out, flow, network, pump):
    """Mechanical powers of the paths and the shaft work of the pump, one sign: positive into the liquid."""
    for path in network['paths']:
        name, F, rho = 'dissipation_' + path, s.q(flow[path]), s.q(constant('rho__' + path))
        s.append('declare_function', 'energy', name=name, unit='W', dependencies=[s.q(T)])
        out['power'][name] = s.relation(name, f'{F}*{s.q(fn("loss__" + path))}/{rho}', 'Definition: mechanical power converted to internal energy by the path loss', 'energy', 'definition')
        # Mechanical energy of the path: its own momentum row times F/rho, a shared operation and not a new balance.
        out['mechanical'][path] = s.append('multiply', 'momentum', sources=[f'momentum.{path}.path.pressure-form'], right=f'{F}/{rho}')
    F, rho, shaft = s.q(flow[pump]), s.q(constant('rho__' + pump)), fn('energy_viscous_rate__' + pump)
    s.append('declare_function', 'energy', name='hydraulicPower', unit='W', dependencies=[s.q(T)])
    out['power']['hydraulicPower'] = s.relation('hydraulicPower', f'{F}*{s.q(fn("drive__" + pump))}/{rho}', 'Definition: power of the pressure drive on the through-flow', 'energy', 'definition')
    out['shaft'] = s.relation(shaft, 'hydraulicPower/pumpEfficiency', 'Boundary shear work: the shaft crossing the boundary is its only moving part; positive into the liquid',
                              'energy', 'constitutive', source=EFFICIENCY)
    s.append('declare_domain', 'energy', sources=[out['shaft']], symbol='pumpEfficiency', domain='interval', lower='0', upper='1', lowerOpen=True,
             upperOpen=False, endpointUnit='1', reason='The shaft delivers at least the hydraulic power')


def first_law(s, out, balance, flow, exit_flow, network, pump):
    """Enthalpy along the network from each recorded first law (stationary regions, negligible kinetic energy)."""
    enthalpy = lambda stream: fn('energy_average_0__' + stream)
    s.append('declare_symbol', 'energy', name='supplyEnthalpy', unit='J/kg')
    for owner in network['energy']:
        rate = sp.diff(fn('U__' + owner), T)
        row = s.substitute(balance('energy', owner, rate), f'energy.{owner}.zero-total-rate', rate, 'energy')
        if owner in network['paths']:
            inlet, start, outlet, _ = network['paths'][owner]
            row = s.substitute(row, out['outlet'][owner], exit_flow[owner], 'energy')
            F, g, z1, z2 = (s.q(e) for e in (flow[owner], *(constant(n + '__' + owner) for n in ('g', 'z1', 'z2'))))
            weight = fn('energy_body_rate__' + owner)
            row = s.substitute(row, s.relation(weight, f'-{F}*{g}*({z2}-{z1})', 'Declared link, not deduced: work of uniform gravity on the through-flow, equal to the gravity term of the deduced mechanical energy row', 'energy'), weight, 'energy')
            shaft = fn('energy_viscous_rate__' + owner)
            work = out['shaft'] if owner == pump else s.relation(shaft, '0', 'No moving boundary part: every wall is at rest', 'energy')
            row = s.substitute(row, work, shaft, 'energy')
            if start in network['exterior']:
                s.relation(enthalpy(inlet), 'supplyEnthalpy', 'Declared specific enthalpy of the supply', 'energy', 'constitutive')
            out['rise'][outlet] = s.isolate(row, enthalpy(outlet), 'energy')
        else:
            inlet = [ports[2] for ports in network['paths'].values() if ports[3] == owner]
            outlets = [ports[0] for ports in network['paths'].values() if ports[1] == owner]
            for path, ports in network['paths'].items():
                if ports[3] == owner:
                    row = s.substitute(row, out['outlet'][path], exit_flow[path], 'energy')
                    # The junction mass balance: what enters is what leaves.
                    row = s.substitute(row, out['junction'][owner], flow[path], 'energy')
            for other in outlets[1:]:
                same = s.relation(enthalpy(other), s.q(enthalpy(outlets[0])), 'Uniform junction: every outlet draws the same state', 'energy', 'constitutive')
                row = s.substitute(row, same, enthalpy(other), 'energy')
            out['rise'][outlets[0]] = s.isolate(row, enthalpy(outlets[0]), 'energy')


def select(s, out, mode='steady', data=DATA, network=NETWORK):
    """Numerical selection of the recorded rows; data, seeds and bounds only."""
    model = copy.deepcopy(s.model)
    model['motores']['equationWorkbench'] = copy.deepcopy(s.definition)
    model = leer_modelo_comun(model)
    replayed = build(model)
    known = {**catalog(replayed.graph, replayed.units), **replayed.introduced}
    ids = {quantity: key for key, quantity in known.items()}
    q = ids.__getitem__
    paths = list(network['paths'])
    flows = {path: fn(f'q__{ports[0]}__1') for path, ports in network['paths'].items()}
    put = lambda key, value, unit: datum(model, key, value, unit)
    rebuilt = [(sp.diff(fn(name), T), row) for name, row in out['massRate'].items()]
    rebuilt += [(fn(f'm_total__{owner}'), f'matter.{owner}.total-definition') for owner in network['storages']]
    rebuilt += [(fn(f'q__{ports[2]}__1'), out['outlet'][path]) for path, ports in network['paths'].items()]
    rebuilt += [(fn('loss__' + path), out['loss'][path]) for path in paths] + [(fn('drive__' + data['pump']['path']), out['drive'][data['pump']['path']])]
    rebuilt += [(replayed.introduced[name], row) for name, row in out['power'].items()]
    if 'shaft' in out:
        rebuilt.append((fn('energy_viscous_rate__' + data['pump']['path']), out['shaft']))
    rebuilt += [(fn('energy_average_0__' + stream), row) for stream, row in out['rise'].items()]
    for owner, row in out['pressure'].items():
        rebuilt.append((replayed.graph.nodes[row].equation.lhs, row))
    rebuilt += [(sp.diff(flows[path], T), row) for path, row in out['zeroRate'].items()]
    rebuilt += [(flows[path], row) for path, row in out.get('dependent', {}).items()]
    pressure = {owner: replayed.introduced['pressure_' + owner] for owner in network['junctions']}
    inventory = {owner: fn(f'm__{owner}__1') for owner in network['storages']}
    level = [(quantity, out['storage'][owner]) for owner, quantity in inventory.items()]
    momentum_rows = [(flows[path], out['path'][path]) for path in paths if path not in out.get('dependent', {})]
    junction = [(pressure[owner], out['rate' if mode == 'inertial' else 'junction'][owner]) for owner in network['junctions']]
    states, algebraic = (level, momentum_rows + junction) if mode == 'quasi_steady' else (level + momentum_rows, junction)
    rows = lambda items: [{'quantityId': q(quantity), 'equationId': row} for quantity, row in items]
    parameters = {}
    bind = lambda quantity, key, value, unit: parameters.__setitem__(quantity if isinstance(quantity, str) else q(quantity), put(key, value, unit))
    intro = lambda name: q(replayed.introduced[name])
    for owner in (*paths, *network['storages']):
        bind(constant('rho__' + owner), 'medium.density', data['density'], 'kg/m3')
        bind(constant('g__' + owner), 'medium.gravity', data['gravity'], 'm/s2')
    for path in paths:
        given = data['path'][path]
        bind(constant('L__' + path), path + '.length', given['length'], 'm')
        bind(constant('D__' + path), path + '.diameter', given['diameter'], 'm')
        if given['darcy']:
            bind(constant('f__' + path), path + '.darcy', given['darcy'], '1')
        if path == data['valve']['path']:
            bind(intro('openLoss'), 'valve.openLoss', given['loss'], '1')
            bind(intro('valveOpening'), 'valve.opening', data['valve']['opening'], '1')
        else:
            bind(constant('K__' + path), path + '.loss', given['loss'], '1')
    for owner in network['storages']:
        bind(constant('A_v__' + owner), owner + '.section', data['section'], 'm2')
        bind(fn('p_r__' + owner), owner + '.surfacePressure', data['surfacePressure'], 'Pa')
    for place, height in data['elevation'].items():
        bind(intro('elevation_' + place), 'elevation.' + place, height, 'm')
    for place in network['exterior']:
        bind(intro('pressure_' + place), 'pressure.' + place, data[place + 'Pressure'], 'Pa')
    for name, field, unit in [('shutoffRise', 'shutoff', 'Pa'), ('linearDroop', 'linear', 'Pa/(kg/s)'), ('quadraticDroop', 'quadratic', 'Pa/(kg/s)^2'), ('pumpEfficiency', 'efficiency', '1')]:
        bind(intro(name), 'pump.' + field, data['pump'][field], unit)
    if 'supplyEnthalpy' in replayed.introduced:
        bind(intro('supplyEnthalpy'), 'supply.enthalpy', data['supplyEnthalpy'], 'J/kg')
    # Seeds, bounds and scales by dimension; the bounds are the declared operating window.
    level_shift = data['surfacePressure'] - 101325.
    window = {'kg/s': (1.5, .05, 12., 1.), 'Pa': (130000. + level_shift, 50000. + level_shift, 400000. + level_shift, 1e5), 'kg': (data['mass0'], 1., 400., 50.)}
    seeds = data.get('seeds', {})
    def settings(quantity, unit):
        seed, low, high, scale = window[unit]
        key = 'newton.' + str(quantity)
        return {'seedDataId': put(key + '.seed', seeds.get(str(quantity), seed), unit), 'lowerDataId': put(key + '.lower', low, unit),
                'upperDataId': put(key + '.upper', high, unit), 'scaleDataId': put(key + '.scale', scale, unit)}
    unit_of = {**{quantity: 'kg' for quantity in inventory.values()}, **{quantity: 'kg/s' for quantity in flows.values()}, **{quantity: 'Pa' for quantity in pressure.values()}}
    residual = lambda items, scale, unit: {row: put('residual.' + row, scale, unit) for _, row in items}
    selection = {'format': 'rage.derived-execution', 'version': 5 if mode == 'steady' else 4, 'sourceSignature': source_signature(model, replayed), 'timeId': q(T),
                 'states': rows(states), 'algebraic': rows(algebraic), 'parameters': parameters, 'reconstructions': rows(rebuilt),
                 'checks': [{'equationId': f'matter.{owner}.total', 'scaleDataId': put('scale.balance', 1. if mode == 'steady' else 10., 'kg/s' if mode == 'steady' else 'kg')} for owner in inventory]}
    solved = states + algebraic if mode == 'steady' else algebraic
    scales = {**(residual(level, 1., 'kg/s') if mode == 'steady' else {}), **residual(momentum_rows, 1. if mode == 'steady' else 1e4, 'kg/s^2' if mode == 'steady' else 'Pa')} if mode != 'inertial' else {}
    scales.update(residual(junction, 1., 'kg/s^2' if mode == 'inertial' else 'kg/s'))
    selection['nonlinear'] = {'variables': {q(quantity): settings(quantity, unit_of[quantity]) for quantity, _ in solved}, 'residualScales': scales,
                              'residualTolerance': 1e-10, 'stepTolerance': 1e-12, 'maxIterations': 30, 'maxBacktracks': 20}
    if mode == 'steady':
        selection.update(unknowns=[q(quantity) for quantity, _ in solved], invariants={})
        model['estudio'] = {'tipo': 'steady', 'version': 1, 'metodoSolicitado': 'damped_newton'}
    else:
        initial = {**{str(quantity): data['mass0'] for quantity in inventory.values()}, **data.get('initialFlows', {})}
        selection.update(initialValues={q(quantity): put('initial.' + str(quantity), initial[str(quantity)], unit_of[quantity]) for quantity, _ in states}, initialEquations=[],
                         dae={'driftTolerance': 1e-9, 'stateBounds': {q(quantity): {field: put('bound.' + str(quantity) + '.' + field, value, unit_of[quantity])
                              for field, value in zip(('lowerDataId', 'upperDataId'), window[unit_of[quantity]][1:3])} for quantity, _ in states}})
        model['estudio'] = {'tipo': 'temporal', 'tiempoId': datum(model, 'solve.tf', data['tf'], 's', 'estudio'), 'metodoSolicitado': 'bdf', 'muestras': 61,
                            'rtol': 1e-9, 'atol': {'cantidad': 1e-9, 'energia': 1e-6}}
    model['motores']['derivedExecution'] = selection
    model.update(id='hydraulic-network-' + mode.replace('_', '-'))
    return model
