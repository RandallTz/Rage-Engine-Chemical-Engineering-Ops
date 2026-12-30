"""Shaft connections between flowsheet instances (F6): one shared speed per rigid shaft and one torque per end.

Two cases, each deduced through the shared journals and workbench, once in one document and once split:

- motor and pump. `drive` holds a rigid rotor with its motor curve and the lubricant film of its bearing; it owns the
  rotor equation and receives the load torque. `pump` is a filled, rigid, adiabatic water volume of a positive
  displacement pump: the received speed w sets the flow rho D w, and it returns the torque D (P - P_in) + c w.
  `single_pump` is the same system in one document.
- motor, rotor and brake. The document of rotor_dynamics_inputs in three instances: `gap` (the air gap of the motor,
  which returns the motor curve), `rotor` (the rigid rotor alone, with three received torques) and `brake` (the water
  brake and the bearing film immersed in it, two volumes that turn at one received speed).

Declared, not deduced: the torque laws, the displacement of the pump and the traction continuity between touching
surfaces. Fresh test sources, never product-library examples. Documents are cached under .tmp/shaft_connections.
"""
import copy
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import sympy as sp

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from core.balances import energy_derivation as energy, material_derivation as material  # noqa: E402
from core.compilador.derived import source_signature  # noqa: E402
from core.mathematics.dimensions import catalog  # noqa: E402
from core.modelo import leer_modelo_comun  # noqa: E402
from core.modelo.equation_workbench import build  # noqa: E402
from core.modelo.operation_journal import replay  # noqa: E402
from derived_closure_inputs import T, _datum  # noqa: E402
from flowsheet_work_inputs import BRAKE, ENERGY_ACTIONS, PREMISE, VISCOSITY_SOURCE, _through_flow, work_flowsheet  # noqa: E402
from jacketed_reactor_inputs import COOLANT_OUT, add_jacket_volume, jacket_shell, jacket_template  # noqa: E402
from rotor_dynamics_inputs import FILM, ROTOR, ROTOR_DATA, Author, rotor_journal  # noqa: E402

CACHE = ROOT / '.tmp' / 'shaft_connections'
SOURCES = ['tests/shaft_connection_inputs.py', 'tests/rotor_dynamics_inputs.py', 'tests/flowsheet_work_inputs.py', 'tests/jacketed_reactor_inputs.py',
           'tests/m1_acceptance.py', 'core/balances/rotor_reductions.py', 'core/balances/momentum_transport.py', 'core/balances/energy_equations.py']
PUMP, GAP = 'pump', 'gap'
# Motor of 0.5 N m at standstill and 150 1/s without load. The pump delivers 0.2 cm3/rad against 0.35 MPa (0.07 N m) with a
# viscous friction of 2 mN m s: about 77 1/s, 15 g/s and 12 W of friction, which heats the water by about 0.18 K.
PUMP_DATA = dict(Pj=4.5e5, Pin=101325., Tin=295., Tj0=295., mj0=.1, inertia=.02, stall=.5, noLoad=150., bearing=2e-4, omega0=20.,
                 displacement=2e-7, friction=2e-3, filmVolume=1e-6, tf=60.)
SPEED_REASON = 'Speed of the shaft that enters the control volume; set outside this equipment'
PUMP_PREMISE = {'kind': 'prescribed_flows', 'reason': 'Positive displacement: the received shaft speed sets the flow through the filled rigid volume, not a momentum balance of the water'}
of = lambda name, owner: sp.Function(name + '__' + owner)(T)
named_function = lambda name: sp.Function(name)(T)


