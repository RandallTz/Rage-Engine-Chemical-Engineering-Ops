"""Shared-law author: a constrained liquid network whose branches may flow in either direction (F6).

    upper --a1--> [supplyline] --a2--> (junction) --b1--> [middleline] --b2--> middle
                                              \\--c1--> [drainline] --c2--> discharge

The classical three-reservoir problem: the direction of the middle branch is not known in advance. The stream
arrows only orient the signs. Everything is recorded through the family journals and the shared Model session:

- friction is the journal's own signed closure, loss = r F |F|. No direction is recorded for a reversible path,
  so the magnitude stays in every row that is solved;
- transport is one declared constitutive law for every stream between two regions: it carries the state of the
  region it leaves. With F = (F + |F|)/2 + (F - |F|)/2 the law is one expression for both directions,
      F s = (F + |F|)/2 s_from + (F - |F|)/2 s_to ,
  and the stream property s itself, undefined at F = 0, never divides by F.

Two forms of the same network:
- `steady`: three exterior reservoirs, one component, first law of every path and of the junction;
- `quasi_steady` and `inertial`: `upper` and `middle` are open tanks with two components each, and the
  composition of each stream follows its direction.

Fresh test source, never a product-library example.
"""
import copy
import math

import sympy as sp

import hydraulic_network_inputs as base
from hydraulic_network_inputs import T, constant, datum, energy, fn, material, momentum, thermodynamics
from core.compilador.derived import source_signature
from core.mathematics.dimensions import _quantity_identity, catalog
from core.modelo import leer_modelo_comun
from core.modelo.equation_workbench import build
from core.modelo.operation_journal import replay

PATHS = {'supplyline': ('a1', 'upper', 'a2', 'junction'), 'middleline': ('b1', 'junction', 'b2', 'middle'),
         'drainline': ('c1', 'junction', 'c2', 'discharge')}
FORWARD = {'steady': (), 'inertial': (), 'quasi_steady': ('supplyline', 'drainline')}
DATA = {
    'density': 998., 'gravity': 9.81,
    'pressure': {'upper': 125000., 'middle': 110000., 'discharge': 101325.},
    'elevation': {'upper': 2., 'junction': 1., 'middle': 1.5, 'discharge': 0.},
    'enthalpy': {'upper': 84000., 'middle': 126000., 'discharge': 63000.},
    'path': {'supplyline': {'length': 8., 'diameter': .05, 'darcy': .02, 'loss': 2.},
             'middleline': {'length': 5., 'diameter': .04, 'darcy': .02, 'loss': 1.5},
             'drainline': {'length': 10., 'diameter': .04, 'darcy': .02, 'loss': 3.}},
    # Tanks of the dynamic forms: section [m2], component masses [kg]; the second component is dissolved.
    'section': {'upper': .06, 'middle': .05}, 'surfacePressure': 101325.,
    'mass': {'upper': (118.8, 1.2), 'middle': (28.5, 1.5)}, 'tf': 30.,
    'flow0': {'middleline': 1., 'drainline': 1.},
}


def components(mode):
    return (1,) if mode == 'steady' else (1, 2)


def tanks(mode):
    return () if mode == 'steady' else ('upper', 'middle')


def exterior(mode):
    return ('upper', 'middle', 'discharge') if mode == 'steady' else ('discharge',)


