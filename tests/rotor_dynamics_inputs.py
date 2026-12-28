"""Motor, rigid rotor and viscous brake heating a liquid (F6 rotor item).

One model with three control volumes, each deduced from its fundamental laws through the shared
journals and workbench:

- `rotor`: a rigid body in fixed-axis rotation. The momentum journal takes the axial moment of
  Cauchy's law and gives J domega/dt = tau_motor - tau_f - tau_bearing; the first law keeps the
  total stress power and the kinetic energy.
- `film`: the thin lubricant film of the bearing, a closed volume with no energy accumulation. Its
  first law retains the boundary shear work.
- `brake`: the filled, rigid water volume of the F4 liquid brake (flowsheet_work_inputs), whose
  first law retains the boundary shear work and the conductive heat of the immersed bearing.

Declared, not deduced: the straight-line motor torque curve, the linear bearing friction, the
laminar Couette law of the brake with the F4 viscosity, and the traction continuity and no slip
between touching surfaces. Water enthalpies come from the common package.

Fresh test sources, never product-library examples. `authored()` caches the document under
.tmp/rotor_dynamics keyed by the input sources and data.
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

from core.balances import energy_derivation as energy, material_derivation as material, momentum_derivation as momentum  # noqa: E402
from core.compilador.derived import source_signature  # noqa: E402
from core.mathematics.dimensions import catalog  # noqa: E402
from core.modelo import leer_modelo_comun  # noqa: E402
from core.mathematics.contract import read_definition  # noqa: E402
from core.mathematics.session import input_ids, source_signatures  # noqa: E402
from core.modelo.equation_workbench import _known_unit, build  # noqa: E402
from core.modelo.operation_journal import replay  # noqa: E402
from derived_closure_inputs import T, _datum  # noqa: E402
from flowsheet_work_inputs import BRAKE, BRAKE_DATA, ENERGY_ACTIONS, VISCOSITY_SOURCE, _through_flow  # noqa: E402
from jacketed_reactor_inputs import COOLANT_OUT, add_jacket_volume, jacket_shell  # noqa: E402
from m1_acceptance import SharedAuthor  # noqa: E402

CACHE = ROOT / '.tmp' / 'rotor_dynamics'
SOURCES = ['tests/rotor_dynamics_inputs.py', 'tests/flowsheet_work_inputs.py', 'tests/jacketed_reactor_inputs.py', 'tests/m1_acceptance.py',
           'core/balances/rotor_reductions.py', 'core/balances/momentum_transport.py', 'core/balances/energy_equations.py']
ROTOR, FILM = 'rotor', 'film'
# F4 brake (100 1/s, 0.05 m radius, 0.1 mm gap: 15 W at 295 K) driven by a motor of 0.5 N m at standstill
# and 150 1/s without load, on a rotor of 0.02 kg m2 (100 J at 100 1/s); the bearing takes about 2 W.
ROTOR_DATA = dict(BRAKE_DATA, inertia=.02, stall=.5, noLoad=150., bearing=2e-4, omega0=0., filmVolume=1e-6, tf=60.)
MOMENTUM_STEPS = ('massContinuity', 'uniformGravity', 'integrate', 'materialBoundary', 'axialMoment', 'rigidRotation',
                  'axialInertia', 'balancedAxis', 'contactTorques')


class Author(SharedAuthor):
    """SharedAuthor with one replay per operation instead of three; same recorded signatures.

    edit_history replays the history before and after the append and refresh replays it again. The rotor
    source has several hundred rows, so the current result is reused; `finish` still replays it all.
    """
    def append(self, kind, family='matter', **fields):
        operation = {'kind': kind, 'family': family, **fields}
        missing = [key for key in input_ids(operation) if key not in self.result.graph.nodes]
        assert not missing, missing
        signatures = source_signatures(self.result.graph, operation, self.result.units, _known_unit)
        if signatures:
            operation['sourceSignatures'] = signatures
        self.definition = {**self.definition, 'operations': [*self.definition['operations'], operation], 'cursor': self.definition['cursor'] + 1}
        read_definition(self.definition)
        self.refresh()
        return 'operation.' + str(self.definition['cursor'])


def rotor_journal(owner=ROTOR, steps=MOMENTUM_STEPS):
    journal = momentum.edit_journal({'format': momentum.FORMAT, 'version': 1, 'volumes': {}}, owner, {'kind': 'start'})
    for name in steps:
        action = {'kind': 'integrate'} if name == 'integrate' else {'kind': 'set_assumption', 'name': name, 'value': True}
        journal = momentum.edit_journal(journal, owner, action)
    return journal


def source(data=ROTOR_DATA):
    model = jacket_shell(data)
    add_jacket_volume(model, data, BRAKE)
    matter = model['motores']['materialDerivation']
    first_law = {'format': energy.FORMAT, 'version': 1, 'volumes': {}}
    recipes = {
        # The bearing housing is immersed: the only conductive part of the brake boundary, so no adiabatic assumption.
        BRAKE: [a for a in ENERGY_ACTIONS if a != 'adiabatic'],
        # A solid keeps its total stress power and its kinetic energy.
        ROTOR: ['start', 'no_body_work', 'no_volume_source', 'adiabatic', 'integrate', 'reynolds', 'total'],
        FILM: ['start', 'pressure_stress', 'no_kinetic', 'no_body_work', 'no_volume_source', 'integrate', 'reynolds', 'total', 'no_accumulation'],
    }
    for owner in (ROTOR, FILM):
        for action in ('start', 'no_reaction', 'integrate', 'total', 'impermeable_remainder'):
            matter = material.edit_journal(matter, owner, {'kind': action})
        frontier = {'tipo': 'sin_relacion'} if owner == ROTOR else {'tipo': 'rigida', 'datoId': _datum(model, FILM + '.volume', data['filmVolume'], 'm3', 'frontera')}
        reason = ('Solid body: its state enters only through its internal energy, which the adiabatic rigid rotation keeps constant' if owner == ROTOR
                  else 'Film of negligible volume: it stores no energy, so no caloric state is evaluated')
        model['volumenes'].append({'id': owner, 'componenteIds': [1], 'balances': {'materia': False, 'energia': True, 'momento': owner == ROTOR},
                                   'supuestos': {'materia': material.replay_volume(matter['volumes'][owner])[-1]}, 'frontera': frontier,
                                   'inicial': {'tipo': 'por_datos'}, 'termodinamica': {'tipo': 'supuesto', 'supuesto': 'fase_no_evaluada', 'motivo': reason}})
    model['motores']['materialDerivation'] = matter
    for volume in model['volumenes']:
        for action in recipes[volume['id']]:
            first_law = energy.edit_journal(first_law, volume['id'], {'kind': action})
        state = replay(first_law['volumes'][volume['id']], energy.fundamental, energy.normalize)[-1]
        volume['supuestos'].setdefault('energia', {}).update(state)
    model['motores']['energyDerivation'] = first_law
    model['motores']['momentumDerivation'] = rotor_journal()
    model.update(id='rotor-brake', nombre='Motor, rigid rotor and viscous brake heating water (test)')
    return leer_modelo_comun(model)


def author(data=ROTOR_DATA):
    author = Author(source(data))
    out = _through_flow(author, BRAKE)
    add, q = author.append, author.quantity
    of = lambda name, owner: sp.Function(name + '__' + owner)(T)
    omega, tau_motor, tau_f, tau_b = (of(n, ROTOR) for n in ('omega', 'motor_torque', 'fluid_torque', 'bearing_torque'))
    rotor = 'momentum.' + ROTOR + '.'
    symbols = {'referenceViscosity': ('brake.mu0', 'mu0', 'Pa*s'), 'fluiditySlope': ('brake.b', 'b', '1/K'), 'fluidityCurvature': ('brake.c', 'c', '1/K^2'),
               'referenceTemperature': ('brake.T0', 'T0', 'K'), 'rotorRadius': ('brake.R', 'R', 'm'), 'gapWidth': ('brake.delta', 'delta', 'm'),
               'wettedArea': ('brake.area', 'area', 'm2'), 'stallTorque': ('motor.stallTorque', 'stall', 'N*m'),
               'noLoadSpeed': ('motor.noLoadSpeed', 'noLoad', '1/s'), 'bearingCoefficient': ('bearing.coefficient', 'bearing', 'N*m*s')}
    for name, (_, _, unit) in symbols.items():
        add('declare_symbol', 'momentum', name=name, unit=unit)
    for name, unit in [('liquidViscosity', 'Pa*s'), ('wallShearStress', 'Pa')]:
        add('declare_function', 'momentum', name=name, unit=unit, dependencies=[q(T)])

    # --- declared torque laws, substituted in the deduced rotor equation -----------------------
    curve = author.relation(q(tau_motor), f'stallTorque*(1-{q(omega)}/noLoadSpeed)', 'Straight-line motor torque curve between standstill and no-load speed; torque on the rotor',
                            'momentum', 'constitutive')
    friction = author.relation(q(tau_b), f'bearingCoefficient*{q(omega)}', 'Viscous bearing friction proportional to the speed; torque delivered by the rotor to the film',
                               'momentum', 'constitutive')
    rise = f"({q(of('T', BRAKE))}-referenceTemperature)"
    viscosity = add('declare_relation', 'momentum', left='liquidViscosity', relationKind='constitutive', source=VISCOSITY_SOURCE,
                    right=f'referenceViscosity/(1+fluiditySlope*{rise}+fluidityCurvature*{rise}^2)',
                    reason='Viscosity of the liquid, with fluidity quadratic in temperature, at the uniform temperature of the volume')
    add('declare_domain', 'momentum', sources=[viscosity], symbol=q(sp.Function('liquidViscosity')(T)), domain='positive', reason='A viscosity is positive; the fitted fluidity must stay positive too')
    stress = author.relation('wallShearStress', f'liquidViscosity*{q(omega)}*rotorRadius/gapWidth',
                             'Newtonian laminar Couette flow in a gap much thinner than the rotor radius, quasi-steady at the rotor speed', 'momentum', 'constitutive')
    stress = author.substitute(stress, viscosity, sp.Function('liquidViscosity')(T), 'momentum')
    load = author.relation(q(tau_f), 'wallShearStress*rotorRadius*wettedArea', 'Brake torque: uniform wall traction times radius over the wetted area; delivered by the rotor to the liquid',
                           'momentum', 'constitutive')
    load = author.substitute(load, stress, sp.Function('wallShearStress')(T), 'momentum')
    row = rotor + 'rigid.rotor'
    for relation, torque in ((curve, tau_motor), (friction, tau_b), (load, tau_f)):
        row = author.substitute(row, relation, torque, 'momentum')
    out['rotor'] = row
    add('declare_domain', 'momentum', sources=[row], symbol=q(of('J', ROTOR)), domain='positive', reason='A body with mass off the axis has a positive axial inertia')
    add('declare_domain', 'momentum', sources=[row], symbol='gapWidth', domain='positive', reason='Positive gap')
    add('declare_domain', 'momentum', sources=[row], symbol='wettedArea', domain='positive', reason='Positive wetted area')
    add('declare_domain', 'momentum', sources=[row], symbol='bearingCoefficient', domain='nonnegative', reason='Friction opposes the rotation: it never delivers power to the rotor')

    # --- touching surfaces: each fluid receives the power that the rotor delivers ---------------
    shear = {owner: of('energy_viscous_rate', owner) for owner in (BRAKE, FILM)}
    works = {owner: author.relation(q(shear[owner]), f'{q(torque)}*{q(omega)}', 'Traction continuity and no slip on the moving surface; the fixed walls do no work; positive into ' + body,
                                    'energy', 'constitutive')
             for owner, torque, body in ((BRAKE, tau_f, 'the liquid'), (FILM, tau_b, 'the film'))}

    # --- film: no accumulation, so its heat leaves -----------------------------------------------
    first_law = lambda owner, inventory: next(k for k in author.selected if k.startswith('energy.' + owner + '.')
                                              and author.source.nodes[k].equation.lhs == sp.diff(of(inventory, owner), T)
                                              and author.source.nodes[k].kind == 'balance')
    film = author.substitute(first_law(FILM, 'U'), works[FILM], shear[FILM], 'energy')
    closed = author.substitute(film, 'energy.' + FILM + '.zero-total-rate', sp.diff(of('U', FILM), T), 'energy')
    heat = {owner: of('energy_heat_rate', owner) for owner in (BRAKE, FILM)}
    out['film.heat'] = add('isolate', 'energy', sources=[closed], symbol=q(heat[FILM]))
    contact = author.relation(q(heat[BRAKE]), f'-{q(heat[FILM])}', 'Immersed bearing: the heat that leaves the film enters the liquid; the casing is insulated', 'energy', 'constitutive')
    out['brake.heat'] = author.substitute(contact, out['film.heat'], heat[FILM], 'energy')

    # --- rotor: subtract the mechanical-energy balance from the first law -------------------------
    total = first_law(ROTOR, 'E')
    split = author.substitute(total, rotor + 'mechanical.total-energy', of('E', ROTOR), 'energy')
    minus = add('multiply', 'energy', sources=[rotor + 'mechanical.power'], right='-1')
    thermal = add('combine', 'energy', sources=[split, minus])
    thermal = author.substitute(thermal, rotor + 'mechanical.contact-power', of('energy_stress_rate', ROTOR), 'energy')
    out['rotor.internal'] = add('expand', 'energy', sources=[thermal])   # every torque cancels: dU/dt = 0
    out['rotor.total'] = author.substitute(total, rotor + 'mechanical.contact-power', of('energy_stress_rate', ROTOR), 'energy')

    # Integrated separately, omega (moment of momentum) and E (first law) leave U = E - K as a result, not an input.
    out['rotor.stored'] = add('isolate', 'energy', sources=[rotor + 'mechanical.total-energy'], symbol=q(of('U', ROTOR)))

    # --- brake liquid ------------------------------------------------------------------------------
    liquid = author.substitute(out['open'], works[BRAKE], shear[BRAKE], 'energy')
    out['liquid'] = liquid = author.substitute(liquid, out['brake.heat'], heat[BRAKE], 'energy')
    film_open = author.substitute(film, out['film.heat'], heat[FILM], 'energy')
    # Friction appears once: total of the internal energies, and total of everything.
    out['internal'] = add('combine', 'energy', sources=[out['rotor.internal'], film_open, liquid])
    out['everything'] = add('combine', 'energy', sources=[out['rotor.total'], film_open, liquid])
    executed = author.substitute(liquid, load, tau_f, 'energy')
    out['energy'] = author.substitute(executed, friction, tau_b, 'energy')
    out.update(load=load, curve=curve, friction=friction, **{'work.' + k: v for k, v in works.items()})
    return _finish(author, out, data, symbols)


def _finish(author, out, data, symbols):
    model, _, _ = author.finish({})
    replayed = build(model)
    quantities = {**catalog(replayed.graph, replayed.units), **replayed.introduced}
    named = lambda text: next(k for k, v in quantities.items() if str(v) == text)
    b, r, f = BRAKE, ROTOR, FILM
    rebuilt = [(f'n_1__{b}(t)', f'thermodynamics.{b}.component-amount-1'), (f'm_total__{b}(t)', f'matter.{b}.total-definition'),
               (f'q__{COOLANT_OUT}__1(t)', out['return']), (f'energy_average_0__{COOLANT_OUT}(t)', out['enthalpy.out']),
               (f'motor_torque__{r}(t)', out['curve']), (f'bearing_torque__{r}(t)', out['friction']), (f'fluid_torque__{r}(t)', out['load']),
               (f'rotor_energy__{r}(t)', f'momentum.{r}.mechanical.kinetic-energy'), (f'U__{r}(t)', out['rotor.stored']),
               (f'energy_stress_rate__{r}(t)', f'momentum.{r}.mechanical.contact-power'),
               (f'energy_viscous_rate__{b}(t)', out['work.' + b]), (f'energy_viscous_rate__{f}(t)', out['work.' + f]),
               (f'energy_heat_rate__{f}(t)', out['film.heat']), (f'energy_heat_rate__{b}(t)', out['brake.heat'])]
    selection = {'format': 'rage.derived-execution', 'version': 1, 'sourceSignature': None, 'timeId': named('t'),
                 'states': [{'quantityId': named(text), 'equationId': key} for text, key in [
                     (f'm__{b}__1(t)', out['mass']), (f'H__{b}(t)', out['energy']), (f'omega__{r}(t)', out['rotor']),
                     (f'E__{r}(t)', out['rotor.total']), (f'U__{f}(t)', f'energy.{f}.zero-total-rate')]],
                 'parameters': {named(f'P__{b}(t)'): b + '.pressure', named('throughFlow'): _datum(model, 'service.flow', data['coolantFlow'], 'kg/s'),
                                named(f'J__{r}(t)'): _datum(model, 'rotor.inertia', data['inertia'], 'kg*m2'),
                                **{named(text): _datum(model, key, data[field], unit) for text, (key, field, unit) in symbols.items()}},
                 'initialValues': {named(f'm__{b}__1(t)'): b + '.mass', named(f'T__{b}(t)'): b + '.temperature',
                                   named(f'omega__{r}(t)'): _datum(model, 'rotor.initialSpeed', data['omega0'], '1/s'),
                                   named(f'E__{r}(t)'): _datum(model, 'rotor.initialTotalEnergy', data['inertia'] * data['omega0'] ** 2 / 2, 'J'),
                                   named(f'U__{f}(t)'): _datum(model, 'film.initialInternalEnergy', 0., 'J')},
                 'initialEquations': [], 'reconstructions': [{'quantityId': named(text), 'equationId': key} for text, key in rebuilt], 
                 'checks': [{'equationId': out['everything'], 'scaleDataId': _datum(model, 'scale.energy', 100., 'J')}]}
    model['estudio'] = {'tipo': 'temporal', 'tiempoId': _datum(model, 'solve.tf', data['tf'], 's', 'estudio'),
                        'metodoSolicitado': 'bdf', 'muestras': 601, 'rtol': 1e-11, 'atol': {'cantidad': 1e-9, 'energia': 1e-6}}
    model['motores']['derivedExecution'] = selection
    selection['sourceSignature'] = source_signature(model, replayed)
    return {'model': model, 'rows': out}


def authored():
    """{'model', 'rows'}: the recorded document and the ids of its main rows, authored once per input revision."""
    digest = hashlib.sha256()
    for path in SOURCES:
        digest.update((ROOT / path).read_bytes())
    path = CACHE / f'rotor-{digest.hexdigest()[:16]}.json'
    if path.exists():
        return json.loads(path.read_text(encoding='utf-8'))
    document = author()
    CACHE.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, ensure_ascii=False), encoding='utf-8')
    return document


if __name__ == '__main__':
    import time
    started = time.time()
    document = authored()
    print('authored in %.0f s, %d operations' % (time.time() - started, len(document['model']['motores']['equationWorkbench']['operations'])))