def source(water=None, rotor=False, film=False, gap=False, data=PUMP_DATA, immersed=False):
    """The control volumes of one document with their matter, energy and momentum journals."""
    model = jacket_shell(data)
    if water:
        add_jacket_volume(model, data, water)
    matter = model['motores'].get('materialDerivation') or {'format': 'rage.material-derivation', 'version': 1, 'volumes': {}}
    recipes = {water: [a for a in ENERGY_ACTIONS if a != 'adiabatic' or not immersed],
               ROTOR: ['start', 'no_body_work', 'no_volume_source', 'adiabatic', 'integrate', 'reynolds', 'total'],
               FILM: ['start', 'pressure_stress', 'no_kinetic', 'no_body_work', 'no_volume_source', 'integrate', 'reynolds', 'total', 'no_accumulation'],
               GAP: ['start', 'pressure_stress', 'no_kinetic', 'no_body_work', 'adiabatic', 'integrate', 'reynolds', 'total', 'no_accumulation']}
    for owner in [name for name, present in ((ROTOR, rotor), (FILM, film), (GAP, gap)) if present]:
        for action in ('start', 'no_reaction', 'integrate', 'total', 'impermeable_remainder'):
            matter = material.edit_journal(matter, owner, {'kind': action})
        frontier = {'tipo': 'sin_relacion'} if owner == ROTOR else {'tipo': 'rigida', 'datoId': _datum(model, owner + '.volume', data['filmVolume'], 'm3', 'frontera')}
        reason = ('Solid body: its state enters only through its internal energy, which the adiabatic rigid rotation keeps constant' if owner == ROTOR
                  else 'Volume of negligible content: it stores no energy, so no caloric state is evaluated')
        model['volumenes'].append({'id': owner, 'componenteIds': [1], 'balances': {'materia': not water, 'energia': True, 'momento': owner == ROTOR},
                                   'supuestos': {'materia': material.replay_volume(matter['volumes'][owner])[-1]}, 'frontera': frontier,
                                   'inicial': {'tipo': 'por_datos'}, 'termodinamica': {'tipo': 'supuesto', 'supuesto': 'fase_no_evaluada', 'motivo': reason}})
    model['motores']['materialDerivation'] = matter
    first_law = {'format': energy.FORMAT, 'version': 1, 'volumes': {}}
    for volume in model['volumenes']:
        for action in recipes[volume['id']]:
            first_law = energy.edit_journal(first_law, volume['id'], {'kind': action})
        volume['supuestos'].setdefault('energia', {}).update(replay(first_law['volumes'][volume['id']], energy.fundamental, energy.normalize)[-1])
    model['motores']['energyDerivation'] = first_law
    if rotor:
        model['motores']['momentumDerivation'] = rotor_journal()
    return leer_modelo_comun(model)