def source(mode, data=DATA):
    parts, stored, outside = components(mode), tanks(mode), exterior(mode)
    model = {'formato': 'rage.modelo', 'version': 0, 'id': 'reversing-network', 'nombre': 'Reversing liquid network (test)',
             'componentes': [{'id': i, 'nombre': ('Liquid', 'Dissolved tracer')[i - 1], 'simbolo': 'LS'[i - 1]} for i in parts],
             'termodinamica': {'paquetes': []}, 'volumenes': [], 'corrientes': [], 'intercambios': [], 'datos': {}, 'matematico': None,
             'estudio': None, 'motores': {}, 'procedencia': {'tipo': 'nuevo'}}
    region = lambda name: None if name in outside else name
    for path, (inlet, start, outlet, end) in PATHS.items():
        for stream, a, b in ((inlet, region(start), path), (outlet, path, region(end))):
            model['corrientes'].append({'id': stream, 'desde': a, 'hasta': b, 'componenteIds': list(parts), 'mecanismo': 'convectivo', 'constante': False,
                                        'materia': {'modo': 'por_componente', 'base': 'masica', 'caudalIds': {}}})
    journals = {key: {'format': f'rage.{name}-derivation', 'version': 1, 'volumes': {}} for key, name in [
        ('materialDerivation', 'material'), ('energyDerivation', 'energy'), ('thermodynamicDerivation', 'thermodynamic'), ('momentumDerivation', 'momentum')]}
    def record(key, module, owner, actions):
        for action in actions:
            journals[key] = module.edit_journal(journals[key], owner, action if isinstance(action, dict) else {'kind': action})
    for owner in (*PATHS, 'junction', *stored):
        record('materialDerivation', material, owner, base.STORED_MATTER if owner in stored else base.FIXED_MATTER)
        record('thermodynamicDerivation', thermodynamics, owner, ('start', 'one_phase', 'no_phase_change', 'constant_density'))
        if mode == 'steady':
            still = [] if owner in PATHS else ['no_body_work']
            record('energyDerivation', energy, owner, [a for a in base.ENERGY if a != 'fixed'] + ['no_viscous_work'] + still)
        if owner in PATHS:
            record('momentumDerivation', momentum, owner, ('start', *base.PATH_ACTIONS,
                   {'kind': 'bind_ports', 'inletStreamId': PATHS[owner][0], 'outletStreamId': PATHS[owner][2]}))
        elif owner in stored:
            record('momentumDerivation', momentum, owner, ('start', *({'kind': 'set_assumption', 'name': flag, 'value': True} for flag in base.STORAGE_FLAGS)))
        replayed = lambda key, module: replay(journals[key]['volumes'][owner], module.fundamental, module.normalize)[-1]
        state = energy.fundamental() if mode != 'steady' else replayed('energyDerivation', energy)
        medium = {k: v for k, v in replayed('thermodynamicDerivation', thermodynamics).items() if k != 'closure'}
        if owner in stored:
            masses = data['mass'][owner]
        else:
            path = data['path'].get(owner)
            total = data['density'] * (path['length'] * math.pi * path['diameter']**2 / 4 if path else 1e-3)
            masses = [total / len(parts)] * len(parts)
        model['volumenes'].append({'id': owner, 'componenteIds': list(parts),
            'balances': {'materia': owner not in PATHS, 'energia': False, 'momento': owner in PATHS or owner in stored},
            'supuestos': {'materia': material.replay_volume(journals['materialDerivation']['volumes'][owner])[-1], 'energia': {**state, **medium}},
            'frontera': {'tipo': 'sin_relacion'},
            'inicial': {'cantidades': {'base': 'masica', 'datoIds': {str(i): datum(model, f'{owner}.mass.{i}', masses[i - 1], 'kg', 'inicial') for i in parts}}},
            'termodinamica': {'tipo': 'supuesto', 'supuesto': 'fase_no_evaluada',
                              'motivo': 'One liquid phase of constant density; its thermodynamic state is not evaluated in this model'}})
    model['motores'].update(journals)
    return leer_modelo_comun(model)


class Recorder(base.Recorder):
    def q(self, expression):
        """Identity of a source quantity; name of a declared one; identity of the rate of a declared one."""
        try:
            return super().q(expression)
        except KeyError:
            return _quantity_identity(expression)[1] if isinstance(expression, sp.Derivative) else expression.func.__name__

    def multiply(self, row, factor, family):
        return self.append('multiply', family, sources=[row], right=factor)

    def combine(self, rows, family):
        return self.append('combine', family, sources=rows)


def carried(flow, start, end):
    """The donor law of one stream, for both directions, as text over workbench identities."""
    return f'(({flow}+abs({flow}))/2)*{start}+(({flow}-abs({flow}))/2)*{end}'


