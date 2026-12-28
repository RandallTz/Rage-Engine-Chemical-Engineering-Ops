"""Two rigid rotors joined by a slipping viscous clutch (F6 rotor item, second re-check).

Three closed control volumes: `driver` and `driven`, each a rigid body with its own moment of momentum and
first law, and `clutch`, the film between them, which stores the heat of the slip. Declared: a constant motor
torque, the linear slip law, the equal torque on both faces of a massless film, and no slip at the faces.
Bearings and an outer load are absent (zero data).

Two variants hold the same coupling in other torques: `magnetic` drives the driven rotor through its body-force
moment, and `motors` writes a dry clutch at its limit as the motor torques -driveTorque/2 and +driveTorque/2.

A fresh test source, never a product-library example. `authored()` caches the document under .tmp/rotor_dynamics.
"""
import copy
import hashlib
import json

import sympy as sp

from rotor_dynamics_inputs import (CACHE, MOMENTUM_STEPS, ROOT, SOURCES, T, Author, _datum, build, catalog, energy, jacket_shell, leer_modelo_comun, material,
                                   momentum, replay, rotor_journal, source_signature)

DRIVER, DRIVEN, CLUTCH = 'driver', 'driven', 'clutch'
CLUTCH_DATA = dict(driverInertia=.02, drivenInertia=.05, torque=.3, slip=4e-3, driver0=100., driven0=10., tf=30.)
RIGHT_WORK = '{ta}*{wa}-{tb}*{wb}'


def source(data, kind='film'):
    model = jacket_shell()
    matter = {'format': 'rage.material-derivation', 'version': 1, 'volumes': {}}
    first_law = {'format': energy.FORMAT, 'version': 1, 'volumes': {}}
    moment = {'format': momentum.FORMAT, 'version': 1, 'volumes': {}}
    solid = ['start', 'no_body_work', 'no_volume_source', 'adiabatic', 'integrate', 'reynolds', 'total']
    film = ['start', 'pressure_stress', 'no_kinetic', 'no_body_work', 'no_volume_source', 'adiabatic', 'integrate', 'reynolds', 'total']
    for owner in (DRIVER, DRIVEN, CLUTCH):
        rotor = owner != CLUTCH
        for action in ('start', 'no_reaction', 'integrate', 'total', 'impermeable_remainder'):
            matter = material.edit_journal(matter, owner, {'kind': action})
        magnetic = kind == 'magnetic' and owner == DRIVEN
        for action in [a for a in solid if not magnetic or a != 'no_body_work'] if rotor else film:
            first_law = energy.edit_journal(first_law, owner, {'kind': action})
        if rotor:
            moment['volumes'].update(rotor_journal(owner, [s for s in MOMENTUM_STEPS if not magnetic or s != 'balancedAxis'])['volumes'])
        frontier = {'tipo': 'sin_relacion'} if rotor else {'tipo': 'rigida', 'datoId': _datum(model, 'clutch.volume', 1e-6, 'm3', 'frontera')}
        model['volumenes'].append({
            'id': owner, 'componenteIds': [1], 'balances': {'materia': False, 'energia': True, 'momento': rotor},
            'supuestos': {'materia': material.replay_volume(matter['volumes'][owner])[-1],
                          'energia': replay(first_law['volumes'][owner], energy.fundamental, energy.normalize)[-1]},
            'frontera': frontier, 'inicial': {'tipo': 'por_datos'},
            'termodinamica': {'tipo': 'supuesto', 'supuesto': 'fase_no_evaluada', 'motivo': 'Only the internal energy is needed, not a temperature'}})
    model['motores'].update(materialDerivation=matter, energyDerivation=first_law, momentumDerivation=moment)
    model.update(id='rotor-clutch', nombre='Two rigid rotors and a slipping viscous clutch (test)')
    return leer_modelo_comun(model)