class Deduction:
    """The recorded operations of the bodies of these models; `speed` is the speed of the rotor or the received one."""

    def __init__(self, model, rotor):
        self.author, self.out, self.states, self.rebuilt, self.symbols, self.functions = Author(model), {}, [], [], {}, {}
        self.speed = of('omega', ROTOR) if rotor else named_function('shaftSpeed')
        if not rotor:
            self.author.append('declare_function', 'energy', name='shaftSpeed', unit='1/s', dependencies=[self.q(T)])

    q = lambda self, expression: self.author.quantity(expression)
    first_law = lambda self, owner, inventory: next(k for k in self.author.selected if k.startswith('energy.' + owner + '.') and self.author.source.nodes[k].kind == 'balance'
                                                    and self.author.source.nodes[k].equation.lhs == sp.diff(of(inventory, owner), T))

    def symbol(self, name, key, value, unit, family='energy'):
        self.author.append('declare_symbol', family, name=name, unit=unit)
        self.symbols[name] = (key, value, unit)

    def law(self, torque, name, expression, reason, family='energy'):
        """A torque law: the contact torque of the rotor, or an authored function of time when the speed is received."""
        if torque is None:
            self.author.append('declare_function', family, name=name, unit='N*m', dependencies=[self.q(T)])
            torque = named_function(name)
        row = self.author.relation(self.q(torque), expression, reason, family, 'constitutive')
        self.rebuilt.append((str(torque), row))
        return torque, row

    def curve(self, torque, data, family='energy'):
        self.symbol('stallTorque', 'motor.stallTorque', data['stall'], 'N*m', family)
        self.symbol('noLoadSpeed', 'motor.noLoadSpeed', data['noLoad'], '1/s', family)
        return self.law(torque, 'motorTorque', f'stallTorque*(1-{self.q(self.speed)}/noLoadSpeed)',
                        'Straight-line motor torque curve between standstill and no-load speed; torque on the rotor', family)

    def bearing(self, torque, data, family='energy'):
        self.symbol('bearingCoefficient', 'bearing.coefficient', data['bearing'], 'N*m*s', family)
        found = self.law(torque, 'bearingTorque', f'bearingCoefficient*{self.q(self.speed)}',
                         'Viscous bearing friction proportional to the speed; torque that the rotor delivers to the film', family)
        self.author.append('declare_domain', family, sources=[found[1]], symbol='bearingCoefficient', domain='nonnegative', reason='Friction opposes the rotation')
        return found

    def rotor(self, laws):
        """The deduced rotor equation with the recorded torque laws; contact torques without a law stay as data."""
        row = 'momentum.' + ROTOR + '.rigid.rotor'
        for torque, relation in laws:
            row = self.author.substitute(row, relation, torque, 'momentum')
        self.author.append('declare_domain', 'momentum', sources=[row], symbol=self.q(of('J', ROTOR)), domain='positive', reason='A body with mass off the axis has a positive axial inertia')
        self.out['rotor'] = row
        self.states.append((f'omega__{ROTOR}(t)', row))

    def rotor_energy(self, internal):
        """First law of the rotor: with `internal`, less the mechanical-energy balance, so its own internal energy is integrated."""
        author, mechanical = self.author, 'momentum.' + ROTOR + '.mechanical.'
        total = self.first_law(ROTOR, 'E')
        self.rebuilt += [(f'energy_stress_rate__{ROTOR}(t)', mechanical + 'contact-power'), (f'rotor_energy__{ROTOR}(t)', mechanical + 'kinetic-energy')]
        if not internal:
            self.states.append((f'E__{ROTOR}(t)', author.substitute(total, mechanical + 'contact-power', of('energy_stress_rate', ROTOR), 'energy')))
            stored = author.append('isolate', 'energy', sources=[mechanical + 'total-energy'], symbol=self.q(of('U', ROTOR)))
            self.rebuilt.append((f'U__{ROTOR}(t)', stored))
            return
        split = author.substitute(total, mechanical + 'total-energy', of('E', ROTOR), 'energy')
        minus = author.append('multiply', 'energy', sources=[mechanical + 'power'], right='-1')
        thermal = author.substitute(author.append('combine', 'energy', sources=[split, minus]), mechanical + 'contact-power', of('energy_stress_rate', ROTOR), 'energy')
        self.states.append((f'U__{ROTOR}(t)', author.append('expand', 'energy', sources=[thermal])))     # every torque cancels: dU/dt = 0
        self.rebuilt.append((f'E__{ROTOR}(t)', mechanical + 'total-energy'))

    def power(self, owner, torque, body, sign=''):
        rate = of('energy_viscous_rate', owner)
        row = self.author.relation(self.q(rate), f'{sign}{self.q(torque)}*{self.q(self.speed)}',
                                   f'Traction continuity and no slip on the moving surface; the fixed walls do no work; positive into {body}', 'energy', 'constitutive')
        self.rebuilt.append((str(rate), row))
        return row

    def closed(self, owner, work, name):
        """A volume that stores no energy: its first law gives the heat or the source that balances the shaft work."""
        row = self.author.substitute(self.first_law(owner, 'U'), work, of('energy_viscous_rate', owner), 'energy')
        row = self.author.substitute(row, f'energy.{owner}.zero-total-rate', sp.diff(of('U', owner), T), 'energy')
        row = self.author.append('isolate', 'energy', sources=[row], symbol=self.q(of(name, owner)))
        self.states.append((f'U__{owner}(t)', f'energy.{owner}.zero-total-rate'))
        self.rebuilt.append((f'{name}__{owner}(t)', row))
        return row

    def water(self, owner, works, flow=None):
        out = _through_flow(self.author, owner, flow)
        self.states += [(f'm__{owner}__1(t)', out['mass'])]
        self.rebuilt += [(f'n_1__{owner}(t)', f'thermodynamics.{owner}.component-amount-1'), (f'm_total__{owner}(t)', f'matter.{owner}.total-definition'),
                         (f'q__{COOLANT_OUT}__1(t)', out['return']), (f'energy_average_0__{COOLANT_OUT}(t)', out['enthalpy.out'])]
        row = out['open']
        for relation, quantity in works():
            row = self.author.substitute(row, relation, quantity, 'energy')
        self.states.append((f'H__{owner}(t)', row))

    def displacement(self, data):
        """Displacement pump: the speed sets the flow, and the torque holds the pressure rise and the internal friction."""
        self.symbol('displacement', 'pump.displacement', data['displacement'], 'm^3', 'matter')
        flow = f"displacement*{self.q(self.speed)}*{self.q(of('phase_M', PUMP + '__L'))}/{self.q(of('phase_v', PUMP + '__L'))}"
        return flow, 'Positive displacement without leakage: volume per radian times speed, at the liquid density of the package'

    def pump(self, torque, data):
        def works():
            self.symbol('supplyPressure', PUMP + '.supplyPressure', data['Pin'], 'Pa')
            self.symbol('pumpFriction', 'pump.friction', data['friction'], 'N*m*s')
            load, law = self.law(torque, 'pumpTorque', f"displacement*({self.q(of('P', PUMP))}-supplyPressure)+pumpFriction*{self.q(self.speed)}",
                                 'Torque of a displacement pump: displacement times pressure rise plus viscous friction; delivered to the water', 'energy' if torque is None else 'momentum')
            self.load = load, law
            family = self.author.result.graph.nodes[law].family
            self.author.append('declare_domain', family, sources=[law], symbol='pumpFriction', domain='nonnegative', reason='Friction dissipates power')
            self.author.append('declare_domain', family, sources=[law], symbol=self.q(self.speed), domain='nonnegative', reason='The pump law holds for forward rotation only')
            return [(self.power(PUMP, load, 'the water'), of('energy_viscous_rate', PUMP))]
        self.water(PUMP, works, self.displacement(data))

    def drag(self, torque, data):
        """Torque of the F4 water brake with its fluidity law."""
        for name, key, field, unit in [('referenceViscosity', 'brake.mu0', 'mu0', 'Pa*s'), ('fluiditySlope', 'brake.b', 'b', '1/K'), ('fluidityCurvature', 'brake.c', 'c', '1/K^2'),
                                       ('referenceTemperature', 'brake.T0', 'T0', 'K'), ('rotorRadius', 'brake.R', 'R', 'm'), ('gapWidth', 'brake.delta', 'delta', 'm'), ('wettedArea', 'brake.area', 'area', 'm2')]:
            self.symbol(name, key, data[field], unit)
        self.author.append('declare_function', 'energy', name='liquidViscosity', unit='Pa*s', dependencies=[self.q(T)])
        rise = f"({self.q(of('T', BRAKE))}-referenceTemperature)"
        viscosity = self.author.append('declare_relation', 'energy', left='liquidViscosity', relationKind='constitutive', source=VISCOSITY_SOURCE,
                                       right=f'referenceViscosity/(1+fluiditySlope*{rise}+fluidityCurvature*{rise}^2)',
                                       reason='Viscosity of the liquid, with fluidity quadratic in temperature, at the uniform temperature of the volume')
        found = self.law(torque, 'brakeTorque', f'liquidViscosity*{self.q(self.speed)}*rotorRadius^2*wettedArea/gapWidth',
                         'Laminar Couette flow in a gap much thinner than the rotor radius: wall stress times radius over the wetted area; delivered to the liquid')
        for name in ('gapWidth', 'wettedArea'):
            self.author.append('declare_domain', 'energy', sources=[found[1]], symbol=name, domain='positive', reason='Positive geometry')
        self.author.append('declare_domain', 'energy', sources=[viscosity], symbol=self.q(named_function('liquidViscosity')), domain='positive', reason='A viscosity is positive')
        return found

    def finish(self, identity, name, data, template=None, torques=()):
        received = {torque: _datum(self.author.model, 'rotor.' + torque, .1, 'N*m') for torque in torques}
        speed = None if ROTOR in [v['id'] for v in self.author.model['volumenes']] else _datum(self.author.model, 'shaft.speed', 50., '1/s')
        if template:
            self.author.model['template'] = template
        solid = [v['id'] for v in self.author.model['volumenes'] if v['id'] in (ROTOR, FILM, GAP) and v['balances']['materia']]
        self.states += [(f'm__{owner}__1(t)', f'matter.{owner}.1.closed') for owner in solid]     # closed: a constant mass
        self.rebuilt += [(f'm_total__{owner}(t)', f'matter.{owner}.total-definition') for owner in solid]
        model, _, _ = self.author.finish({})
        replayed = build(model)
        quantities = {**catalog(replayed.graph, replayed.units), **replayed.introduced}
        named = lambda text: next(k for k, v in quantities.items() if str(v) == text)
        parameters = {named(key): _datum(model, *row) for key, row in self.symbols.items()}
        initial, owners = {}, [v['id'] for v in model['volumenes']]
        if ROTOR in owners:
            parameters[named(f'J__{ROTOR}(t)')] = _datum(model, 'rotor.inertia', data['inertia'], 'kg*m2')
            initial[named(f'omega__{ROTOR}(t)')] = _datum(model, 'rotor.initialSpeed', data['omega0'], '1/s')
            if any(text == f'U__{ROTOR}(t)' for text, _ in self.states):
                initial[named(f'U__{ROTOR}(t)')] = _datum(model, 'rotor.initialInternalEnergy', 0., 'J')
            else:
                initial[named(f'E__{ROTOR}(t)')] = _datum(model, 'rotor.initialTotalEnergy', data['inertia'] * data['omega0'] ** 2 / 2, 'J')
            parameters.update({named(f'{torque}__{ROTOR}(t)'): key for torque, key in received.items()})
        else:
            parameters[named('shaftSpeed(t)')] = speed
        initial.update({named(f'm__{owner}__1(t)'): _datum(model, owner + '.initialMass', 1. if owner == ROTOR else 1e-3, 'kg') for owner in solid})
        for owner in owners:
            if owner in (FILM, GAP):
                initial[named(f'U__{owner}(t)')] = _datum(model, owner + '.initialInternalEnergy', 0., 'J')
            elif owner != ROTOR:
                parameters[named(f'P__{owner}(t)')] = owner + '.pressure'
                initial.update({named(f'm__{owner}__1(t)'): owner + '.mass', named(f'T__{owner}(t)'): owner + '.temperature'})
                if 'coolantFlow' in data and owner == BRAKE:
                    parameters[named('throughFlow')] = _datum(model, 'service.flow', data['coolantFlow'], 'kg/s')
        selection = {'format': 'rage.derived-execution', 'version': 1, 'sourceSignature': None, 'timeId': named('t'),
                     'states': [{'quantityId': named(text), 'equationId': key} for text, key in self.states], 'parameters': parameters, 'initialValues': initial,
                     'initialEquations': [], 'reconstructions': [{'quantityId': named(text), 'equationId': key} for text, key in self.rebuilt], 'checks': []}
        model['estudio'] = {'tipo': 'temporal', 'tiempoId': _datum(model, 'solve.tf', data['tf'], 's', 'estudio'),
                            'metodoSolicitado': 'bdf', 'muestras': 601, 'rtol': 1e-11, 'atol': {'cantidad': 1e-9, 'energia': 1e-6}}
        model['motores']['derivedExecution'] = selection
        model.update(id=identity, nombre=name)
        selection['sourceSignature'] = source_signature(model, replayed)
        return leer_modelo_comun(model)