DONOR = 'Convective transport without diffusion: the stream carries the state of the region it leaves, whatever the sign of its flow'


def author(mode, data=DATA):
    """Record the deduction. Returns (session, rows)."""
    s = Recorder(source(mode, data))
    parts, stored, outside = components(mode), tanks(mode), exterior(mode)
    out = {'path': {}, 'loss': {}, 'pressure': {}, 'reconstruct': [], 'state': {}, 'floor': {}}
    keep = lambda quantity, row: out['reconstruct'].append((quantity, row))
    balance = lambda family, owner, rate: next(k for k in s.selected if k.startswith(f'{family}.{owner}.')
                                               and s.source.nodes[k].equation.lhs == rate and s.source.nodes[k].equation.rhs != 0)
    q = lambda stream, i: fn(f'q__{stream}__{i}')
    flow = {path: q(ports[0], 1) if len(parts) == 1 else fn('flow_' + path) for path, ports in PATHS.items()}
    with s.batch():
        F = {path: s.q(flow[path]) if len(parts) == 1 else 'flow_' + path for path in PATHS}
        for place in data['elevation']:
            s.append('declare_symbol', 'momentum', name='elevation_' + place, unit='m')
        for place in outside:
            s.append('declare_symbol', 'momentum', name='pressure_' + place, unit='Pa')
        s.append('declare_function', 'momentum', name='pressure_junction', unit='Pa', dependencies=[s.q(T)])
        matter = {(owner, i): balance('matter', owner, sp.diff(fn(f'm__{owner}__{i}'), T)) for owner in (*PATHS, 'junction', *stored) for i in parts}
        stationary = lambda row, owner, i: s.substitute(row, f'matter.{owner}.{i}.stationary', sp.diff(fn(f'm__{owner}__{i}'), T), 'matter')
        leaving = {}
        for path, (inlet, _, outlet, _) in PATHS.items():
            for i in parts:
                leaving[outlet, i] = s.isolate(stationary(matter[path, i], path, i), q(outlet, i), 'matter')
                keep(q(outlet, i), leaving[outlet, i])
                keep(sp.diff(fn(f'm__{path}__{i}'), T), f'matter.{path}.{i}.stationary')
        for i in parts:
            keep(sp.diff(fn(f'm__junction__{i}'), T), f'matter.junction.{i}.stationary')
        total = split = rate = {}
        if len(parts) == 2:
            total, split, rate = species(s, out, matter, stationary, leaving, F, flow, q, stored, keep)
        else:
            row = stationary(matter['junction', 1], 'junction', 1)
            for path, ports in PATHS.items():
                if ports[3] == 'junction':
                    row = s.substitute(row, leaving[ports[2], 1], q(ports[2], 1), 'matter')
            out['junction'] = row
        for owner in stored:
            pressure = f'momentum.{owner}.storage.port-pressure'
            out['floor'][owner] = floor = {}
            for symbol, reason in [(constant('z_0__' + owner), 'The storage floor lies at the elevation of its ports'), (constant('z__' + owner), 'Every port of the storage is at its floor')]:
                floor[symbol] = s.relation(symbol, 'elevation_' + owner, reason, kind='definition')
                keep(symbol, floor[symbol])
            for symbol in (constant('A_v__' + owner), constant('rho__' + owner)):
                s.positive(f'momentum.{owner}.storage.port-pressure', symbol, 'Positive section and density of the stored liquid')
            out['pressure'][owner] = pressure
            keep(fn('m_total__' + owner), f'matter.{owner}.total-definition')
        for path, (inlet, start, outlet, end) in PATHS.items():
            momentum_row(s, out, path, start, end, mode, flow[path], F[path], split.get(path), rate.get(path), q(inlet, 1), stored, keep)
        if mode == 'inertial':
            # The junction pressure appears only in the rates: differentiate the junction balance, substitute each deduced rate.
            row = s.append('differentiate', 'matter', sources=[out['junction']], symbol=s.q(T))
            for path in PATHS:
                row = s.substitute(row, out['path'][path], sp.diff(flow[path], T), 'matter')
            out['junctionRate'] = row
            keep(flow['supplyline'], s.isolate(out['junction'], flow['supplyline'], 'matter'))
        for path in PATHS:
            name, rho = 'dissipation_' + path, s.q(constant('rho__' + path))
            s.append('declare_function', 'energy', name=name, unit='W', dependencies=[s.q(T)])
            keep(fn(name), s.relation(name, f'{F[path]}*{s.q(fn("loss__" + path))}/{rho}', 'Definition: mechanical power converted to internal energy by the path loss', 'energy', 'definition'))
        if mode == 'steady':
            first_law(s, balance, flow, F, leaving, keep)
    out['flow'] = flow
    return s, out