def author(work=RIGHT_WORK, data=CLUTCH_DATA, kind='film'):
    author = Author(source(data, kind))
    add, q = author.append, author.quantity
    of = lambda name, owner: sp.Function(name + '__' + owner)(T)
    wa, wb, ta = of('omega', DRIVER), of('omega', DRIVEN), of('fluid_torque', DRIVER)
    tb = of('other_torque' if kind == 'magnetic' else 'motor_torque', DRIVEN)
    motors = kind == 'motors'
    symbols = {'driveTorque': ('driver.torque', 'torque', 'N*m'), 'slipCoefficient': ('clutch.slip', 'slip', 'N*m*s')}
    if motors:
        del symbols['slipCoefficient']
    for name, (_, _, unit) in symbols.items():
        add('declare_symbol', 'momentum', name=name, unit=unit)
    drive = author.relation(q(of('motor_torque', DRIVER)), '-driveTorque/2' if motors else 'driveTorque', 'Constant motor torque on the driver', 'momentum', 'constitutive')
    slip = None if motors else author.relation(q(ta), f'slipCoefficient*({q(wa)}-{q(wb)})', 'Viscous clutch: torque proportional to the slip speed; delivered by the driver to the film', 'momentum', 'constitutive')
    equal = author.relation(q(tb), 'driveTorque/2' if motors else q(ta), 'Massless film: the torque it receives from the driver acts on the driven rotor', 'momentum', 'constitutive')
    first = author.substitute(f'momentum.{DRIVER}.rigid.rotor', drive, of('motor_torque', DRIVER), 'momentum')
    second = author.substitute(f'momentum.{DRIVEN}.rigid.rotor', equal, tb, 'momentum')
    if slip:
        first, second = (author.substitute(row, slip, ta, 'momentum') for row in (first, second))
    shear = of('energy_viscous_rate', CLUTCH)
    body = author.relation(q(of('energy_body_rate', DRIVEN)), f'{q(tb)}*{q(wb)}', 'Power of the magnetic moment on the driven rotor', 'energy', 'constitutive') if kind == 'magnetic' else None
    names = {'ta': q(of('motor_torque', DRIVER)) if motors else q(ta), 'tb': q(tb), 'wa': q(wa), 'wb': q(wb)}
    power = author.relation(q(shear), work.format(**names), 'No slip at both faces: the film receives the power of the driver and gives the power of the driven rotor', 'energy', 'constitutive')
    first_law = lambda owner, inventory: next(k for k in author.selected if k.startswith('energy.' + owner + '.')
                                              and author.source.nodes[k].kind == 'balance' and author.source.nodes[k].equation.lhs == sp.diff(of(inventory, owner), T))
    totals = {owner: author.substitute(first_law(owner, 'E'), f'momentum.{owner}.mechanical.contact-power', of('energy_stress_rate', owner), 'energy') for owner in (DRIVER, DRIVEN)}
    film = author.substitute(first_law(CLUTCH, 'U'), power, shear, 'energy')
    stored = {owner: add('isolate', 'energy', sources=[f'momentum.{owner}.mechanical.total-energy'], symbol=q(of('U', owner))) for owner in (DRIVER, DRIVEN)}
    everything = add('combine', 'energy', sources=[*totals.values(), film])
    model, _, _ = author.finish({})
    replayed = build(model)
    quantities = {**catalog(replayed.graph, replayed.units), **replayed.introduced}
    named = lambda text: next(k for k, v in quantities.items() if str(v) == text)
    rebuilt = [(f'motor_torque__{DRIVER}(t)', drive), (str(tb), equal), (f'energy_viscous_rate__{CLUTCH}(t)', power)]
    rebuilt += [(name, key) for name, key in ((f'fluid_torque__{DRIVER}(t)', slip), (f'energy_body_rate__{DRIVEN}(t)', body)) if key]
    states, initial, parameters = [(f'U__{CLUTCH}(t)', film)], {named(f'U__{CLUTCH}(t)'): _datum(model, 'clutch.U0', 0., 'J')}, {}
    for owner, row in ((DRIVER, first), (DRIVEN, second)):
        inertia, speed = data[owner + 'Inertia'], data[owner + '0']
        states += [(f'omega__{owner}(t)', row), (f'E__{owner}(t)', totals[owner])]
        initial[named(f'omega__{owner}(t)')] = _datum(model, owner + '.omega0', speed, '1/s')
        initial[named(f'E__{owner}(t)')] = _datum(model, owner + '.E0', inertia * speed**2 / 2, 'J')
        parameters[named(f'J__{owner}(t)')] = _datum(model, owner + '.inertia', inertia, 'kg*m2')
        for name in ['bearing_torque'] + ['fluid_torque'] * (owner == DRIVEN or motors) + ['motor_torque'] * (owner == DRIVEN and kind == 'magnetic'):
            parameters[named(f'{name}__{owner}(t)')] = _datum(model, owner + '.' + name, 0., 'N*m')
        rebuilt += [(f'rotor_energy__{owner}(t)', f'momentum.{owner}.mechanical.kinetic-energy'), (f'U__{owner}(t)', stored[owner]),
                    (f'energy_stress_rate__{owner}(t)', f'momentum.{owner}.mechanical.contact-power')]
    parameters.update({named(text): _datum(model, key, data[field], unit) for text, (key, field, unit) in symbols.items()})
    model['estudio'] = {'tipo': 'temporal', 'tiempoId': _datum(model, 'solve.tf', data['tf'], 's', 'estudio'), 'metodoSolicitado': 'bdf',
                        'muestras': 121, 'rtol': 1e-11, 'atol': {'cantidad': 1e-9, 'energia': 1e-8}}
    selection = {'format': 'rage.derived-execution', 'version': 1, 'sourceSignature': source_signature(model, replayed), 'timeId': named('t'),
                 'states': [{'quantityId': named(text), 'equationId': key} for text, key in states], 'parameters': parameters, 'initialValues': initial,
                 'initialEquations': [], 'reconstructions': [{'quantityId': named(text), 'equationId': key} for text, key in rebuilt],
                 'checks': [{'equationId': everything, 'scaleDataId': _datum(model, 'scale.energy', 100., 'J')}]}
    model['motores']['derivedExecution'] = selection
    selection['sourceSignature'] = source_signature(model, build(model))
    return {'model': model, 'rows': {'everything': everything, 'power': power}}


def authored(kind='film'):
    digest = hashlib.sha256()
    for path in ('tests/rotor_clutch_inputs.py', *SOURCES):
        digest.update((ROOT / path).read_bytes())
    path = CACHE / f'clutch-{kind}-{digest.hexdigest()[:16]}.json'
    if not path.exists():
        document = author(kind=kind) if kind != 'motors' else author(work='-{ta}*{wa}-{tb}*{wb}', kind=kind)
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document, ensure_ascii=False), encoding='utf-8')
    return json.loads(path.read_text(encoding='utf-8'))