SHAFT = {'speed': {'unitSI': '1/s'}, 'torque': {'unitSI': 'N*m'}}


def received(identity, owner, direction='inlet'):
    """Port of a volume that receives the speed of the shaft and returns a torque."""
    return {'id': identity, 'volumeId': owner, 'direction': direction, 'kind': 'work', 'boundary': {'type': 'term', 'id': 'trabajo_viscoso'},
            'shaft': {'speed': 'shaft.speed'}, 'variables': copy.deepcopy(SHAFT)}


def contact(identity, torque, direction='outlet'):
    """Port of a rigid rotor at one of its contact torques."""
    return {'id': identity, 'volumeId': ROTOR, 'direction': direction, 'kind': 'work', 'boundary': {'type': 'torque', 'id': torque},
            'shaft': {'torque': 'rotor.' + torque}, 'variables': copy.deepcopy(SHAFT)}


def template(identity, ports, water=None, premise=None, rotor=False):
    value = jacket_template(water or 'none')
    value.update(id=identity, ports=[*(value['ports'][:2] if water else []), *ports])
    value['recipe']['journals'] = ['materialDerivation', 'energyDerivation', *(['momentumDerivation'] if rotor else []), *(['thermodynamicDerivation'] if water else []), 'equationWorkbench']
    if premise:
        value['momentumPremise'] = copy.deepcopy(premise)
    return value