def species(s, out, matter, stationary, leaving, F, flow, q, stored, keep):
    """Component flows of every path from its direction, and the balances they enter."""
    total, split, rate, carriedBy = {}, {}, {}, {}
    fraction = lambda owner, i: f'fraction_{owner}_{i}'
    for path in PATHS:
        s.append('declare_function', 'matter', name='flow_' + path, unit='kg/s', dependencies=[s.q(T)])
    rest = {}
    s.append('declare_symbol', 'matter', name='dischargeFraction', unit='1')
    for owner in (*stored, 'junction', 'discharge'):
        for i in (1, 2):
            s.append('declare_function', 'matter', name=fraction(owner, i), unit='1', dependencies=[s.q(T)])
        rest[owner] = s.relation(fraction(owner, 1), f'1-{fraction(owner, 2)}', 'Definition: the mass fractions of a mixture add to one', 'matter', 'definition')
        keep(fn(fraction(owner, 1)), rest[owner])
    for owner in stored:
        m = [s.q(fn(f'm__{owner}__{i}')) for i in (1, 2)]
        row = s.relation(fraction(owner, 2), f'{m[1]}/({m[0]}+{m[1]})', 'Definition: mass fraction of the uniform tank', 'matter', 'definition')
        s.positive(row, s.q(fn(f'm__{owner}__1')), 'The liquid is present in the tank: a dry tank has no composition and no level', 'matter')
        keep(fn(fraction(owner, 2)), row)
    keep(fn(fraction('discharge', 2)), s.relation(fraction('discharge', 2), 'dischargeFraction', 'Declared composition of the exterior liquid at the discharge', 'matter', 'constitutive'))
    for path, (inlet, start, _, end) in PATHS.items():
        for i in (1, 2):
            carriedBy[path, i] = s.relation(q(inlet, i), carried(F[path], fraction(start, i), fraction(end, i)), DONOR, 'matter', 'constitutive')
        row = s.combine([carriedBy[path, 1], carriedBy[path, 2]], 'matter')
        for owner in (start, end):
            row = s.substitute(row, rest[owner], fn(fraction(owner, 1)), 'matter')
        total[path] = s.append('expand', 'matter', sources=[row])          # q_1 + q_2 = F in both directions
        split[path] = s.isolate(total[path], q(inlet, 1), 'matter')
        change = s.append('differentiate', 'matter', sources=[total[path]], symbol=s.q(T))
        rate[path] = s.isolate(change, sp.diff(q(inlet, 1), T), 'matter')
        keep(q(inlet, 1), split[path])
        keep(q(inlet, 2), carriedBy[path, 2])
    def closed(row, owner, i):
        for path, (inlet, start, outlet, end) in PATHS.items():
            if end == owner:
                row = s.substitute(row, leaving[outlet, i], q(outlet, i), 'matter')
            if owner in (start, end):
                row = s.substitute(row, carriedBy[path, i], q(inlet, i), 'matter')
        return row
    mixing = stationary(matter['junction', 2], 'junction', 2)
    keep(fn(fraction('junction', 2)), s.isolate(closed(mixing, 'junction', 2), fn(fraction('junction', 2)), 'matter'))
    # Total mass of the junction: the sum of its component balances, with q_1 + q_2 = F on every path.
    row = s.combine([stationary(matter['junction', i], 'junction', i) for i in (1, 2)], 'matter')
    for path, (inlet, _, outlet, end) in PATHS.items():
        if end == 'junction':
            for i in (1, 2):
                row = s.substitute(row, leaving[outlet, i], q(outlet, i), 'matter')
        row = s.substitute(row, split[path], q(inlet, 1), 'matter')
    out['junction'] = row
    for owner in stored:
        for i in (1, 2):
            out['state'][fn(f'm__{owner}__{i}')] = closed(matter[owner, i], owner, i)
    return total, split, rate


