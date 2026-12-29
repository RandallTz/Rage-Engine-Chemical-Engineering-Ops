"""Electric motor with a winding that heats, and its rigid rotor (F6 winding heat).

Two control volumes, each deduced from its fundamental laws through the shared journals and workbench:

- `rotor`: the rigid rotor of rotor_dynamics_inputs, J domega/dt = tau_motor - tau_f - tau_bearing.
- `winding`: the copper of the motor, a closed volume. Its first law keeps the volumetric source, which is the
  electromagnetic power given to the conductor, and the work of the traction on the rotor.

Declared, not deduced: the circuit law V = R I + e, the back voltage e = k omega and the torque tau = k I with
one constant k, V I as the electromagnetic power (Poynting's theorem without stored field energy), the constant
heat capacity of the copper, the heat transfer to the surroundings and the linear friction of the driven machine.

Deduced with recorded operations: V I - omega tau = R I^2 and, from the first law, dU/dt = R I^2 + Q.

Fresh test source, never a product-library example.
"""
import numpy as np
import sympy as sp

from core.balances import energy_derivation as energy, material_derivation as material
from core.compilador.derived import source_signature
from core.mathematics.dimensions import catalog
from core.modelo import leer_modelo_comun
from core.modelo.equation_workbench import build
from core.modelo.operation_journal import replay
from derived_closure_inputs import T, _datum
from rotor_dynamics_inputs import ROTOR, Author, rotor_journal

WINDING = 'winding'
# A 24 V motor of 0.8 ohm and 0.11 N m/A: 218 1/s without load. It starts from rest at 30 A, 720 W of heat.
DATA = {'supply': 24., 'resistance': .8, 'constant': .11, 'inertia': .02, 'fan': 1.5e-3, 'bearing': 2e-4,
        'capacity': 390., 'exchange': 2.5, 'ambient': 293.15, 'reference': 273.15, 'temperature0': 293.15, 'omega0': 0., 'tf': 20.}
SYMBOLS = {'supplyVoltage': ('motor.voltage', 'supply', 'V'), 'windingResistance': ('motor.resistance', 'resistance', 'ohm'),
           'torqueConstant': ('motor.constant', 'constant', 'N*m/A'), 'fanCoefficient': ('fan.coefficient', 'fan', 'N*m*s'),
           'bearingCoefficient': ('bearing.coefficient', 'bearing', 'N*m*s'), 'copperCapacity': ('winding.capacity', 'capacity', 'J/K'),
           'heatExchange': ('winding.exchange', 'exchange', 'W/K'), 'ambientTemperature': ('ambient.temperature', 'ambient', 'K'),
           'referenceTemperature': ('winding.reference', 'reference', 'K')}
FUNCTIONS = {'windingVoltage': 'V', 'windingCurrent': 'A', 'backVoltage': 'V', 'windingTemperature': 'K', 'shaftPower': 'W', 'suppliedPower': 'W'}