def author_drive(data=PUMP_DATA):
    """Motor instance: rotor, motor curve and bearing film; the load torque is received through the shaft port."""
    d = Deduction(source(rotor=True, film=True, data=data), True)
    curve = d.curve(of('motor_torque', ROTOR), data, 'momentum')
    friction = d.bearing(of('bearing_torque', ROTOR), data, 'momentum')
    d.rotor([curve, friction])
    d.rotor_energy(internal=True)
    d.closed(FILM, d.power(FILM, of('bearing_torque', ROTOR), 'the film'), 'energy_heat_rate')
    return d.finish('motor-drive', 'Electric motor with its rotor and bearing (test)', data, template('motor-drive', [contact('shaft', 'fluid_torque')], rotor=True), ['fluid_torque'])


def author_pump(data=PUMP_DATA):
    d = Deduction(source(water=PUMP, data=data), False)
    d.pump(None, data)
    return d.finish('displacement-pump', 'Displacement pump driven by a shaft (test)', data, template('displacement-pump', [received('shaft', PUMP)], PUMP, PUMP_PREMISE))


def author_single_pump(data=PUMP_DATA):
    """Motor, rotor, bearing film and pump in one document."""
    d = Deduction(source(water=PUMP, rotor=True, film=True, data=data), True)
    d.pump(of('fluid_torque', ROTOR), data)
    curve = d.curve(of('motor_torque', ROTOR), data, 'momentum')
    friction = d.bearing(of('bearing_torque', ROTOR), data, 'momentum')
    d.rotor([curve, friction, d.load])
    d.rotor_energy(internal=True)
    d.closed(FILM, d.power(FILM, of('bearing_torque', ROTOR), 'the film'), 'energy_heat_rate')
    return d.finish('motor-pump', 'Motor and displacement pump in one document (test)', data)