def momentum_row(s, out, path, start, end, mode, flow, F, split, rate, port, stored, keep):
    closure, pressure_form = f'momentum.{path}.path.darcy-weisbach', f'momentum.{path}.path.pressure-form'
    A, D, L, rho = (constant(name + '__' + path) for name in ('A', 'D', 'L', 'rho'))
    keep(A, s.relation(A, f'pi*{s.q(D)}^2/4', 'Definition: area of the circular section', kind='definition'))
    for symbol in (rho, D, L):
        s.positive(closure, symbol, 'Positive path geometry and density')
    loss, row = closure, pressure_form
    if split:
        loss = s.substitute(loss, split, port)
        row = s.substitute(row, rate, sp.diff(port, T))
    keep(fn('loss__' + path), loss)
    if path in FORWARD[mode]:
        forward = s.positive(loss, F, 'Stated direction of this path; the other paths may reverse')
        row = s.substitute(row, loss, fn('loss__' + path), domains=[forward], applySigns=True)
    else:
        row = s.substitute(row, loss, fn('loss__' + path))
    drive = s.relation(fn('drive__' + path), '0', 'No pressure drive on this path')
    keep(fn('drive__' + path), drive)
    row = s.substitute(row, drive, fn('drive__' + path))
    for side, place in (('1__', start), ('2__', end)):
        p, z = fn('p' + side + path), constant('z' + side + path)
        if place in stored:
            field = s.source.nodes[f'momentum.{place}.storage.port-pressure'].equation.lhs
            row = s.substitute(row, s.relation(p, s.q(field), 'Continuous pressure at the port shared with the storage'), p)
            row = s.substitute(row, out['pressure'][place], field)
            for symbol, relation in out['floor'][place].items():
                row = s.substitute(row, relation, symbol)
        else:
            row = s.substitute(row, s.relation(p, 'pressure_' + place, 'Continuous pressure at the shared node; negligible node momentum storage'), p)
        row = s.substitute(row, s.relation(z, 'elevation_' + place, 'The path end lies at the elevation of its node', kind='definition'), z)
    if mode == 'quasi_steady':
        change = sp.diff(flow, T)
        row = s.append('apply_zero', 'momentum', sources=[row], symbol=s.q(change),
                       reason='Quasi-steady flow: the inertial pressure (L/A) dF/dt is negligible against drive and losses')
        keep(change, row + '.condition')
        out['path'][path] = row
    else:
        out['path'][path] = s.isolate(row, sp.diff(flow, T))


