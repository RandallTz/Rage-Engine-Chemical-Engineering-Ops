"""Shared-law author: a tank drains through a path whose friction and liquid properties come from providers (F6).

    tank --in--> [drainline] --out--> discharge

The friction factor is a law of the Reynolds number of the path, admitted only in its range; density and viscosity are
the laws of the declared component in the declared package at a declared temperature. Everything is recorded with the
journals of the families and the shared Model session. `steady` has an exterior reservoir in the place of the tank.

Fresh test source, never a product-library example.
"""
import copy
import math

import sympy as sp

import hydraulic_network_inputs as base
from hydraulic_network_inputs import T, constant, datum, fn, material, momentum, thermodynamics
from core.balances.friction_relations import LAWS, record_friction
from core.compilador.derived import source_signature
from core.mathematics.dimensions import catalog
from core.modelo import leer_modelo_comun
from core.modelo.equation_workbench import build
from core.modelo.operation_journal import replay
from core.termodinamica.liquid_properties import component_law, record_liquid_property

PATH, TANK, INLET, OUTLET = 'drainline', 'tank', 'in', 'out'
PACKAGE = 'unifac-dortmund-public'
DATA = {
    'temperature': 298.15, 'gravity': 9.81, 'length': 12., 'diameter': .02, 'loss': 3.,
    'top': 0., 'bottom': 0., 'section': .01, 'mass': 8., 'surfacePressure': 101325., 'dischargePressure': 101325.,
    'reservoirPressure': 111000., 'flow0': .2, 'tf': 80.,
    'friction': 'blasius', 'cas': '7732-18-5',
}
# Laminar case: ethanol in a narrow tube.
LAMINAR = {**DATA, 'friction': 'laminar', 'diameter': .004, 'length': 3., 'section': 2e-4, 'mass': .15, 'flow0': .002, 'tf': 60., 'loss': 0.,
           'cas': '64-17-5', 'reservoirPressure': 103500.}


def source(mode, data):
    model = {'formato': 'rage.modelo', 'version': 0, 'id': 'provider-path', 'nombre': 'Liquid path with property providers (test)',
             'componentes': [{'id': 1, 'nombre': 'Liquid', 'simbolo': 'L', 'identidadQuimica': {'cas': data['cas']}}],
             'termodinamica': {'paquetes': [{'id': 'package', 'modelo': {'id': PACKAGE, 'version': '1'}}]},
             'volumenes': [], 'corrientes': [], 'intercambios': [], 'datos': {}, 'matematico': None, 'estudio': None, 'motores': {}, 'procedencia': {'tipo': 'nuevo'}}
    for stream, a, b in ((INLET, None if mode == 'steady' else TANK, PATH), (OUTLET, PATH, None)):
        model['corrientes'].append({'id': stream, 'desde': a, 'hasta': b, 'componenteIds': [1], 'mecanismo': 'convectivo', 'constante': False,
                                    'materia': {'modo': 'por_componente', 'base': 'masica', 'caudalIds': {}}})
    journals = {key: {'format': f'rage.{name}-derivation', 'version': 1, 'volumes': {}} for key, name in [
        ('materialDerivation', 'material'), ('thermodynamicDerivation', 'thermodynamic'), ('momentumDerivation', 'momentum')]}
    def record(key, module, owner, actions):
        for action in actions:
            journals[key] = module.edit_journal(journals[key], owner, action if isinstance(action, dict) else {'kind': action})
    for owner in (PATH,) if mode == 'steady' else (PATH, TANK):
        record('materialDerivation', material, owner, base.STORED_MATTER if owner == TANK else base.FIXED_MATTER)
        record('thermodynamicDerivation', thermodynamics, owner, ('start', 'one_phase', 'no_phase_change', 'constant_density'))
        record('momentumDerivation', momentum, owner, ('start', *base.PATH_ACTIONS, {'kind': 'bind_ports', 'inletStreamId': INLET, 'outletStreamId': OUTLET}) if owner == PATH
               else ('start', *({'kind': 'set_assumption', 'name': flag, 'value': True} for flag in base.STORAGE_FLAGS)))
        medium = {k: v for k, v in replay(journals['thermodynamicDerivation']['volumes'][owner], thermodynamics.fundamental, thermodynamics.normalize)[-1].items() if k != 'closure'}
        mass = data['mass'] if owner == TANK else 1000 * data['length'] * math.pi * data['diameter']**2 / 4
        model['volumenes'].append({'id': owner, 'componenteIds': [1], 'balances': {'materia': owner == TANK, 'energia': False, 'momento': True},
            'supuestos': {'materia': material.replay_volume(journals['materialDerivation']['volumes'][owner])[-1], 'energia': {**base.energy.fundamental(), **medium}},
            'frontera': {'tipo': 'sin_relacion'},
            'inicial': {'cantidades': {'base': 'masica', 'datoIds': {'1': datum(model, owner + '.mass', mass, 'kg', 'inicial')}}},
            'termodinamica': {'tipo': 'supuesto', 'supuesto': 'fase_no_evaluada', 'motivo': 'One liquid phase of constant density'}})
    model['motores'].update(journals)
    return leer_modelo_comun(model)