def author_gap(data=ROTOR_DATA):
    """Motor alone: its air gap stores no energy, so the electric supply equals the shaft power that it delivers."""
    d = Deduction(source(gap=True, data=data), False)
    torque, _ = d.curve(None, data)
    d.closed(GAP, d.power(GAP, torque, 'the air gap, which delivers the motor torque', '-'), 'energy_source_rate')
    return d.finish('motor', 'Motor given by its torque curve (test)', data, template('motor', [received('shaft', GAP, 'outlet')], premise=PREMISE))


def author_rotor(data=ROTOR_DATA):
    """Rigid rotor alone; its three contact torques are received."""
    d = Deduction(source(rotor=True, data=data), True)
    d.rotor([])
    d.rotor_energy(internal=False)
    ports = [contact('coupling', 'motor_torque', 'inlet'), contact('working', 'fluid_torque'), contact('journal', 'bearing_torque')]
    return d.finish('rigid-rotor', 'Rigid rotor (test)', data, template('rigid-rotor', ports, rotor=True), ['motor_torque', 'fluid_torque', 'bearing_torque'])


def author_brake(data=ROTOR_DATA):
    """Water brake with the bearing film immersed in it; both turn at the received speed."""
    d = Deduction(source(water=BRAKE, film=True, data=data, immersed=True), False)
    friction, _ = d.bearing(None, data)
    lost = d.closed(FILM, d.power(FILM, friction, 'the film'), 'energy_heat_rate')

    def works():
        load, _ = d.drag(None, data)
        heat = d.author.relation(d.q(of('energy_heat_rate', BRAKE)), f"-{d.q(of('energy_heat_rate', FILM))}",
                                 'Immersed bearing: the heat that leaves the film enters the liquid; the casing is insulated', 'energy', 'constitutive')
        d.rebuilt.append((f'energy_heat_rate__{BRAKE}(t)', heat))
        return [(d.power(BRAKE, load, 'the liquid'), of('energy_viscous_rate', BRAKE)), (d.author.substitute(heat, lost, of('energy_heat_rate', FILM), 'energy'), of('energy_heat_rate', BRAKE))]
    d.water(BRAKE, works)
    ports = [received('working', BRAKE), received('journal', FILM)]
    return d.finish('water-brake', 'Water brake with an immersed bearing (test)', data, template('water-brake', ports, BRAKE, PREMISE))