def first_law(s, balance, flow, F, leaving, keep):
    """Enthalpy of every path and of the junction from their first laws, for either sign of each flow."""
    state = lambda place: 'enthalpy_' + place
    for place in ('upper', 'middle', 'discharge'):
        s.append('declare_symbol', 'energy', name=state(place), unit='J/kg')
    for place in (*PATHS, 'junction'):
        s.append('declare_function', 'energy', name=state(place), unit='J/kg', dependencies=[s.q(T)])
    donor, minus = {}, {}
    for path, (inlet, start, outlet, end) in PATHS.items():
        for stream, a, b in ((inlet, start, path), (outlet, path, end)):
            average = s.q(fn('energy_average_0__' + stream))
            donor[stream] = s.relation(f'{F[path]}*{average}', carried(F[path], state(a), state(b)), DONOR, 'energy', 'constitutive')
            minus[stream] = s.multiply(donor[stream], '-1', 'energy')
            # The enthalpy that crosses the section is an output only; it is undefined where the flow vanishes.
            keep(fn('energy_average_0__' + stream), s.isolate(donor[stream], fn('energy_average_0__' + stream), 'energy'))
    row, solved = {}, {}
    for owner in (*PATHS, 'junction'):
        rate = sp.diff(fn('U__' + owner), T)
        current = s.substitute(balance('energy', owner, rate), f'energy.{owner}.zero-total-rate', rate, 'energy')
        keep(rate, f'energy.{owner}.zero-total-rate')
        entering, exits = [], []
        for path, (inlet, start, outlet, end) in PATHS.items():
            if owner == path or end == owner:
                current = s.substitute(current, leaving[outlet, 1], fn(f'q__{outlet}__1'), 'energy')
            entering += [inlet] if owner == path else [outlet] if end == owner else []
            exits += [outlet] if owner == path else [inlet] if start == owner else []
        if owner in PATHS:
            g, z1, z2 = (s.q(constant(n + '__' + owner)) for n in ('g', 'z1', 'z2'))
            weight = fn('energy_body_rate__' + owner)
            link = s.relation(weight, f'-{F[owner]}*{g}*({z2}-{z1})', 'Declared link, not deduced (finding F6-H1): work of uniform gravity on the through-flow', 'energy')
            current = s.substitute(current, link, weight, 'energy')
            keep(weight, link)
        # Each product F h of a stream is replaced by adding its donor law: no division by a flow that may vanish.
        row[owner] = s.combine([current, *(donor[x] for x in entering), *(minus[x] for x in exits)], 'energy')
    for path in PATHS:
        solved[path] = s.isolate(row[path], fn(state(path)), 'energy')
    mixed = row['junction']
    for path in PATHS:
        mixed = s.substitute(mixed, solved[path], fn(state(path)), 'energy')
        keep(fn(state(path)), solved[path])
    keep(fn(state('junction')), s.isolate(mixed, fn(state('junction')), 'energy'))