def source():
    model = {'formato': 'rage.modelo', 'version': 0, 'id': 'rotor-winding', 'nombre': 'Electric motor with winding heat (test)',
             'componentes': [{'id': 1, 'nombre': 'Solid', 'simbolo': 'S'}], 'termodinamica': {'paquetes': []},
             'volumenes': [], 'corrientes': [], 'intercambios': [], 'datos': {}, 'matematico': None, 'estudio': None,
             'motores': {}, 'procedencia': {'tipo': 'nuevo'}}
    matter = {'format': 'rage.material-derivation', 'version': 1, 'volumes': {}}
    first_law = {'format': energy.FORMAT, 'version': 1, 'volumes': {}}
    recipes = {ROTOR: ['start', 'no_body_work', 'no_volume_source', 'adiabatic', 'integrate', 'reynolds', 'total'],
               WINDING: ['start', 'pressure_stress', 'no_kinetic', 'no_body_work', 'integrate', 'reynolds', 'total']}
    for owner, actions in recipes.items():
        for action in ('start', 'no_reaction', 'integrate', 'total', 'impermeable_remainder'):
            matter = material.edit_journal(matter, owner, {'kind': action})
        for action in actions:
            first_law = energy.edit_journal(first_law, owner, {'kind': action})
        frontier = {'tipo': 'sin_relacion'} if owner == ROTOR else {'tipo': 'rigida', 'datoId': _datum(model, 'winding.volume', 1e-4, 'm3', 'frontera')}
        model['volumenes'].append({'id': owner, 'componenteIds': [1], 'balances': {'materia': False, 'energia': True, 'momento': owner == ROTOR},
                                   'supuestos': {'materia': material.replay_volume(matter['volumes'][owner])[-1],
                                                 'energia': replay(first_law['volumes'][owner], energy.fundamental, energy.normalize)[-1]},
                                   'frontera': frontier, 'inicial': {'tipo': 'por_datos'},
                                   'termodinamica': {'tipo': 'supuesto', 'supuesto': 'fase_no_evaluada',
                                                     'motivo': 'Solid body; the caloric relation of the winding is recorded in the model'}})
    model['motores'] = {'materialDerivation': matter, 'energyDerivation': first_law, 'momentumDerivation': rotor_journal()}
    return leer_modelo_comun(model)