AUTHORS = {'drive': author_drive, 'pump': author_pump, 'single_pump': author_single_pump, 'gap': author_gap, 'rotor': author_rotor, 'brake': author_brake}


def authored(name):
    """One recorded document, authored once per input revision."""
    digest = hashlib.sha256()
    for path in SOURCES:
        digest.update((ROOT / path).read_bytes())
    path = CACHE / f'{name}-{digest.hexdigest()[:16]}.json'
    if not path.exists():
        document = AUTHORS[name]()
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document, ensure_ascii=False), encoding='utf-8')
    return json.loads(path.read_text(encoding='utf-8'))


def shell(templates, instances, connections, exposures, tf=60., samples=601):
    from flowsheet_heat_inputs import _study_datum
    model = {'formato': 'rage.modelo', 'version': 0, 'id': 'shaft-flowsheet', 'nombre': 'Instances joined by a shaft (test)', 'componentes': [], 'termodinamica': {'paquetes': []},
             'volumenes': [], 'corrientes': [], 'intercambios': [], 'datos': {}, 'matematico': None, 'estudio': None, 'motores': {}, 'procedencia': {'tipo': 'nuevo'}}
    model['estudio'] = {'tipo': 'temporal', 'tiempoId': _study_datum(model, 'flowsheet.tf', tf, 's'), 'metodoSolicitado': 'bdf', 'muestras': samples,
                        'rtol': 1e-11, 'atol': {'cantidad': 1e-9, 'energia': 1e-6}}
    model['flowsheet'] = {'format': 'rage.flowsheet', 'version': 1, 'id': 'shaft', 'templates': copy.deepcopy(templates),
                          'instances': [{'id': i, 'template': t, 'data': {}} for i, t in instances],
                          'connections': connections, 'exposures': [{'id': (i + '-' + p).lower(), 'instance': i, 'port': p} for i, p in exposures], 'recycles': []}
    return model