def select(s, out, mode, data=DATA):
    """Numerical selection of the recorded rows: data, seeds and bounds only. The seeds do not know the directions."""
    model = copy.deepcopy(s.model)
    model['motores']['equationWorkbench'] = copy.deepcopy(s.definition)
    model = leer_modelo_comun(model)
    replayed = build(model)
    known = {**catalog(replayed.graph, replayed.units), **replayed.introduced}
    ids = {quantity: key for key, quantity in known.items()}
    q, intro, parameters = ids.__getitem__, replayed.introduced, {}
    bind = lambda quantity, key, value, unit: parameters.__setitem__(q(quantity), datum(model, key, value, unit))
    for owner in (*PATHS, *tanks(mode)):
        bind(constant('rho__' + owner), 'medium.density', data['density'], 'kg/m3')
        bind(constant('g__' + owner), 'medium.gravity', data['gravity'], 'm/s2')
    for path, given in data['path'].items():
        for name, field, unit in (('L', 'length', 'm'), ('D', 'diameter', 'm'), ('f', 'darcy', '1'), ('K', 'loss', '1')):
            bind(constant(name + '__' + path), path + '.' + field, given[field], unit)
    for owner in tanks(mode):
        bind(constant('A_v__' + owner), owner + '.section', data['section'][owner], 'm2')
        bind(fn('p_r__' + owner), 'surface.pressure', data['surfacePressure'], 'Pa')
    for place, height in data['elevation'].items():
        bind(intro['elevation_' + place], 'elevation.' + place, height, 'm')
    for place in exterior(mode):
        bind(intro['pressure_' + place], 'pressure.' + place, data['pressure'][place], 'Pa')
        if mode == 'steady':
            bind(intro['enthalpy_' + place], 'enthalpy.' + place, data['enthalpy'][place], 'J/kg')
    if mode != 'steady':
        bind(intro['dischargeFraction'], 'discharge.fraction', 0., '1')
    flow, junction = out['flow'], intro['pressure_junction']
    window = {'kg/s': (1., -20., 20., 1.), 'Pa': (110000., 50000., 400000., 1e5), 'kg': (0., 1e-3, 400., 50.)}
    if mode == 'quasi_steady':
        window['forward'] = (1., .05, 20., 1.)
    def limits(quantity, unit):
        path = next((p for p, f in flow.items() if f == quantity), None)
        return window['forward' if path in FORWARD[mode] else unit]
    def settings(quantity, unit):
        key = 'newton.' + str(quantity)
        return {field: datum(model, key + '.' + field, value, unit) for field, value in zip(('seedDataId', 'lowerDataId', 'upperDataId', 'scaleDataId'), limits(quantity, unit))}
    rows = lambda items: [{'quantityId': q(quantity), 'equationId': row} for quantity, row in items]
    path_rows = [(flow[p], out['path'][p]) for p in PATHS if not (mode == 'inertial' and p == 'supplyline')]
    pressure = [(junction, out['junctionRate' if mode == 'inertial' else 'junction'])]
    level = list(out['state'].items())
    states = path_rows if mode == 'steady' else level + (path_rows if mode == 'inertial' else [])
    algebraic = pressure if mode != 'quasi_steady' else path_rows + pressure
    rebuilt = [*out['reconstruct'], *((replayed.graph.nodes[row].equation.lhs, row) for row in out['pressure'].values())]
    selection = {'format': 'rage.derived-execution', 'version': 5 if mode == 'steady' else 4, 'sourceSignature': source_signature(model, replayed), 'timeId': q(T),
                 'states': rows(states), 'algebraic': rows(algebraic), 'parameters': parameters, 'reconstructions': rows(rebuilt),
                 'checks': [{'equationId': f'matter.{owner}.total', 'scaleDataId': datum(model, 'scale.balance', 10., 'kg')} for owner in tanks(mode)]}
    unit_of = lambda quantity: 'Pa' if quantity == junction else 'kg' if quantity in out['state'] else 'kg/s'
    solved = states + algebraic if mode == 'steady' else algebraic
    scale = lambda row, value, unit: datum(model, 'residual.' + row, value, unit)
    scales = {row: scale(row, 1., 'kg/s^2') for _, row in path_rows} if mode == 'steady' else {row: scale(row, 1e4, 'Pa') for _, row in path_rows} if mode == 'quasi_steady' else {}
    scales[pressure[0][1]] = scale(pressure[0][1], 1., 'kg/s^2' if mode == 'inertial' else 'kg/s')
    selection['nonlinear'] = {'variables': {q(quantity): settings(quantity, unit_of(quantity)) for quantity, _ in solved}, 'residualScales': scales,
                              'residualTolerance': 1e-10, 'stepTolerance': 1e-12, 'maxIterations': 30, 'maxBacktracks': 20}
    if mode == 'steady':
        selection.update(unknowns=[q(quantity) for quantity, _ in solved], invariants={})
        model['estudio'] = {'tipo': 'steady', 'version': 1, 'metodoSolicitado': 'damped_newton'}
    else:
        initial = {fn(f'm__{owner}__{i}'): data['mass'][owner][i - 1] for owner in tanks(mode) for i in (1, 2)}
        initial.update({flow[p]: value for p, value in data['flow0'].items()})
        selection.update(initialValues={q(quantity): datum(model, 'initial.' + str(quantity), initial[quantity], unit_of(quantity)) for quantity, _ in states}, initialEquations=[],
                         dae={'driftTolerance': 1e-9, 'stateBounds': {q(quantity): {field: datum(model, f'bound.{quantity}.{field}', value, unit_of(quantity))
                              for field, value in zip(('lowerDataId', 'upperDataId'), limits(quantity, unit_of(quantity))[1:3])} for quantity, _ in states}})
        model['estudio'] = {'tipo': 'temporal', 'tiempoId': datum(model, 'solve.tf', data['tf'], 's', 'estudio'), 'metodoSolicitado': 'bdf', 'muestras': 121,
                            'rtol': 1e-9, 'atol': {'cantidad': 1e-9, 'energia': 1e-6}}
    model['motores']['derivedExecution'] = selection
    model.update(id='reversing-network-' + mode.replace('_', '-'))
    return model