def author(shaft_sign=-1, torque='torqueConstant'):
    """`shaft_sign` and `torque` let a test record a wrong first law or a second motor constant."""
    a = Author(source())
    add, q = a.append, a.quantity
    of = lambda name, owner: sp.Function(name + '__' + owner)(T)
    omega, tau, tau_f, tau_b = (of(n, ROTOR) for n in ('omega', 'motor_torque', 'fluid_torque', 'bearing_torque'))
    rotor, out = 'momentum.' + ROTOR + '.', {}
    for name, (_, _, unit) in SYMBOLS.items():
        add('declare_symbol', 'energy', name=name, unit=unit)
    if torque not in SYMBOLS:
        add('declare_symbol', 'energy', name=torque, unit='N*m/A')
    for name, unit in FUNCTIONS.items():
        add('declare_function', 'energy', name=name, unit=unit, dependencies=[q(T)])
    current, voltage, back, warm = (sp.Function(n)(T) for n in ('windingCurrent', 'windingVoltage', 'backVoltage', 'windingTemperature'))
    law = lambda left, right, reason, family='energy': a.relation(left, right, reason, family, 'constitutive')
    times = lambda row, factor: add('multiply', 'energy', sources=[row], right=factor)

    # --- the motor ------------------------------------------------------------------------------------------------
    circuit = law('windingVoltage', 'windingResistance*windingCurrent+backVoltage', 'Kirchhoff and Ohm: resistive drop plus back voltage; the inductance is negligible at the time scale of the rotor')
    emf = law('backVoltage', f'torqueConstant*{q(omega)}', 'Faraday: back voltage proportional to the speed')
    pull = law(q(tau), f'{torque}*windingCurrent', 'Lorentz: torque on the rotor proportional to the current, with the constant of the back voltage', 'momentum')
    out['voltage'] = a.relation('windingVoltage', 'supplyVoltage', 'The winding is connected to the source', 'energy')
    circuit = a.substitute(circuit, emf, back, 'energy')
    # V I - omega tau = R I^2 from the definitions of both powers. Multiplying the circuit law by I would record I != 0,
    # and a motor that brakes and then drives passes through I = 0.
    given = a.relation('suppliedPower', 'windingVoltage*windingCurrent', 'Definition: electric power at the terminals', 'energy', 'definition')
    power = a.relation('shaftPower', f'{q(tau)}*{q(omega)}', 'Definition: power of the motor torque on the rotor', 'energy', 'definition')
    shaft = times(a.substitute(power, pull, tau, 'energy'), '-1')
    loss = add('combine', 'energy', sources=[a.substitute(given, circuit, voltage, 'energy'), shaft])
    for relation, name in ((power, 'shaftPower'), (given, 'suppliedPower')):
        loss = a.substitute(loss, relation, sp.Function(name)(T), 'energy')
    out['loss'] = add('expand', 'energy', sources=[loss])
    closed = a.substitute(circuit, out['voltage'], voltage, 'energy')
    out['current'] = add('isolate', 'energy', sources=[closed], symbol='windingCurrent')
    add('declare_domain', 'energy', sources=[out['current']], symbol='windingResistance', domain='positive', reason='A resistance dissipates')
    out.update(emf=emf, pull=pull)

    # --- the winding ------------------------------------------------------------------------------------------------
    electric = law(q(of('energy_source_rate', WINDING)), 'windingVoltage*windingCurrent', 'Poynting: electromagnetic power given to the conductor, without stored field energy')
    work = a.relation(q(of('energy_viscous_rate', WINDING)), f'{"-" if shaft_sign < 0 else ""}{q(tau)}*{q(omega)}', 'Traction on the rotor across the air gap: the work that the winding gives leaves it', 'energy', 'constitutive')
    cooling = law(q(of('energy_heat_rate', WINDING)), '-heatExchange*(windingTemperature-ambientTemperature)', 'Heat transfer from the winding to the surroundings')
    balance = lambda owner, inventory: next(k for k in a.selected if k.startswith('energy.' + owner + '.') and a.source.nodes[k].kind == 'balance'
                                            and a.source.nodes[k].equation.lhs == sp.diff(of(inventory, owner), T))
    winding = balance(WINDING, 'U')
    for relation, name in ((electric, 'source'), (work, 'viscous'), (cooling, 'heat')):
        winding = a.substitute(winding, relation, of('energy_' + name + '_rate', WINDING), 'energy')
        out[name] = relation
    out['winding.open'], out['shaft'], out['supplied'] = winding, power, given
    heating = add('combine', 'energy', sources=[winding, out['loss']])
    heating = add('isolate', 'energy', sources=[heating], symbol=q(sp.diff(of('U', WINDING), T)))
    out['winding'] = add('expand', 'energy', sources=[heating]) if shaft_sign < 0 else winding
    stored = law(q(of('U', WINDING)), 'copperCapacity*(windingTemperature-referenceTemperature)', 'Solid of constant heat capacity')
    out['temperature'] = add('isolate', 'energy', sources=[stored], symbol='windingTemperature')
    add('declare_domain', 'energy', sources=[out['temperature']], symbol='copperCapacity', domain='positive', reason='Thermally stable solid')

    # --- the rotor -------------------------------------------------------------------------------------------------
    fan = law(q(tau_f), f'fanCoefficient*{q(omega)}', 'Torque of the driven machine proportional to the speed', 'momentum')
    friction = law(q(tau_b), f'bearingCoefficient*{q(omega)}', 'Viscous bearing friction', 'momentum')
    row = rotor + 'rigid.rotor'
    for relation, name in ((pull, tau), (fan, tau_f), (friction, tau_b)):
        row = a.substitute(row, relation, name, 'momentum')
    add('declare_domain', 'momentum', sources=[row], symbol=q(of('J', ROTOR)), domain='positive', reason='A body with mass off the axis has a positive axial inertia')
    out['rotor'], out['fan'], out['friction'] = row, fan, friction
    out['rotor.total'] = a.substitute(balance(ROTOR, 'E'), rotor + 'mechanical.contact-power', of('energy_stress_rate', ROTOR), 'energy')
    out['rotor.stored'] = add('isolate', 'energy', sources=[rotor + 'mechanical.total-energy'], symbol=q(of('U', ROTOR)))
    out['everything'] = add('combine', 'energy', sources=[out['rotor.total'], winding])
    return a, out