def author(mode, data=DATA, without=(), edit=None):
    """Record the deduction. `without` leaves out recorded domains ('friction range', 'temperature range').

    `edit(kind, fields)` may change what is recorded for a provider law: the wrong copies of the tests."""
    s = base.Recorder(source(mode, data))
    out = {'reconstruct': [], 'constants': {}, 'laws': {}}
    keep = lambda quantity, row: out['reconstruct'].append((quantity, row))
    F, leaving = fn(f'q__{INLET}__1'), fn(f'q__{OUTLET}__1')
    closure = f'momentum.{PATH}.path.darcy-weisbach'
    A, D, L, rho, f = (constant(name + '__' + PATH) for name in ('A', 'D', 'L', 'rho', 'f'))
    def append(kind, family, **fields):
        if kind == 'declare_domain' and ('friction range' if family == 'momentum' else 'temperature range') in without:
            return None
        return s.append(kind, family, **(edit(kind, dict(fields)) if edit else fields))
    with s.batch():
        for name, unit in (('elevation_top', 'm'), ('elevation_bottom', 'm'), ('pressure_discharge', 'Pa'), ('temperature', 'K'), ('density', 'kg/m3'), ('viscosity', 'Pa*s')):
            s.append('declare_symbol', 'momentum' if unit in ('m', 'Pa') else 'thermodynamics', name=name, unit=unit)
        # Properties of the liquid of the declared package.
        for name in ('density', 'viscosity'):
            law = out['laws'][name] = component_law(name, s.model, 'package', 1)
            names = {}
            for role, value, unit in law.constants:
                names[role] = role + 'Constant'
                s.append('declare_symbol', 'thermodynamics', name=names[role], unit=unit)
                out['constants'][names[role]] = (value, unit)
            keep(name, record_liquid_property(append, law, name, names, 'temperature'))
        out['stationary'] = f'matter.{PATH}.1.stationary'
        balance = next(k for k in s.selected if k.startswith(f'matter.{PATH}.') and s.source.nodes[k].equation.lhs == sp.diff(fn(f'm__{PATH}__1'), T))
        row = s.substitute(balance, out['stationary'], sp.diff(fn(f'm__{PATH}__1'), T), 'matter')
        keep(sp.diff(fn(f'm__{PATH}__1'), T), out['stationary'])
        keep(leaving, s.isolate(row, leaving, 'matter'))
        # Reynolds number and friction of the path.
        keep(A, s.relation(A, f'pi*{s.q(D)}^2/4', 'Definition: area of the circular section', kind='definition'))
        for symbol in (D, L):
            s.positive(closure, symbol, 'Positive path geometry')
        s.append('declare_function', 'momentum', name='reynolds', unit='1', dependencies=[s.q(T)])
        law = out['laws']['friction'] = LAWS[data['friction']]
        s.append('declare_function', 'momentum', name='frictionFactor', unit='1', dependencies=[s.q(T)])
        number, factor = record_friction(append, law, 'frictionFactor', 'reynolds', s.q(F), s.q(D), 'viscosity')
        keep('reynolds', number); keep('frictionFactor', factor)
        link = s.relation(f, 'frictionFactor', 'The friction factor of the path is that of its Reynolds number', kind='constitutive')
        keep(f, link)
        keep(rho, s.relation(rho, 'density', 'The path carries the liquid of the package', kind='definition'))
        loss = fn('loss__' + PATH)
        keep(loss, closure)
        row = s.substitute(f'momentum.{PATH}.path.pressure-form', closure, loss)
        drive = fn('drive__' + PATH)
        zero = s.relation(drive, '0', 'No pressure drive on this path'); keep(drive, zero)
        row = s.substitute(row, zero, drive)
        for side, place in (('1__', 'top'), ('2__', 'bottom')):
            p, z = fn('p' + side + PATH), constant('z' + side + PATH)
            if place == 'top' and mode != 'steady':
                pressure = f'momentum.{TANK}.storage.port-pressure'
                field = s.source.nodes[pressure].equation.lhs
                link = s.relation(p, s.q(field), 'Continuous pressure at the port shared with the tank')
                row = s.substitute(s.substitute(row, link, p), pressure, field)
                for symbol in (constant('z_0__' + TANK), constant('z__' + TANK)):
                    floor = s.relation(symbol, 'elevation_top', 'The floor and the port of the tank are at the inlet of the path', kind='definition')
                    keep(symbol, floor); row = s.substitute(row, floor, symbol)
                s.positive(pressure, constant('A_v__' + TANK), 'Positive section of the tank')
                keep(constant('rho__' + TANK), s.relation(constant('rho__' + TANK), 'density', 'The tank holds the liquid of the package', kind='definition'))
                keep(fn('m_total__' + TANK), f'matter.{TANK}.total-definition')
                out['pressure'] = pressure
            else:
                if place == 'top':
                    s.append('declare_symbol', 'momentum', name='pressure_reservoir', unit='Pa')
                row = s.substitute(row, s.relation(p, 'pressure_reservoir' if place == 'top' else 'pressure_discharge', 'Pressure of the exterior liquid at the end of the path'), p)
            row = s.substitute(row, s.relation(z, 'elevation_' + place, 'Elevation of the end of the path', kind='definition'), z)
        out['flow'] = s.isolate(row, sp.diff(F, T))
        if mode != 'steady':
            s.positive(f'matter.{TANK}.total-definition', fn(f'm__{TANK}__1'), 'The tank holds liquid', 'matter')
            out['mass'] = next(k for k in s.selected if k.startswith(f'matter.{TANK}.') and s.source.nodes[k].equation.lhs == sp.diff(fn(f'm__{TANK}__1'), T))
    return s, out