def joined(identity, rotor, law, reverse=False):
    """A shaft from the rotor port to the law port, or drawn the other way."""
    ends = [dict(zip(('instance', 'port'), end)) for end in (rotor, law)]
    return {'id': identity, 'from': ends[reverse], 'to': ends[not reverse], 'work': {'law': 'from' if reverse else 'to'}}


def pump_flowsheet(reverse=False, **study):
    return shell({'drive': authored('drive'), 'pump': authored('pump')}, [('M', 'drive'), ('P', 'pump')],
                 [joined('shaft', ('M', 'shaft'), ('P', 'shaft'), reverse)], [('P', 'supply'), ('P', 'return')], **study)


def brake_flowsheet(reverse=False, **study):
    return shell({'motor': authored('gap'), 'rotor': authored('rotor'), 'brake': authored('brake')}, [('M', 'motor'), ('R', 'rotor'), ('B', 'brake')],
                 [joined('coupling', ('R', 'coupling'), ('M', 'shaft'), not reverse), joined('working', ('R', 'working'), ('B', 'working'), reverse),
                  joined('journal', ('R', 'journal'), ('B', 'journal'), reverse)], [('B', 'supply'), ('B', 'return')], **study)


# --- independent reference of the motor and pump (package enthalpy and density; no engine expression) ---

def pump_reference(times, data=PUMP_DATA):
    """DOP853 of (speed, water temperature, motor work, bearing heat), and the stationary point from closed torque balance."""
    from scipy.integrate import solve_ivp
    from scipy.interpolate import CubicSpline
    from scipy.optimize import brentq
    from core import mezclas
    from core.reactions.chemical_equilibrium import PackagePhase
    from flowsheet_work_inputs import water_enthalpy
    from jacketed_reactor_inputs import PACKAGE_ID, WATER
    h, _ = water_enthalpy()
    phase, one = PackagePhase(mezclas.Sistema(PACKAGE_ID, [WATER], solo_liquido=True), 'liquido', anchor='liquid'), np.array([1.])
    volume = (float(phase.mu(300., 3e5, one)[0]) - float(phase.mu(300., 2e5, one)[0])) / 1e5       # v = dmu/dP, constant in this package
    density = float(phase.sistema.M[0]) / volume
    grid = np.arange(290., 300.1, .5)
    outlet = CubicSpline(grid, [h(v, data['Pj']) for v in grid])
    inlet, head = h(data['Tin'], data['Pin']), data['displacement'] * (data['Pj'] - data['Pin'])
    motor = lambda w: data['stall'] * (1 - w / data['noLoad'])

    def rhs(_, y):
        w, T, _, _ = y
        load = head + data['friction'] * w
        return [(motor(w) - load - data['bearing'] * w) / data['inertia'],
                (density * data['displacement'] * w * (inlet - outlet(T)) + load * w) / (data['mj0'] * outlet(T, 1)), motor(w) * w, data['bearing'] * w * w]
    solution = solve_ivp(rhs, (0, float(times[-1])), [data['omega0'], data['Tj0'], 0., 0.], method='DOP853', rtol=1e-12, atol=[1e-12, 1e-11, 1e-9, 1e-9], t_eval=times)
    speed = (data['stall'] - head) / (data['stall'] / data['noLoad'] + data['friction'] + data['bearing'])
    rise = (head + data['friction'] * speed) / (density * data['displacement'])
    return solution.y, (speed, brentq(lambda T: inlet - outlet(T) + rise, 291., 299., xtol=1e-12)), density


if __name__ == '__main__':
    import time
    for key in sys.argv[1:] or AUTHORS:
        started = time.time()
        authored(key)
        print(key, 'authored in %.0f s' % (time.time() - started), flush=True)