def select(a, out, data=DATA, torque='torqueConstant', torque_value=None):
    data = {**DATA, **data}
    model, _, _ = a.finish({})
    replayed = build(model)
    known = {str(v): k for k, v in {**catalog(replayed.graph, replayed.units), **replayed.introduced}.items()}
    r, w = ROTOR, WINDING
    rebuilt = [('windingCurrent(t)', 'current'), ('windingVoltage(t)', 'voltage'), ('backVoltage(t)', 'emf'), ('shaftPower(t)', 'shaft'), ('suppliedPower(t)', 'supplied'), ('windingTemperature(t)', 'temperature'),
               (f'motor_torque__{r}(t)', 'pull'), (f'fluid_torque__{r}(t)', 'fan'), (f'bearing_torque__{r}(t)', 'friction'), (f'U__{r}(t)', 'rotor.stored'),
               (f'energy_source_rate__{w}(t)', 'source'), (f'energy_viscous_rate__{w}(t)', 'viscous'), (f'energy_heat_rate__{w}(t)', 'heat')]
    symbols = {**SYMBOLS, **({} if torque in SYMBOLS else {torque: ('motor.torqueConstant', None, 'N*m/A')})}
    selection = {'format': 'rage.derived-execution', 'version': 1, 'sourceSignature': source_signature(model, replayed), 'timeId': known['t'],
                 'states': [{'quantityId': known[text], 'equationId': out[key]} for text, key in
                            [(f'omega__{r}(t)', 'rotor'), (f'E__{r}(t)', 'rotor.total'), (f'U__{w}(t)', 'winding')]],
                 'parameters': {known[f'J__{r}(t)']: _datum(model, 'rotor.inertia', data['inertia'], 'kg*m2'),
                                **{known[text]: _datum(model, key, data[field] if field else torque_value, unit) for text, (key, field, unit) in symbols.items()}},
                 'initialValues': {known[f'omega__{r}(t)']: _datum(model, 'rotor.initialSpeed', data['omega0'], '1/s'),
                                   known[f'E__{r}(t)']: _datum(model, 'rotor.initialEnergy', data['inertia'] * data['omega0']**2 / 2, 'J'),
                                   known[f'U__{w}(t)']: _datum(model, 'winding.initialEnergy', data['capacity'] * (data['temperature0'] - data['reference']), 'J')},
                 'initialEquations': [], 'reconstructions': [{'quantityId': known[text], 'equationId': out[key]} for text, key in rebuilt]
                 + [{'quantityId': known[f'rotor_energy__{r}(t)'], 'equationId': f'momentum.{r}.mechanical.kinetic-energy'},
                    {'quantityId': known[f'energy_stress_rate__{r}(t)'], 'equationId': f'momentum.{r}.mechanical.contact-power'}],
                 'checks': [{'equationId': out['everything'], 'scaleDataId': _datum(model, 'scale.energy', 100., 'J')}]}
    model['estudio'] = {'tipo': 'temporal', 'tiempoId': _datum(model, 'solve.tf', data['tf'], 's', 'estudio'), 'metodoSolicitado': 'bdf', 'muestras': 201,
                        'rtol': 1e-11, 'atol': {'cantidad': 1e-9, 'energia': 1e-7}}
    model['motores']['derivedExecution'] = selection
    return model


def reference(times, data=DATA):
    """Closed form, without the Engine: a linear rotor and a winding heated by R I^2."""
    d = {**DATA, **data}
    k, R, J = d['constant'], d['resistance'], d['inertia']
    a = (k * k / R + d['fan'] + d['bearing']) / J                    # decay rate of the speed
    final = k * d['supply'] / R / (a * J)
    omega = final + (d['omega0'] - final) * np.exp(-a * times)
    i0, i1 = (d['supply'] - k * final) / R, -k * (d['omega0'] - final) / R    # I = i0 + i1 exp(-a t)
    b = d['exchange'] / d['capacity']
    rise = (d['temperature0'] - d['ambient']) * np.exp(-b * times)
    for amplitude, rate in ((i0 * i0, 0.), (2 * i0 * i1, a), (i1 * i1, 2 * a)):  # dT/dt + b T = R/C amplitude exp(-rate t)
        rise = rise + R / d['capacity'] * amplitude * (np.exp(-rate * times) - np.exp(-b * times)) / (b - rate)
    return {'omega': omega, 'current': i0 + i1 * np.exp(-a * times), 'temperature': d['ambient'] + rise}