def select(s, out, mode, data=DATA, constants=None):
    """Data, seeds and bounds. `constants` overrides the data of the provider laws (a wrong copy)."""
    model = copy.deepcopy(s.model)
    model['motores']['equationWorkbench'] = copy.deepcopy(s.definition)
    model = leer_modelo_comun(model)
    replayed = build(model)
    known, intro, parameters = {**catalog(replayed.graph, replayed.units), **replayed.introduced}, replayed.introduced, {}
    ids = {quantity: key for key, quantity in known.items()}
    q = lambda quantity: ids[intro[quantity]] if isinstance(quantity, str) else ids[quantity]
    bind = lambda quantity, key, value, unit: parameters.__setitem__(q(quantity), datum(model, key, value, unit))
    for name, unit in (('length', 'm'), ('diameter', 'm'), ('loss', '1')):
        bind(constant({'length': 'L__', 'diameter': 'D__', 'loss': 'K__'}[name] + PATH), 'path.' + name, data[name], unit)
    for owner in (PATH,) if mode == 'steady' else (PATH, TANK):
        bind(constant('g__' + owner), 'gravity', data['gravity'], 'm/s2')
    if mode == 'steady':
        bind('pressure_reservoir', 'reservoir.pressure', data['reservoirPressure'], 'Pa')
    else:
        bind(constant('A_v__' + TANK), 'tank.section', data['section'], 'm2')
        bind(fn('p_r__' + TANK), 'tank.surface', data['surfacePressure'], 'Pa')
    bind('elevation_top', 'elevation.top', data['top'], 'm')
    bind('elevation_bottom', 'elevation.bottom', data['bottom'], 'm')
    bind('pressure_discharge', 'discharge.pressure', data['dischargePressure'], 'Pa')
    bind('temperature', 'liquid.temperature', data['temperature'], 'K')
    for name, (value, unit) in out['constants'].items():
        bind(name, 'provider.' + name, (constants or {}).get(name, value), unit)
    rows = lambda items: [{'quantityId': q(quantity), 'equationId': row} for quantity, row in items]
    F = fn(f'q__{INLET}__1')
    rebuilt = list(out['reconstruct'])
    states = [(F, out['flow'])]
    if mode != 'steady':
        states.append((fn(f'm__{TANK}__1'), out['mass']))
        rebuilt.append((replayed.graph.nodes[out['pressure']].equation.lhs, out['pressure']))
    selection = {'format': 'rage.derived-execution', 'version': 5 if mode == 'steady' else 1, 'sourceSignature': source_signature(model, replayed), 'timeId': q(T),
                 'states': rows(states), 'parameters': parameters, 'reconstructions': rows(rebuilt), 'checks': []}
    if mode == 'steady':
        flow = data['flow0']
        settings = {field: datum(model, 'newton.' + field, value, 'kg/s') for field, value in zip(('seedDataId', 'lowerDataId', 'upperDataId', 'scaleDataId'), (flow, flow / 100, flow * 100, flow))}
        selection.update(algebraic=[], unknowns=[q(F)], invariants={}, nonlinear={'variables': {q(F): settings}, 'residualScales': {out['flow']: datum(model, 'residual', data['flow0'], 'kg/s^2')},
                         'residualTolerance': 1e-11, 'stepTolerance': 1e-12, 'maxIterations': 30, 'maxBacktracks': 20})
        model['estudio'] = {'tipo': 'steady', 'version': 1, 'metodoSolicitado': 'damped_newton'}
    else:
        selection.update(initialValues={q(F): datum(model, 'initial.flow', data['flow0'], 'kg/s'), q(fn(f'm__{TANK}__1')): datum(model, 'initial.mass', data['mass'], 'kg')}, initialEquations=[],
                         checks=[{'equationId': f'matter.{TANK}.total', 'scaleDataId': datum(model, 'scale.balance', data['mass'], 'kg')}])
        model['estudio'] = {'tipo': 'temporal', 'tiempoId': datum(model, 'solve.tf', data['tf'], 's', 'estudio'), 'metodoSolicitado': 'rk45', 'muestras': 61,
                            'rtol': 1e-9, 'atol': {'cantidad': 1e-10, 'energia': 1e-6}}
    model['motores']['derivedExecution'] = selection
    return model
